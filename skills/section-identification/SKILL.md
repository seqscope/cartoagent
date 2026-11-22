---
name: section-identification
description: >
  Find the Tissue sections on a slide or chip with cartoagent (`sections detect`): split and rejoin torn pieces,
  number them, write one ROI per section, review the figure with the user, pin the grouping, and map ids to a
  section catalog. Use for "how many sections are on this slide", "detect / number the sections", "one ROI per
  section", "per-section composition", "section catalog", "the section merge looks wrong".
---

# Section identification

**Scope in full.** Find the Tissue sections on a slide or chip with cartoagent (`sections detect`): mask, split and
rejoin the pieces of torn sections, number them (S01, S02 ...), and write one CartoScope ROI per section so every
`-r` command can run per section. Covers choosing the input (hexagons, a raster PMTiles, cell centroids, a user
.npz), the mandatory look at the review figure with the user, review flags (exit 3), pinning the reviewed grouping
as a pairwise test (`sections pin`), and mapping detection ids to persistent reference ids (`sections catalog`,
including vision-model drafts of the mapping). Use for "how many sections are on this slide", "detect / identify /
number the sections", "split the chip into sections", "one ROI per section", "per-section composition", "map
sections to the mounting image", "build a section catalog", "the section merge looks wrong", "pin the section
grouping".

One Sample can hold several Tissue sections (serial sections, or several specimens on one chip). `sections detect`
finds them and writes one ROI per section, in the Catalog's µm frame, so any command that takes `-r` can then run
per section. The procedure, its failure modes and the reasons behind each rule are in
[reference/procedure.md](reference/procedure.md); read it before the first run on a new slide.

Two id tiers: **detection ids** (S01, S02 ..., row bands by centroid y, then x) are reproducible on the same mask
but change when the detected set changes. **Reference ids** come from a reviewed mapping (`sections catalog`) and
are the persistent ones. Never cite a detection id as a reference id, and never invent a reference id for tissue
the mounting record does not number.

## 0 · Before running

- Work in the Runbook: `-o <runbook>/common/<NN>-<what>/cache/sections/<prefix>` while exploring; once the
  sections are settled, the detection is a notebook step of that group with `out="results/sections/<prefix>"`,
  and the reviewer's grouping file is kept at the top of the Runbook like other hand-made inputs (skill
  `cartoagent`, *Where outputs go*). In a Runbook of the earlier layout (one with `run.sh`) write to
  `<runbook>/results/sections/<prefix>`.
- Every detection value is a dataset value with no default: it comes from a flag or from the Runbook's Parameter
  file (`params/sections.yaml`, module `sections`; see `cartoagent params show`). A first run on a new Dataset
  exits 4 and names each missing `sections.<key>`. Ask the user where the values should come from: their own
  choice, or a carto-ops profile copied in with `cartoagent params init --from <profile dir>` (every value
  INHERITED; review each one). Never make up values to get past exit 4.
- Write the completion criteria (reference, "Completion criteria") into the first note of the Runbook's first notebook before running.

## 1 · Choose the input

| The Sample has | `--source` | Path |
|---|---|---|
| a model with hexagon PMTiles | `hex[:MODEL]` (what `auto` picks first) | point lattice: touching serial sections are split on the lattice, and review flags are listed |
| no hexagons, a raster basemap or model raster | `raster[:NAME]` (auto prefers `sge`, then `dapi`) | density raster at `--um-per-bin`; the pixel intensity is the density |
| cell centroids only | `cells[:CELL_MODEL]` | centroid counts per bin |
| a raster the user made (e.g. an image-derived tissue mask) | `npz:FILE[:KEY]`, and `--cores KEY` for the two-signal path | density, or extent + cores |

A diffuse transcript lawn between sections makes a density mask bridge them; an image-derived extent plus nuclei
cores (`--cores`) resolves that best (reference, "Mask failure modes").

## 2 · Detect

```bash
cartoagent sections detect <ds> -s <sample> --source auto --params <runbook>/params/sections.yaml \
    --title <short title> -o <runbook>/common/<NN>-<what>/cache/sections/<prefix>
```

