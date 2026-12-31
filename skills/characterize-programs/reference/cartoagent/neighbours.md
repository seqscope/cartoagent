# Do two labels sit next to each other? (`cartoagent coloc`): the details

The short recipe is in the skill (section 2a). This page says what the numbers mean and how to read them.

## What co-localization means here

Two labels co-localize when they sit in two **different** pixels within a distance of each other more often than
a null expects. The same pixel is never counted. In microscopy the word often means two signals that overlap in
one pixel; that is not what `coloc` measures. What two labels share inside one pixel is left out on purpose,
because with soft labels it is mostly the decoder dividing one molecule's probability between two labels.

The command was called `coexp` before. `cartoagent coexp`, `coexp calls` and `plot coexp` still work and write
the files they always wrote (`OUT.coexp.provenance.json`, `OUT.coexp.png` ...), so a notebook written with the
old names runs and stays up to date. Under the new names the files are `OUT.coloc.*`; the tables keep their
names (`OUT.pairs.tsv`, `OUT.calls.tsv` ...). Use `coloc` in new steps.

## What is counted

- The molecules of a region are put on 2 µm pixels (`--pixel-um`).
  - `--soft` (default): each pixel holds, per label, the summed probability of its molecules over their top labels.
  - `--hard`: each pixel holds one label, the one with the most probability mass there.
- A pair is two labels in two **different** pixels closer than the radius (centre to centre). The pixel itself is
  never paired with itself, so the probability two labels share inside one pixel is not counted.
- `--radii 7,15,30` (or `--radii 7 15 30`) gives the disks of 7, 15 and 30 µm and the rings between them, `ring:7-15` and `ring:15-30`.
  A ring holds no pixel pair of the disk it starts at: the 15–30 µm ring is independent of the 15 µm disk; the 30 µm
  disk is not (it contains the 15 µm disk).

## The null, and why `-k all` matters

- Expected counts are fitted inside each 250 µm window (`--window-um`) over the **full table of labels**. Every
  label keeps its own number of neighbours of other labels, and a label's pairs with itself are left out. A label
  that is dense, or that forms clumps, is therefore not "enriched with everything".
- `-k all` puts every label in the table. A shorter list (`-k 12,31,5`) merges all other labels into one `other`
  label. That is another null: the expected counts of the listed pairs change. Use `-k all` unless you mean to
  change the null, and never compare folds made with different lists.
- The fold of a pair is relative to the label's other neighbours. A label that sits with one strong partner has
  lower folds with every other label, including labels placed independently of it. Read a fold below ×1 as "less
  than its share of this label's neighbourhood", not as repulsion.
- A region needs at least four labels with molecules (with three the null reproduces every count; the command
  says so and stops). For the same reason a window where fewer than four labels have molecules adds to no pair;
  the Record counts such windows (`windows_too_few_labels`).

## Windows, interval, support

- The windows are the replicates. A window is used when it holds at least 20 tokens (`--min-window-tokens`) and at
  least 10% of its area lies inside the region polygon (`--min-window-area`), not just inside its bounding box.
- `fold` = observed / expected, each summed over the windows. `ci_lo`, `ci_hi` = a 95% interval from resampling the
  windows 1000 times (`--boot`, `--seed 1`). Windows are neighbouring tiles, not independent samples: the interval
  is approximate, and with fewer than 8 windows it is not reliable (`ci_reliable` 0).
- `n_windows` = windows where both labels have at least 10 pixels (hard) or mass 10 (soft). `supported` = obs ≥ 20,
  exp ≥ 10 and at least 3 such windows. Do not quote a fold from a row with `supported` 0. Two labels that never
  meet have obs near 0, so their row is not supported and the call is "estimate only", not a clear call below
  chance: say that the pair was not seen, with the expected count.
- The Record (`OUT.coloc.provenance.json`) lists, per region, the windows used, how many lay mostly outside the
  region and how many held too few tokens.

## A label next to itself (`--self`)

`coloc --self` adds one row per label with `a` = `b` to `OUT.pairs.tsv`, after the rows of two labels, and a
column `null` that names the null of every row (`qi` for the rows of two labels, which do not change).
`--contacts-table` does the same for `OUT.contacts.tsv` without being asked: its `a` = `b` rows have `exp`,
`fold` and the interval, and the table has the column `null` (`OUT.pairs.tsv` stays as it is unless `--self`
is given; `--no-self` writes the contacts table without the self folds).

