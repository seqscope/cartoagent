---
name: define-regions
description: >
  Define regions of interest (ROIs) for cartoagent as CartoScope-format GeoJSON in µm: detect structures or hot
  spots (`roi detect`), make boxes, circles, polygons and rings, import ROIs drawn in CartoScope, review, stage
  and export them. Use for "find the glomeruli / follicles / infiltrates", "where are the X", "use my drawn
  region", "make an ROI / box", "control region", or before any per-region composition, markers or DE.
---

# Define regions

**Scope in full.** Define regions of interest (ROIs) for cartoagent as CartoScope-format GeoJSON in µm: detect
compact structures, program hot spots or fixed-size fields (`roi detect`), make boxes, circles, polygons, rings and
buffers, import ROIs drawn in CartoScope or read from a saved Bookmark (`roi from-bookmark`, opt-in), build ROIs
from cells or hexagon labels, one ROI per Tissue section (`sections detect`), domain ROIs (`domains compose`),
review them (`roi show`), stage them for CartoScope (`roi pack`, `cartoscope stage`), review cells by eye (`roi
review build|merge`) and package ROIs for a collaborator (`roi export`). Use for "find the glomeruli / follicles /
islets / infiltrates / tumour nests", "where are the X", "use my drawn region", "the ROIs of this bookmark", "make
an ROI / box / circle / polygon", "lesion", "control region", "one ROI per section", "put these ROIs into
CartoScope", "send ROIs to a collaborator", or before any per-region composition, markers, crosstab or DE.

An ROI file is a CartoScope single-ROI wrapper (`catalogId`, `title`, `color`, `geometry`) in the Catalog's µm
frame (the coordinates CartoScope shows). punkst, pmpoint and CartoScope read the files cartoagent writes.
Write them under the Runbook: `-o <runbook>/common/<NN>-<what>/cache/roi/<prefix>` while exploring, and from a
notebook step with `out="results/<prefix>"` once another notebook or a display item reads them (skill
`cartoagent`, *Where outputs go*; in a Runbook of the earlier layout, one with `run.sh`, keep writing to
`<runbook>/results/roi/<prefix>`). Knobs, pick rules and the
CartoScope round trip: [reference/regions.md](reference/regions.md).

## Choose the route (ask when unclear)

