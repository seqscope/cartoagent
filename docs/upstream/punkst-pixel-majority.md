# punkst: a per-pixel majority label in `draw-pixel-factors`, without smoothing

A note to forward to the punkst developers. Nothing under `extern/punkst` was changed in this repository.

## What is asked

A mode of `punkst draw-pixel-factors` in which every pixel takes the most frequent top label among its records
and is drawn in exactly that label's colour, with no smoothing step. Today this count exists only together with
`--island-smooth N`, which also relabels isolated pixels.

## What the tool does today (punkst 0294f8d, `script/draw_pixel_factors.cpp`)

- **`--top-only` is not a per-pixel majority** (about lines 338 to 367, and the final loop at about 415 to 424).
  Each record is given the colour of its own top label (`rec.ks[resultOffset]`), the colours of the records of a
  pixel are summed in `sumImg`, and the pixel is drawn as `sumImg / countImg`. A pixel with records of two labels
  therefore gets a blend of their two colours, a colour that belongs to no label. The help line of the option
  ("Use only the top channel per pixel") reads as if the pixel had one label.
- **The exact count exists, but only with smoothing** (about lines 162 to 310, taken when `topOnly &&
  islandSmooth > 0`). The first hit of a pixel is stored in `topCh`, later hits of another label go to a small
  per-pixel table (`SmallCounts`, at most 8 other labels), and the label with the highest count wins. On equal
  counts the label that was read first is kept ("tie policy: keep existing bestLbl if equal"), so the result
  depends on the order of the records in the file. Then `island_smoothing::smoothLabels8Neighborhood` runs for
  `islandSmooth` rounds. `--island-smooth 0` does not reach this branch, so the count cannot be had alone.
- **`--channel-list` drops the other labels before the count** (lines 209 to 213 and 343 to 349: `if (it ==
  selectedMap.end()) continue;`). A highlighted label is drawn wherever it has a record, also in a pixel that
  another label would win. To let every label compete, cartoagent has to pass a full colour table (`--in-color`)
  in which the other labels are black or one muted colour.
- Both paths stop counting a pixel at 255 records (`countImg` and `tot` are `uint8_t`); the records after that
  are skipped, in file order.

On a synthetic table (60,000 molecules, four labels, 2 µm pixels with 10 molecules each) the `--top-only` image
has 844 distinct colours for 4 labels, and a `--channel-list` image of one label that makes up 30% of the
molecules colours 5,771 of 6,000 pixels, where that label is the most frequent one in 863.

## Proposed behaviour

1. A way to ask for the count alone, for example `--pixel-mode majority` (or `--top-only --mode`): the existing
   branch with the smoothing call skipped. Allowing `--island-smooth 0` together with a new flag would do.
2. A tie rule that does not depend on the order of the file: among the labels with the highest count, the one
   with the higher summed probability (`rec.ps[resultOffset]`), then the smaller label. This needs one float per
   (pixel, label) next to the count.
3. With `--channel-list`, an option to let every label compete first (for example `--compete-all`), drawing the
   pixels won by a label outside the list as background, or in one colour given with `--others-color`. Highlight
   panels then keep the pixel ownership of the full map.
4. A count that does not stop at 255 records per pixel (a 16-bit or 32-bit counter), or a warning that says how
   many records were skipped.
5. A help line for `--top-only` that says the colours of a pixel are averaged.

## What cartoagent does meanwhile

`cartoagent draw factors --pixel-mode majority` does the count in Python (`cartoagent/raster.py`,
`MajorityRaster`): the punkst export of the frame is read in chunks of 4 million rows, the records and the summed
top-label probability are accumulated per (pixel, label), and each pixel takes the label with the most records,
ties to the higher summed probability, then to the smaller label. `--others-as-background` and `--others COLOR`
use the same count with every label competing. This costs about a quarter of a minute per 40 million molecules
and a few GB of memory on a 16 Mpx frame; inside punkst it would be one pass with a per-pixel table. When punkst
has the mode, cartoagent will call it and keep the Python count only for inputs punkst cannot read.
