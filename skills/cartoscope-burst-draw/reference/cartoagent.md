# CartoScope burst draw: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the files of `lite.md` by yourself: inside a Runbook the
ROIs would be staged and read with no Record. Use them only when the user asks for that.

Browser setup, the driver, the Dataset check and the Records are those of skill `cartoscope-roi-geojson`
(`reference/cartoagent.md`). `cartoagent cartoscope stage ... --playwright <name>` copies the modules into
`.playwright-mcp/<name>/js/`; load `fiber.js`, `ui.js`, `roi_io.js`, `flows.js`, then `burst.js`. `catalog_id` and
`zoom` come from the staged `manifest.json` or from `cartoagent info`. The ROIs live in the tab until they are kept
as a Bookmark file (skill `cartoscope-bookmark`); an online Bookmark is approved on its own.

## The transform: no calibration

cartoagent's `burst.js` turns longitude and latitude into micrometres with the exact map projection CartoScope uses:
1 µm at 1 metre of Web Mercator (EPSG:3857), spherical, R = 6378137 m:

```
x = R * lng * pi / 180
y = R * ln(tan(pi / 4 + lat * pi / 360))        (computed as R * asinh(tan(lat * pi / 180)))
lng = x / R * 180 / pi,   lat = atan(sinh(y / R)) * 180 / pi
```

It needs no calibration and has no drift that grows with distance. So:

- **leave `cal` out** of `install` and of `measureReferenceDrift` (`measureReferenceDrift({})`). A `cal` given
  there switches the module back to the linear transform of cartoagent-lite; it is kept only as an override, and
  no constants ship for it;
- run **step 3** of the skill as a check, with at least 3 references (5 is better), on the first burst session of a
  Dataset: it has not been checked live yet;
- skip the correction (step 4 after the download, and step 6) unless that check shows a trend; in step 5 delete
  only the reference ROIs (a batch: confirm it), so that they are not kept with the session.

## Reading the check

`measureReferenceDrift({})` lists each reference's drift (`dx_um`, `dy_um`) and the map source it matched;
`fitDriftAffine(...)` fits `drift = a + b_sx * x + c_sy * y` per axis. Expect drifts well under 1 µm and
coefficients near zero. A clear trend means the exact transform does not hold for this Dataset: stop burst drawing,
report the numbers to the user and record them in
[compat.md](../../cartoscope-roi-geojson/reference/cartoagent/compat.md). The correction, if one is ever needed, is
steps 4 to 6 of the skill (each change a batch: confirm each).

## After drawing

Download the session's ROIs (skill `cartoscope-roi-geojson`, Get ROIs out, with `saveAs`), keep the titles of this
run (the prefix and the numbers from the start number on), and check them on the map:

```bash
cartoagent roi show -d <ds> -s <sample> -r <download>.geojson -o <out>
cartoagent roi make --from <download>.geojson --from-name '<title>' --name <name> -o <prefix>
```

The next free number's primary source is the Runbook's own ROI files for the prefix. When the drawn ROIs are
cells for a per-cell review, give each a `cell` id of your own (for example its title) and build the review set
from the downloaded GeoJSON (skill `define-regions`, `reference/cartoagent/per-cell-review.md`).

## Errors that differ from the skill's table

| Symptom | Cause | Fix |
|---|---|---|
| `install` throws on `nextNum` | no start number | read it as in step 1 |
| ROIs off by a trend that grows across the tissue | a `cal` was passed | install again without `cal` |

When something in CartoScope does not do what its interface says, follow skill `cartoscope-bug-report`:
confirm it in a fresh session, write a local note, and go on. Never post it.