- `obs` = pairs of different pixels within the disk or ring that both carry the label (for soft labels, the
  product of the two masses). Each pair of pixels is counted in both orders, as in `OUT.contacts.tsv`.
- `exp` comes from **random labelling** (`null` = `labelling`): where the tissue's pixels are is kept, and which
  pixel carries which labels is shuffled among the pixels of the window that hold molecules. The expected count
  is exact, not simulated: (pairs of occupied pixels within the band) × (n² − S) / (N (N − 1)), with N the
  occupied pixels of the window, n the label's mass there and S the sum of its squared mass per pixel.
- `fold`, `ci_lo`, `ci_hi`, `n_windows` and `supported` are made as for every other row: the same windows, the
  same resampling of the windows, the same gates.
- **Read it as a clumping index, on another scale than the folds of two labels.** It says whether the label's
  molecules sit next to each other more than if labels were dealt at random over the tissue's pixels. A label
  that fills cells or forms a structure is always above ×1, often far above. So compare labels with each
  other (which label is the most clumped), and the disk with the ring (how far the clumps reach). Never compare
  a self fold with the fold of two labels: the two come from different nulls.
- **The fold has a ceiling of about 1 / the label's share.** Labels are shuffled over the occupied pixels of
  each window, so a label that holds half of a window's pixels cannot be more than about twice as often next to
  itself as chance, however compact it is. A dense aggregate that fills its windows therefore has a small self
  fold (often ×2 to ×3), and a rare label carried by a few cells a very large one (×20 and more within a cell's
  width). The same label has a larger self fold in a region where it is rarer. So the self fold does not rank
  labels by how much of a structure they form: compare labels of alike share (`share_a` is in the row), and
  never read "the aggregate is less clumped than the scattered cells" from it.
- **Read the ring, not the smallest disk.** Within 7 or 15 µm nearly every label that fills cells is far above
  ×1, because a cell is a clump: on the figure's colour scale (clipped at ×4) the whole diagonal of a disk panel
  is one dark red. The ring beyond a cell's width tells labels apart: single scattered cells fall to about ×1
  or below (no second cell of the kind nearby), while tubules, vessel walls and aggregates stay above ×1.
- `--self-null csr` spreads the label evenly over the whole window instead, empty space included. Tissue never
  fills a window (lumens, the region edge, gaps), so under that null every label looks clumped, more so where
  the tissue is sparse. It is there only to compare with numbers made that way; quote `labelling`.
- `coloc calls` leaves the self rows out. `plot neighbours` colours the dot on the diagonal by the self fold;
  its caption names the other null (`--diagonal framed` puts the dot in a frame with a line in the key,
  `--diagonal blank` draws a grey dot without a fold): see *The whole table at once*.
- `--self` needs the default null (`--expect qi`).

## Soft labels share probability: the ring and the hard row

A soft decode spreads a molecule's probability over several labels. Two labels that the decoder confuses then
appear in neighbouring pixels of the same cells, and the disk fold rises without the two programs being next to
each other. Two checks answer this, and both belong in every claim:

- **the ring** (`ring:15-30` for a 15 µm disk): it has no pixel pair in common with the disk, and pixels that
  far apart rarely belong to the same cell. A signal that is clear in the disk but gone in the ring is contact or
  decoder mixing; one that stays is a neighbourhood.
- **the hard row** (`--hard`): one label per pixel, so shared probability cannot make a pair. A soft result whose
  hard row has the other sign is not called.

## Calls (`cartoagent coloc calls`)

| status | means |
|---|---|
| clear | the 95% interval excludes ×1, \|log2 fold\| ≥ 0.5, the hard row has the same sign, the row is supported with ≥ 8 windows, both labels ≥ 0.2% of the region |
| testable | all of that except the interval, the fold size and the sign of the hard row |
| estimate only | a row exists but is not testable (fewer than 8 windows, no hard row, not supported, or the focus label below 0.2%) |
| not estimated | no row, or the partner is below 0.2% of the region |

