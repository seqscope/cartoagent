---
name: review-in-cartoscope
description: >
  Have the user check a few cells or regions by eye in CartoScope and bring the verdicts back: the review set and
  its verification sheet, a checked Bookmark file, the verdicts merged. Use for "check these cells
  in CartoScope", "is this spillover", "merged cells?", "review bookmark", "verification sheet", "verdicts".
---

# Review in CartoScope

**Scope in full.** Have the user check a short list of cells or regions by eye in CartoScope and bring the verdicts
back into the analysis: choose and record the selection rule, build the review set and its verification sheet (`roi
review build`), stage it (`cartoscope stage`), prepare the session with one Playwright script (`cartoscope script
review-session`), write and check the Bookmark file (`bookmark write`, `bookmark check`; skill
`cartoscope-bookmark`), hand the file and the sheet to the reviewer, read the file the reviewer sends back
(`bookmark read`), and merge the verdicts by cell id (`roi review merge`). An Unlisted Bookmark (`cartoscope script
save-bookmark`) only when the user asks for a link, after approving that Bookmark. Also: cells as ROIs (`roi from-cells`, burst draw where segmentation fails), regions sent from a local
annotation page, and approved factor names in the review Bookmark (`cartoscope script alias-upload`). Use for
"check these cells in CartoScope", "is this spillover", "merged cells?", "make a review bookmark", "verification
sheet", "verdicts", "send to CartoScope", "upload the factor names to the bookmark".

Some readings hinge on what is physically inside or next to a few cells or regions: a spillover claim, a suspected
merged cell, an unexpected co-expression, a region boundary. CartoScope shows the outline, the neighbours and the
molecules together. This skill turns a short list into ROIs a reviewer can walk through in one Bookmark, and brings
the verdicts back onto the analysis table.

Browser rules (driver, setup, permission gates) are in `skills/cartoscope-browser/SKILL.md`; read it first. In
short: reads are free, and so are writing a Bookmark file and opening it in a page that is not signed in; the ROI
upload and an alias upload are each confirmed once per batch; an online Bookmark is approved on its own and is
always Unlisted; never sign in for the user. Check its step 0 first
(`capabilities.browser` of `cartoagent --json info`): local data opens only through its verified public copy, which
shows the public copy and refuses Layers only the local run holds; with no public copy there is no browser review: offer
maps of each ROI instead (`roi show`, `draw factors`, `draw cells`; skill `spatial-maps`) for the user to judge.

## 1. Choose and record the rule

- **A dozen ROIs, not the cohort.** The reviewer's attention is the limit. Pick the cases that decide the question
  (the strongest cases of the effect under suspicion) plus two or three clean references per class.
- **Write the rule down before selecting**, in the note above the step that selects, e.g. "the three
  cells with the highest foreign share per class, plus two clean cells per class". Each selected row gets a
  `reason`.
- **Titles encode the call**, so the reviewer sees the claim before the cell: `<CLASS>_<why>_<nn>`. The part
  before the first `_` is the class; it picks the colour.
- Ask the user to confirm the rule and the list when the choice is scientific (it usually is).

Write `selection.tsv`: `cell`, `title`, `reason`, optional `color`.

## 2. Build the review set

```bash
cartoagent roi review build -d <ds> -s <sample> --geojson cells.geojson --select selection.tsv \
    --sheet-cols <metric,metric> --colors <CLASS>=#RRGGBB,<CLASS>=#RRGGBB --group <token> \
    -o <runbook>/common/<NN>-<what>/results/review/<set>
```

The set goes to the `results/` of a common group, not its `cache/`: the sheet the reviewer fills is a Judgement
and must not be emptied with the cache; list it under `judgements:` in `runbook.yaml` (skill `cartoagent`,
*Where outputs go*). In a Runbook of the earlier layout (one with `run.sh`) write to
`<runbook>/results/review/<set>`.

Cell polygons come from `cartoagent extract --cells` (`--boundaries <out>.boundaries.tsv`) or a GeoJSON with one
feature per cell; for regions instead of cells, or cells the segmentation missed, see
[reference/cells-as-rois.md](reference/cells-as-rois.md). Outputs: `per_roi/NN_<title>.geojson` (the upload, in
review order), `rois_native.json`, `verification_sheet.tsv` (empty `verdict` and `note`). `--group` makes every
title `<token>/<title>`: keep the token short.

## 3. Stage it for the browser

```bash
cartoagent cartoscope stage -d <ds> -s <sample> -r <runbook>/common/<NN>-<what>/results/review/<set>/rois_native.json \
    --playwright <set>
```

Do not pass `--group` again: the titles already carry it. `stage` checks titles are unique, writes the
per-ROI files with the Dataset's catalogId, flags files over 400 KB, and copies the browser modules into
`.playwright-mcp/<set>/`.

## 4. Prepare the review session

