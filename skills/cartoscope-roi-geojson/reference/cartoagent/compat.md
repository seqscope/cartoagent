# Compatibility: CartoScope builds, live checks, headless parity

The browser modules (`cartoagent/js/cartoscope/*.js`) and the Playwright scripts (`cartoagent/js/playwright/*.js`)
depend on CartoScope's page internals, which are not an API. Their selectors and traversal limits were measured on
one CartoScope build. This page records that build, which functions have been checked in a live session, and which
browser numbers cartoagent computes without a browser. Every module error points here.

## How to use and update this page

- Before calling a function, look up its row. "pending" means not yet tried live, not known to be broken.
- A check is per function and per host. After the first live use, change the row: the host, the date, what was
  measured (counts, the build if the page shows one). A failure goes in too, with the error.
- All checks so far were made on `test.cartoscope.app`, in sessions of the earlier code, before it was ported. cartoagent
  defaults to `main.cartoscope.app`, where nothing has been checked yet: every row says `main: pending` until a
  session there uses it.
- The modules' headers make no blanket claim; this table is the record.

## Build facts

Measured on `test.cartoscope.app` from 2026-08-10 to 2026-09-14 (sessions of the earlier code).

| Fact | Detail | Breaks if |
|---|---|---|
| React 18 | the fiber walk enters through `__reactContainer$*` on the root and `__reactFiber$*` on elements | a React major upgrade or a production build that renames internals |
| MUI DataGrid | grids are `.MuiDataGrid-root`, reached through the fiber to `apiRef.current`; a grid is found by the columns of its first row (`roiCount`, `roi1Count`, `alias` + `topN`, `gene` + `gn`), never by its position | an MUI major upgrade, renamed columns |
| MapLibre GL, not Mapbox GL | the map object is MapLibre; neither map nor draw control is a global (`findMapDraw` finds them) | a renderer change |
| Mapbox Draw plugin | freehand polygons; `draw.selectionchange` fires with empty `features` on deselect; Draw returns longitude and latitude, CartoScope stores µm | the draw plugin is replaced |
| 1 µm = 1 m of EPSG:3857 | framing an ROI with `map.jumpTo` uses the exact Web-Mercator inverse; burst.js uses the forward transform | a change of map frame |
| ROI toolbar | Create, Upload, Manage, ROI Stats, Comparison; `Create`, `Upload` and `Manage` have no aria-label (found by exact text), `ROI Stats` and `Comparison` have one | a toolbar rework |
| ROI upload input | mounted by the toolbar's Upload click: `input[type=file][accept=".json,.geojson"][multiple]`; each file becomes its own ROI layer; no groups | an upload rework |
| client-side state | ROIs, uploads, renames and aliases are page state; only a Bookmark save or read reaches CartoScope's servers | a server-side ROI API |
| closed drawers stay mounted | a closed drawer slides off-screen but its buttons still report visible; reachability is decided by a centre-point hit test (`_cartoUi.isInteractable`), and drawers animate, so poll | a layout change |
| Bookmark restore keys ROIs by title | `roi-bookmark-<title>`: duplicate titles share a React key and their layer rows multiply | a fix in CartoScope |
| launch URL | `/dataset?uri=<Catalog folder>` opens a dialog confirmed with **Load**; the session has no ROIs | |
| layer stack = add order | latest on top; the Load dialog's "Add to top / Add to bottom" did not change it | |
| Load dialogs | factor-set and background lists toggle on their circle-plus icon, not on the label; the Gene dialog is a virtualized DataGrid (filter with `setFilterModel`); Group mode needs the panel's **Add** before **Done** | |
| Edit Layer popover | opacity (0 to 1) and radius (0 to 6, default 2.2) as `input[type=range]`, set with the native setter and an `input` event; the colour swatch opens a HEX field that takes `fill()` | |
| bulk ROI appearance | the layer list's header checkbox reads `Select all` until every listed row is selected, then `Deselect all`; the bulk buttons' disabled state is not a selection signal; React ignores a set to the value it already shows | |
| factor modes | a cell-model factor row offers CELLS, BOUNDARIES, RAW_PIXEL, RASTER, CELL&BOUND (2026-09-05); BOUNDARIES and CELL&BOUND fill cells opaquely | |
| Factor drawer | binds to a layer through the row's own "display this factor asset" button, which does nothing while the row is hidden on a restored session; after an alias upload it is docked (Escape does nothing; the toolbar toggle closes it); while open it hides the layer list from role queries | |
| solo set | a one-factor solo is painted as a `case`/`in` expression, two or more as a `match` of (label, opacity) pairs; a Bookmark stores the set but does not apply it on restore | |
| Alias menu | `Reset to Curated Alias` (disabled until an upload), `Upload Alias`, `Export Alias`, `Clear Alias` (the last two disabled on a layer without an alias file); Upload Alias opens a file chooser (`.tsv`, one file) | |
| Bookmark dialog | title and description are both required and ignore values set from JavaScript (type them); the Unlisted radio's tooltip covers Create; the URL goes to the clipboard; Save is greyed out in a guest session | |
| Comparison panel (2026-09-05) | the button is `Comparison` (aria "Compare two ROIs."), with Table/Plot and Gene/Factor toggles; the old Compare flows were not updated | |
| console noise | one `POST /log-error/` 404 per tile of each ROI | |
| Bookmarks per host | a Bookmark of one host does not open on another | |