- `OUT.replication.tsv`: per partner, regions with a clear call / testable regions. **Replicated** = clear in the
  same direction in at least two thirds of at least three testable regions, and clear in the opposite direction in
  none. The ring is counted the same way; a ring call means its interval excludes ×1. The count is exact: two
  thirds of 6 testable regions is 4, of 9 is 6 (column `needed`). `--replication-share` takes a fraction (`2/3`)
  or a number; write the fraction (`0.667` is read as 2/3, but `0.67` is 67 %, which asks for 5 of 6). The calls
  table stores the share as `2/3`, so
  `plot coloc` counts with the same rule and agrees with `OUT.replication.tsv`.
- The numbers are options with these defaults (`--min-windows`, `--min-log2-fold`, `--min-share`,
  `--replication-share`, `--min-testable`); the Record keeps the ones used. `reason` in `OUT.calls.tsv` says why a
  row is not clear.
- A region too small for 8 windows gives estimates only. Say how many regions were testable ("9 of 14"), and show
  the others as estimates rather than dropping them.

**Several Samples.** Run `coloc` once per Sample (soft and hard), then make one calls table of all of them, with a comma
list of the soft tables and one of the hard tables:
```bash
cartoagent coloc calls <A>.soft.pairs.tsv,<B>.soft.pairs.tsv <A>.hard.pairs.tsv,<B>.hard.pairs.tsv --focus <K> --radius 15 -o <out>
cartoagent plot coloc <out>.calls.tsv -d <ds> [--col-labels '<A>/all=<A>,<B>/all=<B>'] -o <out>
```
- When Samples share a region name (a whole Sample is always `all`), the regions are called SAMPLE/REGION, or
  DATASET/SAMPLE/REGION when one sample id is in two Datasets. `plot neighbours` takes several contacts tables and
  names the regions the same way.
- **Combine only Samples of one joint fit, or of the same external model**: label K must be the same label in all.
  The command stops when the tables name different layers, but Samples fitted one by one can share a layer id.
- **Each region counts once**, also several regions of one Sample or several sections of one patient. "Replicated"
  means repeated over these regions, not over patients: say how many Samples and patients they come from.

## Choosing the regions

The regions decide the answer, so choose them by a rule that does not use the partner you are testing:

- by the focus label alone (for example where it is dense), by anatomy, or by a third label;
- never by where the focus and the partner are both present, and never by looking at a map of the pair first:
  either makes the co-occurrence true by construction.
- Write the rule down in the Runbook note, with the regions it rejected.

## Reading the figure (`cartoagent plot coloc`)

- Rows: partners; columns: regions. Colour: fold on a log2 scale, clipped at ×0.25 and ×4.
- Black frame: clear. Dot on grey: estimate only. White: not estimated.
- Right: "clear / testable" for the disk and for the ring, with ↑ or ↓; black = replicated, grey = not.
- `OUT.coloc.tsv` holds every cell and count that was drawn; `OUT.coloc.caption.md` is a caption to start from.
  It says "draft names" only when the figure shows a draft name: a draft row applied with `--draft-names`,
  names that a `coloc` run with `--draft-names` wrote into the tables, or the Catalog's AI-generated names, which
  nobody approved (unless `--names` renames every row shown). How the AI-generated names are recognised: with
  `-d`, label by label; without it, from the Record of the `coloc` run, which says that such names were read
  but not for which labels, so the caption then says "draft names" when any were.
- `--min-estimated N` shows only the partners with a fold (clear, testable or an estimate only) in at least N
  of the regions shown; `--min-estimated 1` drops the rows that are not estimated anywhere, which a model with
  many labels has plenty of. The caption says how many partners were left out.
- `--col-labels 'ROI=TEXT,...'` shows a region column under another text. The regions keep their names in the
  tables; the drawn table gets a column `col_label`.
- Row labels read `<K>:<name>` by default (`--label-mode K:name`); `--label-mode members:name` gives
  `<K> <name>`, the
  form `plot dotplot` uses, to match the other figures of a page.

### The fold alone (`--style fold`)

For a small figure, about half a page wide (`--print-width-mm 90`), that shows only the fold:

- The cell fill is the fold over chance. There are no black frames, no dots, no "clear / testable" columns and
  no key of call types; the colour bar sits under the grid.