```bash
cartoagent cartoscope script review-session -d <ds> -s <sample> --rois .playwright-mcp/<set> \
    --layers-under bg:<background> --layers-under 'factor:<cell model>,mode=CELLS,radius=0.6' \
    --layers-under 'factor:<model>,mode=RAW_PIXEL,subset=<K>+<K>,hide' \
    --genes-over '<Group>=<GENE>+<GENE>:#RRGGBB' --first-roi <title> -o .playwright-mcp/<set>/session.js
```

- Layers go in bottom-up (the map draws them in the order they were added): backgrounds, factor layers, then the
  ROIs, then gene groups over them, each group with a pinned colour (otherwise adding a group recolours the
  others). Over a background, a cell model in CELLS mode with radius 0.6 keeps the nuclei visible; BOUNDARIES and
  CELL&BOUND fill cells opaquely.
- Confirm the upload batch with the user (host, Dataset, count, titles), then run
  `browser_run_code_unsafe({ filename: '.playwright-mcp/<set>/session.js' })`. It opens the launch URL, adds the
  layers, uploads the ROIs, checks their count and titles, sets their fill to 0.3, adds the gene groups, frames
  the first ROI and returns `{ready: true, ...}`. It saves nothing.
- If it throws, the message names the step. Fix the options or the page and run it again: it always starts from
  the launch URL, so a rerun is a new session.
- Look at the session (one screenshot) before asking for the save.

## 5. Write and check the Bookmark file

The review Bookmark is a file (skill `cartoscope-bookmark`): no account, no approval. Write a settings file in the
review set's folder (`<set>/review.bookmark.yaml`): the Dataset, the layers of step 4 bottom first (backgrounds,
factor layers with their mode, each gene as its own layer with its colour), the review ROIs (`rois:` naming
`rois_native.json`) and the view (`fit: rois`, or a `box:` around the first ROI). Then:

```bash
cartoagent bookmark write <set>/review.bookmark.yaml
cartoagent bookmark check <set>/review.bookmark.json --settings <set>/review.bookmark.yaml
```

`check` must end with "The Bookmark matches the analysis." Factor names come from the Runbook's Names table
(approved rows; draft rows only with `--draft-names`, and then the description says "draft names"). A gene group, a
hidden factor or a solo set is not written to a file yet: list genes one per layer, or use the session of step 4
and the online route below. Write the settings, `write` and `check` as steps of the notebook that made the set.

## 6. Hand over

Give the reviewer the Bookmark file and the sheet (`verification_sheet.tsv`), and the steps (no account needed):

- open `<site>/datasets` (the test site for now), click **Bookmark** (top right), choose the file, click
  **Preview**, then **Open bookmark**; the Dataset opens with the layers, the ROIs and the view of the file;
- the session loads lazily: ROIs after a few seconds, gene layers after up to a minute;
- walk the ROIs in the sheet's `list_order` with the ROI drawer's list or a layer row's "Align Center"; the layer
  search box with the group token narrows the list;
- fill `verdict` (vocabulary: [reference/verdicts.md](reference/verdicts.md)) and `note`, one row per ROI;
- when ROIs were added or redrawn, save the session as a file: **Save and share current work**, a title and a description (both are needed), Offline,
  **Download**; send the file back.

A returned file: `cartoagent bookmark check <file> --settings <set>/review.bookmark.yaml` says what changed, and
`cartoagent bookmark read <file> -o <set>/returned` turns it into ROI files and settings.

To open the file in a browser yourself, `cartoagent bookmark script upload <file>` writes the Playwright steps
(no sign-in). **Online:** only when the user asks for a link, show the title, the description (layers, the group
token, the first ROI) and "Unlisted", and after the user approves this Bookmark run `cartoagent cartoscope script
save-bookmark --title '<title>' --description '<what it shows>' --rois .playwright-mcp/<set> -o
.playwright-mcp/<set>/save.js` once in the tab of step 4. Record the URL in the note above the step that made the
review set; a later Bookmark of the same set supersedes it (mark the old one, keep it). A factor layer saved
online with a solo set comes back hidden and without the solo applied: show the row, open the Factor drawer from
the row, double-click any tile twice.

Optional: approved factor names in the review Bookmark, [reference/aliases.md](reference/aliases.md).

## 7. Merge the verdicts

```bash
cartoagent roi review merge --sheet <set>/verification_sheet.tsv --cells cells.tsv [--id-col cell_id] \
    -o <set>/cells_verified.tsv
```

The verdict outranks the automated call for those cells. Re-read the result with the verdicts, cite the
Bookmark file (or link) next to it, and report the counts per verdict and class. An empty verdict means "not reviewed"; report
those cells as such, not as clean.

## References

- [reference/verdicts.md](reference/verdicts.md): the verdict vocabulary and how to read it
- [reference/cells-as-rois.md](reference/cells-as-rois.md): cells and regions as ROIs, dense tissue, burst draw
- [reference/annotview-handoff.md](reference/annotview-handoff.md): regions sent from a localhost annotation page
- [reference/aliases.md](reference/aliases.md): uploading approved factor names into the review Bookmark
