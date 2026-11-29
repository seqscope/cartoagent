# Burst draw

Burst draw turns each polygon the user finishes on the map into a named, numbered ROI, with no Create or Confirm
click: `prefix + zero-padded number` (`ROI001`, `GL017`). It is for many hand-drawn regions in a row, for example
cells that segmentation missed in dense tissue. Polygons that a program can compute (cells, hexagon labels,
detected structures) are never drawn: build them with `cartoagent roi ...` and upload them
([upload.md](upload.md)).

Burst draw is a batch change to the session: confirm it once, with the prefix, the first number, the colour and
the maximum count. The ROIs live in the tab until a Bookmark is saved (approved on its own).

## Setup

1. Session setup as in the skill: modules `fiber.js`, `ui.js`, `roi_io.js`, `flows.js`, then `burst.js`, and
   `window._cartoCatalog = { catalogId, zoomLevel }`. `zoomLevel` is required here: every ROI is stamped with it.
2. Open the ROI drawer, click **Upload** once, and leave the drawer open: the file input the uploads use exists
   only then. With the drawer closed, every polygon fails (`status().errors` goes above 0).
3. **The next free number**, from two sources, taking the larger: the Runbook's own ROI files for this prefix
   (primary; the browser sees only the ROIs of the loaded session), and the live session:
   ```javascript
   () => window._cartoFlows.listRoiTitles({}).then(r => JSON.stringify(r))
   ```
   `nextNum = max + 1`; 1 for a new prefix.

## Install, watch, stop

```javascript
() => JSON.stringify(window._cartoBurst.install({ catalogId: '<catalog id>', nextNum: <n>,
  prefix: '<prefix>', color: '<#RRGGBB>', max: <count> }))
```

Then tell the user: the next name, the colour, how to draw (press `p` for the polygon tool, click the vertices,
close the shape, click away to deselect: the ROI appears), and how to stop. Progress:
`_cartoBurst.status()` (`errors` is a count there); stop: `_cartoBurst.uninstall()` (returns the count and the
error messages, and clears the canvas). After a reconnect, load the modules again, read the next number again
and install again.

## The transform

Mapbox Draw returns longitude and latitude; CartoScope stores ROIs in the Catalog's µm, placing 1 µm at 1 metre of
Web Mercator (EPSG:3857). burst.js uses the exact spherical projection, R = 6378137 m:

```
x = R * lng * pi / 180
y = R * ln(tan(pi / 4 + lat * pi / 360))        (computed as R * asinh(tan(lat * pi / 180)))
lng = x / R * 180 / pi,   lat = atan(sinh(y / R)) * 180 / pi
```

It needs no calibration and has no drift that grows with distance. (cartoagent-lite fitted a linear transform per
session and corrected its drift afterwards; that model is kept only as an override, `opts.cal = {scale, offX,
offY}`, and no constants ship for it.)

## Check the transform with three reference ROIs

Not yet checked live: on the first burst session of a Dataset, check it.

1. Ask the user to draw at least 3 reference ROIs with CartoScope's own **Create** (5 is better), in another colour,
   spread over the area being drawn (not clustered and not on one line). CartoScope names them `#NNNNN`; pass
   `refPredicate` if the user names them.
2. Measure and fit:
   ```javascript
   () => JSON.stringify(window._cartoBurst.measureReferenceDrift({}))
   () => JSON.stringify(window._cartoBurst.fitDriftAffine(window._cartoBurst.measureReferenceDrift({})))
   ```
   The first lists each reference's drift (`dx_um`, `dy_um`) and the map source it matched; the second fits
   `drift = a + b_sx * x + c_sy * y` per axis and returns `{fitDx, fitDy, nRefs}`. References restored from a
   Bookmark do not count (they render from another source), and collinear references throw.
3. Expect drifts well under 1 µm and coefficients near zero. A clear trend means the exact transform does not
   hold for this Dataset: stop burst drawing, report the numbers to the user, and record them in
   [compat.md](compat.md). The correction, if one is ever needed, is the negative of the fitted drift, applied
   offline to the downloaded ROIs, which are then deleted and uploaded again (both batches: confirm each).
4. Delete the reference ROIs afterwards (a batch: confirm it) so that they are not saved with the Bookmark.

## After drawing

Download the session's ROIs ([../SKILL.md](../SKILL.md), Getting ROIs out), keep the titles of this run (the
prefix and numbers from the start number on), and check them with `cartoagent roi show`. Save a Bookmark only
with the user's approval for that Bookmark.

## Errors

| Symptom | Cause | Fix |
|---|---|---|
| the first polygon uploads nothing, `status().errors` above 0 | the ROI drawer is closed: no file input | open it, click Upload, install again |
| `install` throws on `zoomLevel` | `window._cartoCatalog.zoomLevel` is not set | set it from the staged manifest or the Catalog |
| `install` throws on `nextNum` | no start number | read it as above |
| "Mismatch dataset id" | wrong `catalogId` | set `_cartoCatalog` from this Dataset |
| nothing registers after a pause | a reconnect dropped the page state | load the modules, read the next number, install again |
| `measureReferenceDrift` finds no source | the references came from a Bookmark | draw them with Create in this session |