## Live checks per function

| Module | Function | What it does | Live check |
|---|---|---|---|
| fiber.js | `findShapeArray` | the live ROI array (geometry and title) | validated on test.cartoscope.app 2026-08-10 (582 of 582 ROIs of a Bookmark); main: pending |
| fiber.js | `gridApi` | a DataGrid's `apiRef` by column shape; a typed empty result | validated on test.cartoscope.app 2026-08-10 (gene overview 5,010 rows; ROI enrichment 303 rows); main: pending |
| fiber.js | `findMapDraw` | the MapLibre map and the Draw control | validated on test.cartoscope.app 2026-08-10; main: pending |
| roi_io.js | `uploadRois` | upload by file-input injection, checked against the live ROI array | validated on test.cartoscope.app 2026-08-10 for a single-ROI call; several ROIs per call: pending; `fetchFrom` (loopback manifest): pending; main: pending |
| roi_io.js | `duplicateTitles` | titles held more than once | validated on test.cartoscope.app 2026-09-04; main: pending |
| roi_io.js | `downloadRoisGeojson` | the session's ROIs as a FeatureCollection; `saveAs` as a download | test: pending; main: pending |
| roi_io.js | `deleteRois` | delete by exact title in the Manage panel, checked in the panel | validated on test.cartoscope.app 2026-08-11 (582 -> 584 -> 582; unknown title refused; duplicates refused); main: pending |
| roi_io.js | `renameRois` | rename in the Manage panel, checked in the panel | validated on test.cartoscope.app 2026-08-11; main: pending |
| ui.js | `findTab` / `clickTab` | tab selection by content | validated on test.cartoscope.app 2026-08-10 / 2026-08-11 ('Gene' and 'Factor' are ambiguous there: pass `opts.root`); main: pending |
| ui.js | `isInteractable` | centre-point hit test | validated on test.cartoscope.app 2026-08-11; main: pending |
| ui.js | `findComboboxes` | comboboxes by content | validated on test.cartoscope.app 2026-08-10; main: pending |
| ui.js | `listComboboxOptions` / `selectComboboxOption` | open a combobox, list or pick by text (`opts.exact` for numbers) | test: pending; main: pending |
| ui.js | `findButtonByLabel` | button by accessible name | validated on test.cartoscope.app 2026-08-10; main: pending |
| ui.js | `selectLayer` / `findLayerRow` / `toggleLayerEye` / `dismissBackdrop` / `waitFullyLoaded` / `setReactInput` | layer rows, popover backdrops, load polling, React inputs | test: pending; main: pending |
| flows.js | `ensureRoiPanel` | open the ROI drawer (hit test, then poll the animation), optionally a tab | validated on test.cartoscope.app 2026-08-11; main: pending |
| flows.js | `listRoiTitles` | ROI titles, fiber then combobox | validated on test.cartoscope.app 2026-08-10 (582 titles); main: pending |
| flows.js | `selectRoi` / `createRoiFromPolygon` / `extractRoiViews` / `roiCentroid` / `batchFactorViews` / `prepareSession` | single-ROI selection and views, create from a drawn polygon, session checklist | test: pending; main: pending |
| flows.js | `preloadRoiSge` / `enterConditional` / `extractConditionalByFactor` | Compare > Conditional | stale on the 2026-09-05 build (see Build facts); use the headless commands |
| burst.js | `install` / `uninstall` / `status` | the burst-draw listener | test: pending; main: pending (node unit tests only) |
| burst.js | `makeLnglatToSpatial` / `transformDrawGeom` | the exact Web-Mercator transform | test: pending; main: pending (node unit tests only; check with 3 reference ROIs, [burst draw](../../../cartoscope-burst-draw/reference/cartoagent.md)) |
| burst.js | `measureReferenceDrift` / `fitDriftAffine` | reference drift and its affine fit | test: pending; main: pending |
| Playwright | `setInputFiles` on the Upload input | many ROI files in one call | validated on test.cartoscope.app 2026-09-04 (37 files, 37 ROIs, 20.2 s); main: pending |
| playwright/review_session.js | the review session script | launch, layers, upload, opacity, gene groups, solo set, framing | the earlier script it was split from validated on test.cartoscope.app 2026-09-04 and 2026-09-05 (it also saved); this split version: test: pending; main: pending |
| playwright/save_bookmark.js | save one Unlisted Bookmark, restore check | the save part of the same earlier script, validated on test.cartoscope.app 2026-09-05; this version: test: pending; main: pending |
| playwright/alias_upload.js | alias upload into a restored Bookmark, one leg per call | the earlier script validated on test.cartoscope.app 2026-09-14 (two layers, every name matched, restore checked); this version (no save; check mode; Export Alias skipped when disabled): test: pending; main: pending |