- **Grey** (`--na-color HEX` sets it): not estimated.
- **White stripes over the colour, in a thin grey outline**: an estimate only, that is a fold with too little support for a call (too
  few windows or pairs, no hard-label row, or a rare focus label). This is the default because a fold without
  support should not look as firm as the others. `--estimate-only grey` draws these cells grey, like the cells
  that are not estimated; `--estimate-only fill` draws them like any other cell, and the figure then cannot tell
  them apart (the caption says so). The key has one line for each kind that is on the figure.
- With `--estimate-only grey` the grey cells are of two kinds that look the same: cells without an estimate (no
  row, or the partner is rare in the region) and cells with an estimate that has too little support for a call.
  The key then has one entry that is true of both, "no call" (`--na-label TEXT` words it, in any mode), and the
  caption says how many grey cells are of each kind and names them (row × column as the figure shows them, with
  the reason, such as "only 6 windows"). The Record and the result carry the two counts (`grey_cells`).
- **Testable cells without a clear call** are coloured by their fold like the clear calls (`--no-call fill`, the
  default), so a pale blue cell whose interval includes ×1 can be read as a depletion. `--no-call grey` draws
  them in a lighter grey than the cells without a call (`--no-call-color HEX`), `--no-call hatch` puts grey dots
  over their colour (unlike the white stripes of an estimate only); either gives them a key entry of their own,
  "no clear call" (`--no-call-label TEXT` words it). Do not word it "not significant" unless every such cell's
  interval includes ×1: some have an interval that excludes ×1 but a fold below the threshold, or a hard-label
  run of the other sign. Next to it, the grey entry of `--estimate-only grey` reads "not tested" instead of "no
  call". With any `--no-call` the caption counts the cells of each group (clear calls; no clear call, split into
  those whose interval includes ×1 and the others; not estimated; estimate only) and gives the rule of a clear
  call; `drawn_as` in the drawn table says how each cell was drawn (`no-call`, `no-call-hatch`, `no-call-fill`),
  and the Record and the result carry the counts (`cell_groups`).
- **The clear calls marked** (`--mark-clear outline|dot`): a mark that leaves every fill and every kind of cell as
  it is, on the clear calls only, whatever `--no-call` and `--estimate-only` say. `outline` draws a frame inside
  the cell (`--mark-color`, default black; `--mark-width-pt`, default 0.8), so the frames of neighbouring cells
  never touch and the cells keep their size; `dot` puts a small dot at the cell centre (`--mark-size-mm`, default
  0.45 of the shorter side of a cell), black on a light fill and white on a dark one unless `--mark-color` is
  given. With `--no-call fill --estimate-only grey` every testable cell is coloured by its fold, the clear calls
  are framed and grey means not testable (`--na-label "not testable"`). The mark has a key entry of its own after
  the grey ones, "clear call" (`--mark-label TEXT` words it), never merged with another. The caption says what the
  mark means with the rule of a clear call and counts the cells of each group, as with `--no-call`; the drawn
  table gets a column `mark` (`outline`, `dot` or empty), and the Record and the result carry `mark_clear` and
  `mark_count`. A frame marks the few clear calls and keeps every colour true; prefer it to greying out the many
  cells without a clear call when the colours of those cells matter.
