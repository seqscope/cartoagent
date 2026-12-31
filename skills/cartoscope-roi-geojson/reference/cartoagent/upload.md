# ROI upload: format and measured behaviour

Current facts only, measured on `test.cartoscope.app` from 2026-08-10 to 2026-09-05 (sessions of the earlier code). Nothing
here has been checked on `main.cartoscope.app`, cartoagent's default host, yet: see [compat.md](compat.md), and record
the first check there. The ROI drawer's toolbar reads
`Create | Upload | Manage | ROI Stats | Comparison`.

## What one file holds

One CartoScope ROI object per file, never an array (an array has no `catalogId`, and CartoScope then refuses it
with "Mismatch dataset id"). `cartoagent cartoscope stage` and `cartoagent roi review build` write exactly this:

```json
{
  "catalogId": "<the Sample's Catalog id>",
  "expectedLoadingOption": "all",
  "zoomLevel": 18,
  "title": "<ROI title>",
  "color": "#RRGGBB",
  "geometry": {"type": "Feature", "properties": {},
               "geometry": {"type": "MultiPolygon", "coordinates": [[[[x, y], ...]]]}}
}
```

- `catalogId` must equal the loaded Dataset's id, or CartoScope refuses the file. Take it from the Catalog
  (`stage` does), never type it.
- `zoomLevel` comes from the Catalog, else 18.
- Coordinates are the Catalog's µm, the frame every cartoagent ROI uses. Only exterior rings are written (holes
  are dropped with a warning). Rings are closed (CartoScope logs "First
  and last Position of a LinearRing must be the same" for open rings).
- Titles must be unique. A restored Bookmark gives every ROI the id `roi-bookmark-<title>`, so two ROIs with one
  title share one key and the layer list repeats their rows on every redraw (the saved data is not damaged, but
  the session becomes unreadable). `cartoscope stage` and `roi review build` refuse duplicate titles, and
  `uploadRois` refuses a session where `_cartoRoiIo.duplicateTitles()` is not `{}`.

## The Upload control

- The `.geojson` file input exists only after the toolbar's **Upload** was clicked (and only while the ROI drawer
  is open): `input[type=file][accept=".json,.geojson"][multiple]`. Select it by that `accept`: a generic file
  input selector can hit the alias TSV input and silently do nothing.
- It takes many files at once with no dialog, and adds each file as its own ROI layer. There are no ROI groups;
  a group is a title prefix (`--group <token>`: `<token>/<title>`), which the layer list's search box filters on.
  Keep the token short: the layer rows are narrow.
- Uploaded ROIs get new internal ids (`roi-<uuid>`): identify them by title.
- An upload is page state only; nothing reaches CartoScope's servers until a Bookmark save.
- The ROI fill comes in at opacity 0.8, which hides the nuclei and molecules inside the outline; `review-session`
  sets 0.3 in bulk.
- An upload keeps the map's bearing and pitch; frame with `bearing: 0, pitch: 0`.

## Paths and timings

| Path | Measured |
|---|---|
| Playwright `setInputFiles([...all files])` on the Upload input (primary) | 37 files -> 37 ROIs in 20.2 s (0.55 s per ROI, first ROI after 0.12 s), titles and colours kept; 27 to 48 s inside the full review-session script |
| `_cartoRoiIo.uploadRois([one], { catalogId })`, one ROI per call (fallback) | about 5 s per ROI (50 ROIs about 4 min); checked live for a single-ROI call only |
| `uploadRois` with several ROIs in one call | not checked live: a 20-file call once landed 1 ROI while reporting 20. It now re-queries the input and counts ROIs that really appear (`uploaded`, `missing`), but loop one ROI per call until a batch call is checked |

Tell the user the estimate before a long upload. Check the count at the end
(`_cartoFiber.findShapeArray().length`) and that `_cartoRoiIo.duplicateTitles()` is `{}`.

## Before an upload

- A clean session: the launch URL (`cartoagent cartoscope url`), confirmed with **Load**. It opens with no ROIs;
  `findShapeArray` throws "no shape array" there until the first ROI exists, which means 0.
- Wait until the Dataset id and the zoom show: an upload into a half-loaded page fails with "Invalid dataset".
- Layers are drawn in the order they were added (the latest on top; the "Add to top / Add to bottom" choice did
  not change it). Add backgrounds and factor layers before the ROIs and gene layers after them, as
  `review-session` does.

## Errors

| Message | Cause | Fix |
|---|---|---|
| "Mismatch dataset id" | the file's `catalogId` is another Dataset's, or the file holds an array | stage again for this Dataset; one object per file |
| catalogId mismatch from `uploadRois` | `window._cartoCatalog` names another Dataset than the call | you are in another session than you think: check the page, set `_cartoCatalog` from the manifest |
| "Invalid dataset" | the Dataset was not fully loaded | wait, then retry |
| no `input[type=file]` | the ROI drawer is closed or Upload was not clicked | open the ROI drawer, click Upload, retry |
| duplicate ROI titles | the session restored two ROIs with one title | start from the launch URL, or rename and save a new Bookmark |
| hundreds of `POST /log-error/` 404 in the console | CartoScope's own logging, one per tile of each ROI | not an ROI failure |