## Headless parity

Which browser numbers cartoagent computes from the Catalog, and how close they are.

| Browser number | cartoagent | Evidence | Status |
|---|---|---|---|
| Comparison > Conditional `roi1Count` (molecules of a gene in ROI 1 whose top factor is F) | `pseudobulk --hard --long` | 2086 of 2090 browser rows equal (99.8%) over 24 ROIs and 151 (ROI, factor) groups of one Dataset; the 4 others are single molecules within 0.0063 µm of an ROI edge; the posterior-weighted rule was refuted (21.1%) | validated (earlier code, 2026-08-10); `skills/compare-conditions/reference/cartoagent/cartoscope-conditional.md` |
| Conditional `roi2Count` | the same rule on ROI 2 | no browser values were captured | untested |
| Conditional fold enrichment and p-value | `de region`, `markers --compare` | other tests (punkst): same direction expected, not the same numbers | browser only for the exact values |
| ROI Stats Gene and Factor fold change and p-value | `genes enrich`, `markers --rest`, `composition` | other tests and quantities | browser only for the exact values |
| ROI Stats Factor composition | `composition -r` | the earlier campaign compared factor composition per ROI with pmpoint exports; not re-measured with cartoagent | inherited |
| ROIs of a saved Bookmark | `roi from-bookmark` (opt-in) | the earlier code read 582 of 582 ROIs identical, coordinate for coordinate, to what the page sent when saving | validated (earlier code, 2026-08-11); this implementation: pending its first live read |
| ROIs of the live session (not saved) | none: the browser download | an unsaved ROI exists only in the page | browser only |

Edge convention: CartoScope's point-in-polygon test and cartoagent's disagree only for molecules within about 0.006
µm of an ROI edge (about 0.04% of a single-cell ROI's size): at most one molecule, in either direction.
