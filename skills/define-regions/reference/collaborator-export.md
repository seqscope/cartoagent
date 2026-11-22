# Exporting ROIs to a collaborator

A package for a collaborator should let them compute on the ROIs without a clarifying round trip and without
getting the coordinate frame wrong. `cartoagent roi export` builds it locally; the user sends it.

```bash
cartoagent roi export <ds> -s <sample> -m <model> -r <a>.geojson -r <b>.rois.geojson \
    --limitations limitations.md --asks asks.md -o <runbook>/common/<NN>-<what>/cache/export/<recipient>
```

Output folder:

- `rois/`: copies of the ROI files, byte for byte.
- `MANIFEST.json`: Dataset id, Catalog URL, Sample and Model; `coordinate_frame` ("Catalog µm; CartoScope shows
  these as EPSG:3857 metres"); per file the features (title, bbox, area, colour, scalar properties), the file's
  bbox and area computed with shapely from the geometry being shipped, and `derived_from` (the command and its
  parameters, read from the provenance JSON next to the file, or from one in its folder or the folder above
  that lists the file among its outputs, such as `review.provenance.json` of `roi review build`; `unknown` for a
  file drawn in CartoScope);
  `known_limitations`; `asks`.
- `README.md`: a status checklist (exported, verified, reviewed, sent) and a message draft marked **UNSENT**.
- `export.provenance.json`.

`export` refuses an empty file, a file with no features, two files with the same name and duplicate ROI titles
(within or across files). A missing file exits 4. An existing package is overwritten only with `--force`.

## 1. Declare the frame

The frame is what most often goes wrong on the other side. The manifest states the unit and what the
coordinates are not (EPSG:3857 is only how the viewer displays them). The per-file bboxes are computed at export
time, so a frame mismatch shows at a glance. Before ticking `verified`, check that the bboxes fall inside the
Sample bbox (`cartoagent info`) and where the ROIs were drawn (`roi show`).

## 2. Limitations first

Write everything that could mislead the recipient into `--limitations` (a Markdown list), and say it before the
asks:

- classes that merge things the recipient may want separate, with the measured composition, and which file
  answers the narrow question instead;
- lists that are a lower bound by construction, and why;
- what the section does not contain;
- resolution floors (structures smaller than the segmentation can resolve are invisible).

Without `--limitations` the README says none were given; add them before sending.

## 3. Rank the asks

Number what you want back in priority order (`--asks`, a Markdown list) and say what each item completes. A
collaborator who does only item 1 has still moved the project forward; an unranked wish list gets all or
nothing.

## 4. Pass on failed attempts with their mechanism

If you already tried something that failed, say what failed and why, so the recipient does not repeat it. For
example, re-fitting a topic model on one tissue subset at the full number of factors leaves most factors empty
(and a best-match score then looks perfect), and removing a tissue changes both depth and composition unless a
depth-matched random-subset control is run alongside.

## 5. Let the package check itself

Bboxes, areas and feature counts come from the files being shipped, never copied in. Read the one-screen summary
`export` prints (counts and bboxes) before reporting.

## 6. The user sends

cartoagent never sends, uploads or emails anything. Show the user the README and the draft, let them edit it,
and leave the `reviewed` and `sent` boxes for them to tick.