| The user describes | Route |
|---|---|
| compact, round structures | `roi detect --shape circle` |
| compact, irregular (infiltrates, nests, hot spots of a program) | `roi detect --shape blob` |
| coarse zones (cortex vs medulla), a diffuse program, a gradient, a "lesion" with no compact marker | **do not detect**: ask for a CartoScope-drawn ROI, or propose `roi make --rect/--polygon` from coordinates read off an overview and confirm them |
| a region the user drew | `roi make --from <export> --name <name>`, then `roi show` to confirm where it lands |
| ROIs downloaded from the browser (download file or a Playwright result file) | `roi make --from <file> --from-name <title> --name <name>`; `roi show -r <file>` reads every ROI in it |
| ROIs of a saved CartoScope Bookmark | `roi from-bookmark BOOKMARK_ID|URL -o <prefix>` (opt-in: when it exits 4 "not configured", use the browser route). Writes `<prefix>.rois.geojson`, one ROI file per title, `<prefix>.bookmark.json` and `<prefix>.<layer>.colors.tsv`. Exit 5 = ROIs stored without geometry: nothing is written; use the browser route |
| a control next to a focal structure (ROI vs surroundings) | `roi make --from <hot>.geojson --ring GAP,OUTER [-d <ds> --within-layer <model> --within-factors <K,K>]` |
| fields of a fixed size for magnified views ("best 3 fields of W x H") | `roi detect --shape window --size W,H --top N` |
| "affected vs unaffected", "disease vs control" | **ask first**: separate Samples (`-s`, whole Sample or matched boxes) or two regions of one section? |
| a control region | a ring around the structure (`--ring`, kept to the same tissue with `--within-factors`), or a matched-size box or circle in comparable tissue away from it (or `markers --rest`) |
| one ROI per segmented cell in a region (e.g. to review cells in CartoScope) | `roi from-cells <ds> -r <parent>.geojson [--exclude <drawn>.geojson --exclude-distance <um>] -o <prefix>` (the distance has no default: ask, or take it from the Runbook's Parameter file) |
| zones from a hexagon labelling (top factor, or a label table) as ROIs | `roi from-hex <ds> -m <model> [-r <roi>] [--simplify 1] [--min-hex N] -o <prefix>`; holes are dropped from the ROIs and written as `role: hole` features for display |
| many ROIs to load into one CartoScope Bookmark | `roi pack <rois>.geojson -d <ds> -o <prefix>` (fits the 400 KB Bookmark item; nothing is uploaded) |
| one ROI per Tissue section of a slide or chip | skill `section-identification` (`sections detect <ds> -s <sample> -o <prefix>`; look at `<prefix>.review.png` with the user; exit 3 = review flags to show) |
| "partition the tissue into domains" | skill `tissue-domains` (`domains partition` writes the classes and their domains as one ROI file) |
| domains at mixed granularity (a coarse cut, a few classes opened up) | `domains tree <prefix> -o <dir>`, then `domains compose <prefix> --tree <dir>/tree.json --expand <CLASS> [--max-kb 300] -o <frontier>.geojson` (skill `tissue-domains`) |
| the same region on another Sample of the tissue (serial section, other platform) | `align search` (checked with the user), then `align apply <rigid>.json -r <roi>.geojson -o <roi>.moved.geojson` (skill `spatial-maps`, reference "Two sections of one block") |
| which existing labels (hand-drawn ROIs, a reviewed partition) cover each region | `roi concordance --regions <p>.geojson --anchors <a>.geojson [--rename <map>.tsv] -o <out>.tsv` |

## Detect

```bash
cartoagent info <ds> -s <sample> -g <G1,G2,...>        # markers on the panel?
cartoagent roi detect -d <ds> -s <sample> -m <model> -g <G1,G2> --shape circle --name <prefix> \
    [--bbox x0,y0,x1,y1] -o <runbook>/common/<NN>-<what>/cache/roi/<prefix>
cartoagent roi detect -d <ds> -s <sample> -m <model> -k <K,K> --shape blob --min-mass 2000 --name <prefix> -o ...
```
- `-g` lets marker genes vote for factors (table `<out>.factors.tsv`, log names the picks); `-k` targets factors
  directly once known; `-l <layer>` detects on another decode layer (e.g. a cell model per pixel).
- **Comparing models in the regions?** Use `--target genes -g <G1,G2,...>`. The genes' own molecules are then
  the target and no model is involved, so no model defines the regions it is scored in. A gene's share of a
  structure's molecules is small (a few %), so lower `--min-frac` (about 0.1–0.2 for a 5–10 gene set). Add genes of
  the other cell types the structure is dense in, and drop genes that other tissue also expresses. Check that the
  same ROIs come back at two thresholds.
- Outputs: `<out>.rois.tsv` (`roi_id kind cx cy radius area score n_molecules factors genes target_mass ...`),
  `<out>.rois.geojson` (all), `<out>.<roi_id>.geojson` (each), `<out>.overview.png`.
- The first run streams the Sample's molecules (tens of seconds remotely; cached afterwards). `--bbox` limits
  the search for a quick look.
- **Open `<out>.overview.png` and look at it after every run** and tune (reference) before reporting any count.

## Window fields

```bash
cartoagent roi detect -d <ds> -s <sample> -m <model> -k <K,K> --shape window --size <W,H> --top 3 \
    [--within-factors <host K,K> --min-host <share>] [--bbox ...] --name <prefix> -o .../roi/<prefix>
cartoagent roi detect -d <ds> -s all -m <model> -g <G1,G2> --target genes --shape window --size <W,H> -o ...
```
- Factors: the score is the window's mean summed posterior of the factors over its hexagons; `section_mean` is
  the Sample's mean, so a caption can say "window 0.42 vs section 0.05". Genes: the mean capped log ratio of each
  gene's molecules to its expectation (co-enrichment).
- `--within-factors` scores only hexagons whose top factor (the target factors excluded) is a host, e.g. a
  program inside one compartment; `--min-host` has no default (it is tuned per tissue): ask, or put it in the
  Runbook's Parameter file (`roi.window_min_host`). `kept_share` says how much of the window counted.
- `--size` has no default: take it from the figure's panel. Windows below `--min-tissue` (default 0.8 of the
  fullest window's tissue) are skipped, so a field does not sit off the section.
- `--sample all` picks windows on every Sample (`<out>.<sample>.*`, ids `<sample>_<name>_NN`).

**A window inside a region, chosen on molecules** (e.g. one zoom field per region for a figure):

```bash
cartoagent roi detect -d <ds> -s <sample> -m <model> -k <K> --shape window --size 200,200 \
    --roi <region>.geojson [--erode 25] [--min-inside 0.99] --score molecules [--grid 4 --step-um 8] \
    [--report-factors <K,K>] --top 5 --name <prefix> -o .../roi/<prefix>
```
- The window is chosen by a rule on the focus label only (`-k`), inside the region: score = the soft mass of
  the `-k` labels among the window's molecules / its molecules, counted on a `--grid` µm grid (default 4) and slid
  by `--step-um` (default two grid cells). Pass only the focus label to `-k`; a partner label goes in
  `--report-factors`, whose share is written but never used to choose, so the choice is not circular.
- `--roi` is the search area (every ROI of the file gets its own `--top` windows, ids `<roi>_<name>_NN`);
  `--erode UM` shrinks it first; a window counts only when `--min-inside` (default 0.99) of its grid cells lie
  inside. Without `--score molecules`, `--roi` keeps the hexagon score and only adds the region test.
- Every molecule of a window counts, also the few that lie outside the region when `--min-inside` is below 1
  (the molecules are read for the region's box, widened by what a window may reach). `--size` must be a whole
  number of `--grid` cells. The table gains `region`, `inside`, `molecules` and `share_<K>` per `-k` and
  `--report-factors` label; the Record holds the options and the rule.

## Make, import, copy

```bash
cartoagent roi make --rect X0 Y0 X1 Y1 --name <name> -o .../roi/<name>              # alias --box
cartoagent roi make --circle CX CY R [--circle ...] --name <name> -o .../roi/<name> # several -> <out>.<name>_<i>
cartoagent roi make --polygon 'x,y x,y x,y ...' --name <name> -o .../roi/<name>
cartoagent roi make --from <set>.rois.geojson --from-name <roi_id> --name <name> -o .../roi/<name>
cartoagent roi make --from <file>.geojson --buffer 20 --name <name>_pad20 -o .../roi/<name>_pad20   # < 0 shrinks
cartoagent roi make --from <download.geojson|playwright-result.json> --from-name <title> --name <name> -o .../roi/<name>
cartoagent roi make --from <hot>.geojson --ring 10,60 -d <ds> --within-layer <model> --within-factors <K,K> \
    --name <hot>_ring -o .../roi/<hot>_ring
```
- **Name a chosen ROI** with `--from ... --name` (tables and plots show the title inside the file; `cp` keeps
  the old one).
- `roi make` without `-d` writes an empty `catalogId`; CartoScope refuses an upload whose `catalogId` differs
  from the loaded Dataset, so add `-d <ds>` (or `--catalog-id <the Sample's Dataset id>`) for files the user will
  load in CartoScope. `roi detect` outputs carry the Catalog id already.

## Review with the user

```bash
cartoagent roi show -d <ds> -s <sample> -m <model> -r <a>.geojson [-r <b>.geojson] -k <K,K> \
    --colors "#ffd000,#00e5ff" [--zoom --pad 50] -o .../roi/review
```
Open the image and look at it. Show candidates (overview + `composition` across them) and let the user choose a
"representative" ROI: that is a biological judgement. Record the rule and its numbers in the note above the step. For "is
this the one / does it merge with that one" questions add `--highlight <name>[,<name>]` (red first, others pale).

## CartoScope round trip

- **In (reads, free).** ROIs the user drew: they download them, or the `cartoscope-browser` skill reads them out of
  the live session (`downloadRoisGeojson`); the download file, or a Playwright result spilled to a file, goes
  straight into `roi make --from <file> --from-name '<title>' --name <name> -o <prefix>` (titles kept, µm
  unchanged). A saved Bookmark: `roi from-bookmark` when it is configured, else open the Bookmark in the browser
  and download. Always `roi show -r <file>` and ask the user whether it landed where they meant.
- **Out (session changes, confirmed once per batch).** Stage the set first:
  `cartoagent cartoscope stage -d <ds> -s <sample> -r <rois>.geojson [--group <token>] [--playwright <name>]`
  writes `per_roi/NN_<title>.geojson` with the Sample's catalogId, refuses duplicate titles and flags files over
  400 KB (many ROIs: `roi pack` first; domain sets: `domains compose --max-kb 300`). Upload only through the
  `cartoscope-browser` skill, after the user confirms the batch (host, Dataset and Sample, count, titles).
  Otherwise hand the user the staged folder and say how to upload it (ROI drawer, Upload, pick the `per_roi/`
  files) in a session with no ROIs of the same titles.
- **Saving** the session as a Bookmark is a separate approval for that one Bookmark, always Unlisted; record its
  URL in the note above the step it belongs to. Uploaded ROIs live only in the tab until then.

## Review cells by eye, export to a collaborator

- A per-cell call that depends on what is inside or next to a few cells (spillover, merged cells): `roi review
  build` turns a short selection into CartoScope ROIs and a verification sheet; `roi review merge` joins the
  verdicts back by cell id. Loop, verdicts and design points: [reference/per-cell-review.md](reference/per-cell-review.md).
- ROIs for someone else to compute on: `roi export` writes the files, MANIFEST.json (frame, bboxes, derivation,
  limitations, ranked asks) and a README with an UNSENT message draft; the user sends it.
  [reference/collaborator-export.md](reference/collaborator-export.md).

## Pitfalls

- Holes are dropped (punkst fills them, pmpoint rejects them). `roi make --ring` is the exception: it opens the
  ring's hole with a 0.5 µm slit, so the ring keeps its hole.
- With `--bbox`, ROIs whose centre lies outside are dropped (logged): a large structure on the edge vanishes.
- Small ROIs (a few hundred molecules) give unstable compositions and `low_n` DE: say so, or pool ROIs.
- An ROI file carries over across models and Samples of the same section; factor ids do not.
- Multi-sample work: put the Sample in the ROI name (`<sample>_<name>`) and always pass `-s`.
- Detection is a convenience, not a claim: say how ROIs were chosen wherever they are shown.
- **An ROI file is the identity of a region.** Detection ids (`<name>_01`) change with `--pad`, thresholds and
  scores: copy the chosen one under a stable name and refer to that file path in tables, captions and notes.
- **Tune to find the structures, not a count.** When the detections contradict what the user expects, report the
  numbers and the overview and ask; never tune thresholds just to make the count agree.
- **Cost and cache.** The first detection or command on a whole Sample streams its molecules once; every later
  command on the same ROI geometry (any model, Layer or name) reuses the cached Extract. A renamed copy keeps the
  cache; `--buffer`, a re-detection or an edited vertex makes a new Extract.
