# ROI Stats and Comparison: browser and headless

CartoScope's ROI drawer computes statistics of an ROI in the page, from the same PMTiles a Catalog publishes. It
has no API, so cartoagent recomputes them from the Catalog. Use the headless commands for anything you report;
read the browser grids only when the user asks for CartoScope's own numbers, or for ROIs that exist only in the
live session (download them first and the headless route works too).

## What each view is, and the command that does the same without the browser

| Browser view | What it shows | Headless | Same numbers? |
|---|---|---|---|
| ROI Stats > Gene | every gene's count in the ROI, fold change against the rest of the section, -log10 p | `genes enrich -r <roi> [--background <bg>]` (density in the ROI against a background; the default background is the ROI's bounding box); `markers -r <roi> --rest` within each factor | no: other tests, same direction expected |
| ROI Stats > Factor | per factor of a chosen factor layer: hexagon count, fold change, -log10 p | `composition -r <roi> -l <model>` (mass, fraction, coverage) | equivalent (both read the factor assignments in the Catalog's PMTiles); concordance was measured in the source project and not again with cartoagent; the Factor View needs the factor layer in HEX or RAW_PIXEL mode and drops factors with zero counts |
| Comparison (two ROIs) | per gene or factor: counts in each, fold change between them, -log10 p | `markers --compare -r <a> -r <b>` (chi-square, `fold_change > 1` = higher in A); `de region -r <a> -r <b>` (punkst conditional DE, `beta > 0` = higher in B) | no: punkst tests |
| Comparison > Conditional | inside one factor: each gene's molecules in ROI 1 and ROI 2 | `pseudobulk --hard --long -r <a> -r <b> --factors <F>` | `roi1Count` matched 2086 of 2090 browser rows (99.8%); see `skills/compare-conditions/reference/cartoscope-conditional.md` |
| Factor drawer > Overview | per factor: alias, weight, top genes | `info --factors <model>`, `markers -m <model>` (the Catalog's published DE) | the same published tables |

The browser's fold change and p-value columns have no headless copy. When the user wants those exact values, read
the grid (below) and say where the numbers came from.

## Reading a browser grid

Load the modules and set `window._cartoCatalog` first (SKILL.md, Session setup).

- One ROI, both views and its centre, in one call:
  ```javascript
  () => window._cartoFlows.extractRoiViews({ layerName: '<factor layer>', roiTitle: '<ROI>' })
    .then(r => JSON.stringify(r))
  ```
  Select the ROI first (`_cartoFlows.selectRoi('<ROI>', {})`): the view buttons change the view without changing
  the selected ROI, so skipping it reads another ROI's numbers. Use the full exact title (`ROI7` must not select
  `ROI70`).
- Many ROIs: `_cartoFlows.batchFactorViews([<titles>], { layerName })`, 30 to 50 per call, and save each batch to
  a file at once.
- Any grid: `_cartoFiber.gridApi('roiEnrichment')` (or `factorOverview`, `geneOverview`, `conditional`) returns
  every row with numbers as numbers. Never read a table from a screenshot.

Facts that bite:

- The Factor view needs the factor layer in a mode other than RASTER (HEX or RAW_PIXEL); in RASTER the drawer
  says it is unavailable.
- The ROI drawer has its own factor layer picker, empty at the start of every session; the flows set it from
  `layerName` on every call.
- The Gene table opens sorted by fold change, which puts genes with one or two molecules first. Sort by -log10 p or
  count before reading it; the extraction functions return every row.
- Zero-count factors in the Factor view are dropped (a high fold change on 0 molecules means nothing); keep the
  small non-zero ones, which often carry the contrast.
- The browser's point-in-polygon test and cartoagent's differ only for molecules within about 0.006 µm of the
  ROI edge: at most one molecule per gene.

## Comparison and Conditional in the browser

Avoid them: the headless commands give the same counts without session state. The Comparison panel changed on the
2026-09-05 build (the button is now "Comparison", with Table/Plot and Gene/Factor toggles), and
`_cartoFlows.preloadRoiSge`, `enterConditional` and `extractConditionalByFactor` have not been updated to it
([compat.md](compat.md)). If the user still wants the browser's numbers, the old rules were:

- CartoScope computes an ROI's data only when that ROI is viewed in the single-ROI tab; entering a comparison
  without that left the Conditional grid empty for the rest of the session (only a reload recovered).
- The factor layer of the comparison defaulted to the wrong factor set; check it every time.
- ROI 1 and ROI 2 must differ: the same ROI in both slots collapsed the panel.
