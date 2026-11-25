# Do two labels sit next to each other? (`cartoagent coexp`): the details

The short recipe is in the skill (section 2a). This page says what the numbers mean and how to read them.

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
- The Record (`OUT.coexp.provenance.json`) lists, per region, the windows used, how many lay mostly outside the
  region and how many held too few tokens.

## Soft labels share probability: the ring and the hard row

A soft decode spreads a molecule's probability over several labels. Two labels that the decoder confuses then
appear in neighbouring pixels of the same cells, and the disk fold rises without the two programs being next to
each other. Two checks answer this, and both belong in every claim:

- **the ring** (`ring:15-30` for a 15 µm disk): it has no pixel pair in common with the disk, and pixels that
  far apart rarely belong to the same cell. A signal that is clear in the disk but gone in the ring is contact or
  decoder mixing; one that stays is a neighbourhood.
- **the hard row** (`--hard`): one label per pixel, so shared probability cannot make a pair. A soft result whose
  hard row has the other sign is not called.

## Calls (`cartoagent coexp calls`)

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
  `plot coexp` counts with the same rule and agrees with `OUT.replication.tsv`.
- The numbers are options with these defaults (`--min-windows`, `--min-log2-fold`, `--min-share`,
  `--replication-share`, `--min-testable`); the Record keeps the ones used. `reason` in `OUT.calls.tsv` says why a
  row is not clear.
- A region too small for 8 windows gives estimates only. Say how many regions were testable ("9 of 14"), and show
  the others as estimates rather than dropping them.

## Choosing the regions

The regions decide the answer, so choose them by a rule that does not use the partner you are testing:

- by the focus label alone (for example where it is dense), by anatomy, or by a third label;
- never by where the focus and the partner are both present, and never by looking at a map of the pair first:
  either makes the co-occurrence true by construction.
- Write the rule down in the Runbook note, with the regions it rejected.

## Reading the figure (`cartoagent plot coexp`)

- Rows: partners; columns: regions. Colour: fold on a log2 scale, clipped at ×0.25 and ×4.
- Black frame: clear. Dot on grey: estimate only. White: not estimated.
- Right: "clear / testable" for the disk and for the ring, with ↑ or ↓; black = replicated, grey = not.
- `OUT.coexp.tsv` holds every cell and count that was drawn; `OUT.coexp.caption.md` is a caption to start from.
  It says "draft names" only when the figure shows a draft name: a draft row applied with `--draft-names`, or
  names that a `coexp` run with `--draft-names` wrote into the tables (unless `--names` renames every row shown).
- Row labels read `<K>:<name>` by default (`--label-mode K:name`); `--label-mode members:name` gives
  `<K> <name>`, the
  form `plot dotplot` uses, to match the other figures of a page.

## Limits

- Hexagon-level co-location is `cartoagent hosts`; the same-molecule overlap of two layers is `cartoagent
  crosstab`. Neither is a neighbourhood test.
- One Sample per run. For several Samples run each and compare the calls.
- Whole-section runs are possible (no `-r`), but then one null covers very different tissues; regions are better.
- `--expect nbr` is the null of earlier analyses, for hard labels only; use it only to compare with old results.
