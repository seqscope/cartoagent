# Section identification: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook
they would leave results with no Record. Use them only when the user asks for that.

`cartoagent sections detect` finds the sections of one Sample and writes one CartoScope ROI per section, in the
Catalog's µm frame, so any command that takes `-r` can then run per section.

## Where the work goes

Work in the Runbook: `-o <runbook>/common/<NN>-<what>/cache/sections/<prefix>` while exploring; once the sections
are settled, the detection is a notebook step of that group with `out="results/sections/<prefix>"`, and the
reviewer's grouping file is kept at the top of the Runbook like other hand-made inputs (skill `cartoagent`, *Where
outputs go*). In a Runbook of the earlier layout (one with `run.sh`) write to `<runbook>/results/sections/<prefix>`.

Write the completion criteria (`procedure.md`, "Completion criteria") into the first note of the Runbook's first
notebook before running.

## Values: the Parameter file

Every detection value is a dataset value with no default: it comes from a flag or from the Runbook's Parameter file
(`params/sections.yaml`, module `sections`; see `cartoagent params show`). A first run on a new Dataset exits 4 and
names each missing `sections.<key>`. Ask the user where the values should come from: their own choice, or a
cartoagent-lite profile copied in with `cartoagent params init --from <profile dir> -o <runbook>/params/sections.yaml`
(every value INHERITED; review each one). Never make up values to get past exit 4.

## Input: `--source`

| The Sample has | `--source` | Path |
|---|---|---|
| a model with hexagon PMTiles | `hex[:MODEL]` (what `auto` picks first) | point lattice: touching serial sections are split on the lattice, and review flags are listed |
| no hexagons, a raster basemap or model raster | `raster[:NAME]` (auto prefers `sge`, then `dapi`) | density raster at `--um-per-bin`; the pixel intensity is the density |
| cell centroids only | `cells[:CELL_MODEL]` | centroid counts per bin |
| a raster the user made (e.g. an image-derived tissue mask) | `npz:FILE[:KEY]`, and `--cores KEY` for the two-signal path | density, or extent + cores |

A diffuse transcript lawn between sections makes a density mask bridge them; an image-derived extent plus nuclei
cores (`--cores`) resolves that best (`procedure.md`, "Mask failure modes").

## 1 · Detect

```bash
cartoagent sections detect <ds> -s <sample> --source auto --params <runbook>/params/sections.yaml \
    --title <short title> -o <runbook>/common/<NN>-<what>/cache/sections/<prefix>
```

- Density path: before choosing `--min-count`, look at the histogram in `<out>.mask.png`; it also shows the source
  with the mask outline. One group means no background to remove: do not count-mask. With a background group,
  `--min-count-auto` sets the floor in the valley below the highest-count group and refuses when it cannot stand
  behind one (exit 4: read the histogram and pass `--min-count`). The hex source counts every hexagon as tissue and
  refuses both flags.
- On a raster path, `signal_in_sections` (printed as a share) says how much of the signal the mask kept: check that
  a mask does not simply discard tissue.

## 2 · Review

Open `<out>.review.png` (and `<out>.mask.png` on a raster path) and look at it yourself before saying anything
about the sections. The mask figure shows what the mask left out, which the review figure cannot.

Exit 3 with status `review-needed` means the point path raised review flags (`<out>.sections_review.tsv`).
Everything is already written. Walk the user through each flag and show the choices:

- **accept**: the sections are right as they are; rerun with `--accept-flags` so the notebook step exits 0;
- **pin a grouping**: the user gives the grouping (step 3);
- **stop**.

To change the grouping, rerun `detect` with other `--merge-gap-um`, `--merge-diameter-um`, `--merge-max-area-mult`,
`--merge-frag-reach-um` with `--merge-size-frac`, `--merge-absorb-frac`, `--min-area-um2` or `--min-count` values.
Fit across every reviewed slide of the Runbook, and record each changed value with its reason in the Parameter
file.

## 3 · Pin

```bash
printf '2,3\n7,8,9\n' > <runbook>/<prefix>.groups.txt   # one merged section per line; a hand-made input
cartoagent sections pin --fixture <out>.sections.npz --groups <prefix>.groups.txt --params <the same file>
```

Exit 0 means every pair of components agrees with the review; exit 4 lists the pairs that do not. The groups file is
a hand-made input kept at the top of the Runbook; keep the fixture with it and put the `pin` line in its notebook
(the script, in a Runbook of the earlier layout). `pin` replays the merge step only (not the point path's lattice
split).

## 5 · Catalog

```bash
cartoagent sections catalog --sections <out>.sections.tsv --mapping mapping.tsv \
    --rois <out>.sections.rois.geojson -o <runbook>/common/<NN>-<what>/cache/sections/catalog.tsv
```

An unmapped, unknown or twice-mapped detection, a `ref_id` with no or several `mapped` rows, or a `ref_id` on an
excluded row exits 4: fix the mapping, not the code. The catalog comes with `<stem>.excluded.tsv`. With `--rois`
each reference id gets its own ROI (`<stem>.ref_<id>.geojson`, over-split pieces unioned).

## Use the sections

Every section is a CartoScope ROI: `<out>.S01.geojson` per detection (or `<stem>.ref_<id>.geojson` per reference
id), and all of them in `<out>.sections.rois.geojson`. Pass one file per section to commands that need exactly one
ROI (`markers`, `de region`, `roi make --from`), or the collection to commands that take every ROI in a file
(`composition`, `crosstab`, `draw`, `roi show`, `extract`). The ROIs follow the mask on a raster path (tissue the
opening trimmed at an edge lies outside); on the hex path every hexagon is inside its section's outline.
`<out>.hexagons.tsv` gives each hexagon its section (`roi from-hex --labels ... --label-col section_id`).

## Files and frame

Every output name starts with the `-o` prefix (`<out>.sections.tsv`, `<out>.sections.npz`, `<out>.review.png`,
`<out>.mask.png`, `<out>.sections_review.tsv`, the ROI files above). Bboxes, centroids and ROIs are in the Catalog's
µm frame; an npz source without `origin_um` is in the raster's own frame: say so. A slide-wide orientation transform
does not register neighbouring sections to each other: `align search` does that for a pair.

## Report back, in a Runbook

Besides what `SKILL.md` lists, give the source and path. Record the source, the values and the user's grading in the
note above the step that uses them.