- The colour bar reads "fold over chance (obs/exp)" with the radius, and its ticks ×0.25 to ×4.
  `--color-ticks log2` labels the same places −2, −1, 0, 1, 2 (the log2 of the fold; the colours and the clip at
  ×0.25 and ×4 do not change), and the title then starts with "log₂", so that the title and the ticks agree with
  the colour bar of `plot neighbours` beside it. `--color-title TEXT` words the title (`"log₂ fold"`: the
  subscript is drawn in the figure's font; `\n` breaks the line); with a title of your own, make it say the same
  as the ticks.
- Column names are upright when each fits its column, else turned; `--col-rotation 45` slants them.
- **The colour alone carries no interval.** A strong colour is not a clear call. The calls stay in
  `OUT.calls.tsv`, `OUT.replication.tsv` and the drawn table (`status`, `call`, and `drawn_as` for how each cell
  was drawn), and the caption says where they are and how many partners are replicated. Quote them with the
  figure.

## The whole table at once (`cartoagent coloc --contacts-table`, `cartoagent plot neighbours`)

`plot coloc` shows one focus label against its partners, region by region. `plot neighbours` draws the
co-localization matrix: every label against every label, a first look at which labels sit together before you
choose a focus. Two commands:

```bash
cartoagent coloc -d <ds> -m <model> -r <rois>.geojson -k all --radii 7,15,30 --contacts-table -o <out>
cartoagent plot neighbours <out>.contacts.tsv -d <ds> -o <out>
```

### The plain figure

One panel, the same labels in the same order on rows and columns, the size key and the colour bar at the right.

- **A row** is the label whose neighbourhood is described; its name is followed by the label's share of the
  region. **A column** is the neighbouring label.
- **Dot size** = the share of the row label's neighbours that are the column label, the label itself included.
  It is a share of the row, so it is not symmetric: when A is rare and B common, most neighbours of A can be B
  while few neighbours of B are A.
- **Dot colour** = log2 fold over chance of the pair (the null of `coloc`), blue below 0, red above, clipped at
  ±2 (×0.25 and ×4; `--vlim`). It is the same in row A, column B and in row B, column A.
- **The diagonal** is the label next to itself: usually the largest dot of its row. Its colour is the label's
  own fold, measured against another null (*A label next to itself*): it says how much the label clumps, and is
  not on the scale of the other dots. A table without that fold (an older one, or `coloc --no-self`) gives
  light grey dots there.
- **Sphere or shell.** The default band is a disk: every neighbour within 15 µm of the label (the table's
  second-largest radius). `--band ring:15-30` draws the shell from 15 to 30 µm instead, which shares no pixel
  pair with the disk. A red dot in the disk that is pale in the shell is contact or decoder mixing; one that
  stays red is a neighbourhood. To compare the two row by row, give the second figure the order of the first:
  `--rows @<out>.neighbours.tsv:a`.
- **A big pale dot** is a common neighbour that is there because it is common. **A small dark red dot** is a
  rare neighbour that is there far more often than chance. Read size and colour together.
- **Nothing else is on the picture. Read `<out>.neighbours.caption.md` with it**: the band, soft or hard
  labels, both nulls, how many labels are below `--min-share` and not shown, how many cells have too few pairs
  for a reliable fold, the regions and windows, and "draft names" when the names are drafts.
- **A cell with too few pairs** (fewer than 20 seen, 10 expected or 3 windows) is drawn like any other dot,
  with the fold it has (light grey when it has none). The caption counts these cells and
  `<out>.neighbours.tsv` names them (`kind` unsupported): check there before you quote a dot, or draw them as
  empty rings with `--mark unsupported`. Two labels that are hardly ever next to each other are such cells or
  empty cells, not always dark blue dots.
- **The colour has no interval.** A claim about a pair goes through `coloc calls`, with the hard-label run
  (`coloc --hard --contacts-table`, drawn the same way).
- A fold below ×1 is "less than its share of this label's neighbourhood", not repulsion (see *The null*).

### The table (`OUT.contacts.tsv`)

- One row per region, disk or ring, and **ordered** pair of labels `a`, `b`. A label with itself (`a` = `b`)
  and, after a short `-k` list, the label `other` are rows too.
- `obs` = pairs counted from `a` to `b`, summed over the windows. `row_total` = `obs` summed over every label
  `b`, the label itself and the labels left out by `--report-min-share` included. `row_share` = `obs` /
  `row_total`. With no label left out, the shares of one label `a` sum to 1.
- `fold`, `log2fold`, `ci_lo`, `ci_hi`, `n_windows`, `supported` are those of the pair in `OUT.pairs.tsv`, the
  same for (`a`, `b`) and (`b`, `a`): the `obs` of the pairs table = (`obs` of `a`,`b` + `obs` of `b`,`a`) / 2,
  its `exp` likewise, its `fold` = the sum of the two `obs` / the sum of the two `exp`.
- The `a` = `b` rows have the fold of the label with itself, and `null` says which null each row has.

### Options

Each adds to the plain figure; none is needed for a first look.

| option | what it does |
|---|---|
| `--band 15,ring:15-30` | two panels side by side, the disk and its shell (column names are then upright) |
| `--roi NAME` / `--by-roi` | one region / one panel per region, each title with the number of windows of its null (`--panel-cols N` sets the panels per row) |
| `--rows`, `--cols` | label numbers or `@FILE`, in that order; `--cols all` shows a few row labels against all of them |
| `--min-share 0.01` | labels below this share of the region are not shown (they stay in the shares and the null) |
| `--order cluster\|share\|given` | cluster (default): labels with alike folds side by side; `--cluster-on share`, `--cluster-metric correlation` change what is clustered |
| `--row-share none`, `--label-mode`, `--title ''` | row names without the share; `K:name` or `K` in place of `K name`; no title line |
| `--vlim 1` | another colour limit, in log2 fold |
| `--mark unsupported` | cells with too few pairs as empty rings with a slash: size only, never a fold |
| `--mark ci` | a black corner on the cells whose 95% interval excludes ×1 (one region per panel) |
| `--summary median` | several regions: the median of the regions' own folds, each region counting once; `--min-regions N` (default 2) leaves cells with a fold in fewer regions grey; `--mark agree` marks the cells where the regions agree |
| `--diagonal framed\|blank` | the diagonal in a frame with a line in the key / without a fold |
| `--share-of others` | the label itself left out of the share (its cell is shaded), for a label so clumped that its other dots are specks |
| `--size-scale linear\|log1p`, `--size-max SHARE\|auto` | another size scale (default: area grows with the square root of the share and 100% fills a cell, as `plot crosstab --style dot`); `--size-s0` bends `log1p` |
| `--print-width-mm 89` | the whole figure at that printed width |
| `--style heatmap` | the fold alone as the cell fill; also from `OUT.pairs.tsv`; `--lower TABLE` puts a second table below the diagonal |
| `--layout full` | the figure with everything written on it: key under the panels, slashed rings, framed diagonal, notes, long title |

Notes on some of them:

- **Regions together.** Without `--roi`, `obs` and `exp` are summed over the regions, so a large region
  outweighs the small ones: the caption names the region that gives the most pairs, and the command warns when
  that is more than half. Look at `--by-roi`, or use `--summary median`, before reading the figure as all
  regions. A small region has few windows and so few reliable folds.
- **Draw the regions with some tissue around the structure.** Inside a region that holds almost only two or
  three labels, those labels are everyone's neighbours and the null already expects that: the figure is a few
  big pale dots. With the surrounding tissue in the region (for example `roi detect --pad`), the labels of the
  structure, of its edge and of the tissue around it separate into blocks.
- **Two figures you compare need one order and one size scale.** The order differs between tables (give the
  second `--rows @<out>.neighbours.tsv:a`); the default size scale is the same for every figure, and a
  `--size-max` you give must be given to both.
- **`--summary median`**: the drawn table has `n_supported` (how many regions gave a fold) and `n_agree`; the
  dot size is the median of the regions' shares. A cell needs a fold in at least two regions, since one region
  is not a median; many grey cells say that the pairs were measured in one region only. `--mark agree` needs at
  least three regions on the median's side of ×1, and two thirds of those with a fold: the median is always on
  the side of the majority, so two of three would say nothing. It is the side alone.
- **A mark is not a call.** `--mark ci` and `--mark agree` lack the hard-label check and the size of the fold;
  the call for a pair is made by `coloc calls`. In a heatmap the mark is a black dot in the middle of the cell.
- **`--style heatmap`** hides how common each neighbour is: do not read a rare pair as a large neighbourhood.
  Darker grey = a label with itself without a fold; light grey with a slash = too few pairs; light grey = no
  pair counted; the diagonal with a self fold is framed. With `--lower <out>.hard.pairs.tsv` a pair that is red
  above the diagonal and pale below is a soft-label result that the hard labels do not repeat (refused for
  dots: a dot's size differs both ways, so half a matrix would hide half of the sizes).
- **`--size-scale log1p`** draws dot area in proportion to log(1 + share / s0); with the default `--size-s0 1`
  the dots come out nearly alike, `--size-s0 10` keeps more of the difference. Compare sizes with the key.
- `OUT.neighbours.tsv` holds every cell that was drawn (`kind`: dot, self fold, self, unsupported, empty; in a
  heatmap also fold and absent).

## Limits

- Hexagon-level co-location is `cartoagent hosts`; the same-molecule overlap of two layers is `cartoagent
  crosstab`. Neither is a neighbourhood test.
- `coloc` counts one Sample per run. For several Samples run each and join them in `coloc calls` (*Several Samples*,
  above).
- Whole-section runs are possible (no `-r`), but then one null covers very different tissues; regions are better.
- `--expect nbr` is the null of earlier analyses, for hard labels only; use it only to compare with old results.
