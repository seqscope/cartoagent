# CartoScope equivalents

CartoScope computes its ROI statistics in the browser, from the same PMTiles and tables a Catalog publishes, and has
no API for them. cartoagent recomputes what it can from the Catalog, without a browser, and writes tables you can
cite. This page lists each CartoScope view or operation, the cartoagent command that replaces it, and how close the
two are: measured parity, a different test, or **browser-only** when there is no headless copy.

How to drive the browser for the browser-only rows: `skills/cartoscope-roi-geojson/SKILL.md` and
[Driving CartoScope in the browser](../guides/cartoscope-browser.md).

## The table

| CartoScope view or operation | cartoagent | Parity |
|---|---|---|
| ROI Stats > Factor (Factor View): the factor composition of an ROI | `composition -r <roi>.geojson -l <model>` (mass, fraction, coverage per factor) | The headless equivalent of the Factor View: both read the factor assignments in the Catalog's PMTiles. Concordance was measured in the source project's campaign and has not been measured again with cartoagent (inherited). The Factor View needs the factor layer in HEX or RAW_PIXEL mode, not RASTER, and drops factors with zero counts. |
| Comparison > Conditional, counts: the molecules of each gene in ROI 1 whose top factor is F (`roi1Count`) | `pseudobulk --hard --long -r <a> -r <b> [--factors F]` | **Measured**: 2086 of 2090 browser rows equal (99.8%) over 24 ROIs and 151 (ROI, factor) groups of one Dataset. The 4 others are single molecules within 0.0063 µm of an ROI edge. The posterior-weighted rule (without `--hard`) matched 21.1% and does not reproduce `roi1Count`. Details: `skills/compare-conditions/reference/cartoagent/cartoscope-conditional.md`. |
| Comparison > Conditional, `roi2Count` | the same command, rows of ROI 2 | Untested: no browser values were captured. |
| Comparison and Conditional fold change and p-value | `de region -r <a> -r <b>` (punkst conditional DE, `beta > 0` = higher in B); `markers --compare -r <a> -r <b>` (punkst chi-square within each factor, `fold_change > 1` = higher in A) | Different tests: the same direction is expected, not the same numbers. The browser's own columns are **browser-only**. |
| ROI Stats > Gene and ROI enrichment grid: fold change and p-value | `genes enrich -r <roi>` (density in the ROI against a background; default the ROI's bounding box); `markers -r <roi> --rest` within each factor | **Browser-only** for the exact values; the commands use other tests and other backgrounds. |
| Factor drawer > Overview: alias, weight, top genes per factor | `info --factors <model>`; `markers -m <model>` (the Catalog's published DE table) | The same published tables. |
| ROIs of a saved Bookmark | `roi from-bookmark <id or link> -o <prefix>` (opt-in: inert until `CARTOAGENT_APPSYNC_ENDPOINT` and `CARTOAGENT_COGNITO_IDENTITY_POOL` are set; exit 4 otherwise), or download them in the browser | the earlier code read 582 of 582 ROIs of one Bookmark identical, coordinate for coordinate, to what the page sent when saving. cartoagent's implementation is pending its first live read. |
| ROIs of the live session, drawn and not saved | none: download them in the browser | **Browser-only**: an unsaved ROI exists only in the page. |
| Xenium Ranger (or any cell model's) boundaries as ROIs: one ROI per segmented cell | `roi from-cells -r <parent>.geojson [--exclude <rois>.geojson] -o <prefix>`; from the platform's own outline tables: `roi from-cells --boundaries <cell_or_nucleus_boundaries>.parquet --cell-model <model> -r <parent>.geojson [--margin UM] [--one-file] -o <prefix>` | The polygons come from the Catalog's boundaries PMTiles (pmpoint `export-polygon`), the same file CartoScope draws; not compared vertex by vertex with the browser. `--boundaries` reads Xenium `nucleus_boundaries` or `cell_boundaries` (`.parquet` or `.csv.gz`) instead, with the clusters of `--cell-model`; `--one-file` writes all outlines into one file (`<prefix>.rois.geojson`), and `--margin` keeps every outline that touches the region grown by that many µm, since the nearest outline to measure a distance to may lie just outside (`profile edge`). |
| The launch link of a Dataset, or a Bookmark link | `cartoscope url -d <ds> [--host test.cartoscope.app] [--bookmark ID]` | The same URL CartoScope's "Copy link to launch dataset" gives. A local Dataset gets its verified public copy's link, or exit 4 with the commands that need no browser. |

Edge convention: CartoScope's point-in-polygon test and cartoagent's disagree only for molecules within about 0.006
µm of an ROI edge (about 0.04% of a single-cell ROI's bounding-box diagonal, under 0.07% of its width): at most one molecule, in either direction.

What stays in the browser: looking at the tissue with the user, ROIs that exist only in the live session, freehand
drawing (burst draw), putting ROIs or factor names into a session, saving a Bookmark, and the browser's own
fold-change and p-value columns.

## Local data and the browser

The table holds for every input. On a local Run directory the commands may read its FICTURE2 output instead of
the PMTiles (`--source auto`); pass `--source pmtiles` when a number must match what CartoScope computes from the
public copy. A local Dataset opens in CartoScope only through its verified public copy, and the page then shows the
public copy: Layers only the local run holds cannot be added there
([Which input allows what](../concepts/datasets.md#which-input-allows-what)).

## Options the earlier toolkit had that cartoagent does not

The earlier analysis toolkit (not distributed) chose a molecule source with several option values. cartoagent keeps one option, `--source
auto|pmtiles|fic`, on every command that reads molecules, decodes, hexagons or cells (except `align search` and
`sections detect`, whose `--source` names the input kind; they read on the `auto` route); the input decides what is
possible, and provenance records the route taken:

| Earlier toolkit | cartoagent |
|---|---|
| `--source auto\|fic\|pmtiles` (`extract`, `draw`, the summaries) | the same values |
| `--source bin` (`markers`, `annotate evidence`), `draw factors --source bin`, `draw genes --source tiled` | `--source fic`; `draw factors` keeps `table` |
| `draw factors --source tsv` (a tiled TSV of an extra Layer) | not ported, with `extra_layers` (below) |
| `--remote` | none: an `s3://` or `https://` input is remote, a local path is local |
| `de pois --hex` (local hexagon files) | `de samples --method pois --source fic`, reused when `--hex-size` equals the run's width |
| the fic route's pixel-resolution override for joining a pixel decode to single molecules | applied by the fic route itself when a single-molecule base meets a pixel-mode decode |

Still not ported: the global `--datasets FILE` spec files and their `extra_decodes` and `extra_layers` (another
run's decode of the same molecules, or a TSV labelling), which Runbook Aliases, local Catalog directories and the
decodes of a Run directory replace for now; `raster show --header-json` / `--json` (`raster show` was rebuilt, and
`raster crop` added); and `report init --use-case` (Runbooks replace use cases). `composition --from-molecules` is
back: when composition reads a Run directory's FICTURE2 output it otherwise uses the per-factor totals punkst
`tile-op --prob-dot` computes from the decode itself; the flag adds up the molecule table instead.