- Density path: before choosing `--min-count`, look at the histogram in `<out>.mask.png`. One group means no
  background to remove: do not count-mask. With a background group, `--min-count-auto` sets the floor in the valley
  below the highest-count group and refuses when it cannot stand behind one (exit 4: read the histogram and pass
  `--min-count`). The hex source counts every hexagon as tissue and refuses both flags.
- Read the printed line: `components -> sections (merge threshold … µm)`. A threshold of 0 means nothing merged
  on distance. A nonzero threshold can still merge a slide with no torn sections, so the figure is the check.
- On a raster path, `signal_in_sections` (printed as a share) says how much of the signal the mask kept.

## 3 · Gate: look at the figures, then the user grades them

**Open `<out>.review.png` and look at it yourself (and `<out>.mask.png` on a raster path) before saying anything about the
sections.** Then show the review figure to the user and ask them to grade it. It fills each section in one colour
and outlines and numbers every pre-merge component, so a merge reads as several outlines in one colour. Record the
answer in the user's terms: the **printed component numbers** that belong together. The mask figure shows what the
mask left out, which the review figure cannot.

Exit 3 with status `review-needed` means the point path raised review flags (`<out>.sections_review.tsv`):
`possible_fragment`, `possible_touching_pair`, or `split_check_not_run` (a slide of at most two sections, where no
touching-pair check runs). Everything is already written. Walk the user through each flag and show the choices:

- **accept**: the sections are right as they are; rerun with `--accept-flags` so the Runbook script exits 0;
- **pin a grouping**: the user gives the grouping (step 4);
- **stop**.

If the grouping disagrees, change values, not the grouping: rerun `detect` with other `--merge-*`,
`--min-area-um2`, `--min-count` values (each maps to a failure mode in the reference). Fit across every reviewed
slide of the Runbook, never one slide at a time, and record each changed value with its reason in the Parameter
file.

## 4 · Pin

```bash
printf '2,3\n7,8,9\n' > <runbook>/<prefix>.groups.txt   # one merged section per line; a hand-made input
cartoagent sections pin --fixture <out>.sections.npz --groups <prefix>.groups.txt --params <the same file>
```

Exit 0 means every pair of components agrees with the review; exit 4 lists the pairs that do not. A matching
section count is not a pass: two groupings can share a count. Keep the fixture and the groups file in the Runbook
and put the `pin` line in its script. `pin` replays the merge step only (not the point path's lattice split).

## 5 · Map and catalog

Write `mapping.tsv` with columns `detection ref_id status confidence notes`; `status` is `mapped`, `over-split`
(extra pieces of a reference section; exactly one row per `ref_id` is `mapped`), `debris` or `unlabeled`. The user
maps from the review figure and the mounting record. For many sections a vision model may draft the mapping for the
user to check (reference, "Vision drafts of a mapping"); it stays a draft until the user confirms it.

```bash
cartoagent sections catalog --sections <out>.sections.tsv --mapping mapping.tsv \
    --rois <out>.sections.rois.geojson -o <runbook>/common/<NN>-<what>/cache/sections/catalog.tsv
```

An unmapped, unknown or twice-mapped detection, a `ref_id` with no or several `mapped` rows, or a `ref_id` on an
excluded row exits 4: fix the mapping, not the code. With `--rois` each reference id gets its own ROI
(`<stem>.ref_<id>.geojson`, over-split pieces unioned).

## 6 · Use the sections

Every section is a CartoScope ROI: `<out>.S01.geojson` per detection (or `<stem>.ref_<id>.geojson` per reference
id), and all of them in `<out>.sections.rois.geojson`. Pass one file per section to commands that need exactly one
ROI (`markers`, `de region`, `roi make --from`), or the collection to commands that take every ROI in a file
(`composition`, `crosstab`, `draw`, `roi show`, `extract`). The ROIs follow the mask on a raster path (tissue the
opening trimmed at an edge lies outside); on the hex path every hexagon is inside its section's outline.
`<out>.hexagons.tsv` gives each hexagon its section (`roi from-hex --labels ... --label-col section_id`).

## Report back

State the counts (components -> sections -> reference sections, with excluded rows), the source and path, the merge
threshold, the floor and how it was set, the flags and what the user decided, the pin result as agreeing pairs over
total pairs, and the frame (Catalog µm; name any transform to the mounting image's orientation and its direction).
Record the source, the values and the user's grading in the note above the step that uses them.
