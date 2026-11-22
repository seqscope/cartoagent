# Regions: tuning, picking, CartoScope

## Detection, step by step

`cartoagent roi detect --help` lists the steps; each is a parameter recorded in provenance.

1. Target factors from `-k` and/or `-g` (each gene votes for the factor holding most of its model-matrix weight;
   kept at `--pick-min-share`, default 0.1).
2. Per molecule, target mass = sum of P over its top-3 labels that are targets.
3. Total and target mass on a `--grid` (4 µm) raster, gaussian-smoothed (`--sigma`); fraction = target / total.
4. Mask = fraction >= `--min-frac` and density >= `--min-density`; connected components.
5. circle: equal-area circle per component (overlaps merged); blob: the component outline, holes filled.
6. Grow by `--pad`; keep radius in [`--min-radius`, `--max-radius`] and target mass >= `--min-mass`.
7. score = target mass / molecules in the ROI; ids numbered by descending score.

Defaults: circle sigma 8, min-frac 0.5, radius 40–200 µm, min-mass 500; blob sigma 12, min-frac 0.3,
min-radius 25, no max, min-mass 1000.

## Tune by looking

| Symptom on the overview | Knob |
|---|---|
| faint or small structures missed | lower `--min-frac`, `--min-mass` or `--min-radius` |
| neighbours merged | lower `--sigma` (touching structures merge anyway) |
| ragged or fragmented blobs | raise `--sigma` |
| many tiny hits | raise `--min-mass` (e.g. 2000 for infiltrates) |
| boundary too tight (capsule, rim outside) | `--pad <µm>` |
| a large structure at the edge of `--bbox` missing | widen the bbox: ROIs with centres outside are dropped |
| wrong structure picked by `-g` | read `<out>.factors.tsv`; pass `-k` instead |

Tune to find the structures the user describes, then report what came back. A count that contradicts the user's
expectation is a result to show (numbers and overview), not a reason to move thresholds until it agrees.

Review several sets on one overview: `roi show -r <a>.rois.geojson -r <b>.rois.geojson -k <K,K>`;
`--zoom --pad 50` for a close-up. Unhighlighted labels are `#404040` (`--others dim` keeps their colours at 40%),
so black means no molecules.

## Pick one ROI from many (record the rule)

- **Largest:** max `area` in `<out>.rois.tsv`. **Strongest:** max `score`.
- **Matches a drawn ROI:** intersection over union.
  ```bash
  <checkout>/.venv/bin/python -c "
  import sys; from cartoagent.roi import load_rois
  ref = load_rois(sys.argv[1])[0].geom
  for r in load_rois(sys.argv[2]):
      print(r.name, round(r.geom.intersection(ref).area / r.geom.union(ref).area, 3))
  " <drawn.geojson> <prefix>.rois.geojson
  ```
- **A comparison region** (a compartment next to a structure): among detections with `score` >= ~0.85, the one
  whose `area` is closest to the reference ROI's. Report molecules per µm² (`n_molecules / area`) for both, since
  density can differ several-fold. Confirm the rule with the user.
- **Representative:** show candidates and let the user choose.

Then copy the chosen one under a stable name: `roi make --from <set>.rois.geojson --from-name <id> --name <name>`.

## CartoScope round trip

- **Import:** the user draws in CartoScope and exports GeoJSON. Any wrapper, list of wrappers, Feature,
  FeatureCollection or bare Polygon/MultiPolygon in µm loads. Holes are dropped with a warning; vertices punkst
  would reject are nudged by <= 0.2 µm (logged). Run `roi show -r <file>` and ask the user whether it landed
  where they meant. The browser download (`downloadRoisGeojson`, including `roi-bookmark-` ids) and a Playwright
  MCP result spilled to a file load as they are (titles kept, µm unchanged); no Python snippet is needed.
- **Coordinates:** the Catalog frame, y up as CartoScope shows it. Coordinates read off CartoScope go straight
  into `--rect/--circle/--polygon` and `--bbox`. Maps are drawn y down (`--orient yup` shows the CartoScope view).
- **Export for upload:** `roi detect` and `roi make -d <ds>` write the Catalog id and zoom (a `zoomLevel` or
  `zoom` key in catalog.yaml, else 18; the key names are provisional until a Catalog states one); otherwise
  `roi make` needs `--catalog-id <the Sample's Dataset id>` (with `--from`, the source's is kept); `--catalog-id`
  always overrides. `cartoscope stage` writes the Sample's catalogId and zoom into every staged file whatever the
  source carried.
- **Upload:** a change to the user's CartoScope session. Only through the `cartoscope-browser` skill, in the
  user's own signed-in browser, after the user confirms the batch (host, Dataset and Sample, count, the list of
  titles); a changed batch is a new confirmation. Without that, stage the set (`cartoscope stage`) and hand the
  user the `per_roi/` folder. Titles must be unique in the session: CartoScope keys restored ROIs by title, so
  never upload onto a session or Bookmark that already holds the same titles. `--group <token>` prefixes every
  title so the layer list's search box can filter the set.
- **Size:** one Bookmark item holds 400 KB. `cartoscope stage` flags a larger file; `roi pack` simplifies many
  ROIs to fit (and refuses when that would lose polygon parts); `domains compose --max-kb 300` does the same for a
  domain set.
- **A saved Bookmark's ROIs:** `roi from-bookmark <id or link> [--titles T1,T2 | --title-prefix P] -o <prefix>`
  reads them without a browser, only when the user has set up the read (`cartoagent doctor` says whether it is
  configured). Exit 4 "not configured": open the Bookmark in the browser (a read) and download the ROIs. Exit 5:
  the Bookmark stores ROIs without geometry, nothing is written; use the browser. It never changes the Bookmark.
  `<prefix>.<layer>.colors.tsv` reproduces the Bookmark's layer colours in `draw --colors`.
- A FeatureCollection (`<out>.rois.geojson`) given to `composition`, `crosstab` or `draw -r` counts as one ROI
  per feature (one table row or image each); punkst or pmpoint reading the file directly see the union.

## Window fields: tuning

- `--step-um` sets the grid the windows slide on (default 12 µm; for gene scoring this is a convention, an
  earlier field picker used 50 µm bins, so pass `--step-um 50` to match it). A finer step is more precise and
  slower.
- `--min-tissue` (default 0.8 of the fullest window's tissue) keeps fields on the section; ties go to the window
  with more kept hexagons.
- The size of one screenshot field (e.g. the µm extent of one CartoScope panel at a given zoom and render width)
  is a Runbook value, not a default.

## Rings

`roi make --from <hot>.geojson --ring GAP,OUTER` writes the band from GAP to OUTER µm around the source.
`min_distance` in the result is measured on the written file: rounding and the punkst vertex nudge can bring it
up to about 0.3 µm below GAP, and a ring that would touch the source after rounding exits 4 (use GAP >= 1 µm).

## Building ROIs from other geometry

- **from-cells:** holes of the parent ROI exclude cells; `--exclude-distance` is a tuned value (Parameter file
  key `xr_boundaries.exclude_distance`) and exits 4 without one; `--max-rois` guards against thousands of files.
  Cells with zero area are skipped and counted.
- **from-hex:** the hexagon pitch comes from the hexagons; the region is padded by one pitch and hexagons are
  kept by centre; `--simplify 1` cuts vertices 5-10x; per-label files carry no holes; the `role: hole` features
  in `<out>.rois.geojson` are for display only (do not pass that file to analyses).
- **pack:** tolerance 0 first, then 5 µm x1.6 up to 200 µm; refusals: a target of 400 KB or more, lost polygon
  parts, duplicate titles, empty input, and invalid geometry that the repair on load changes.
- **concordance:** `covered_frac` below `--min-cover` gives '-' (low coverage), not discordance.
- **Tissue sections** (`sections detect`, skill `section-identification`): one ROI per section, with detection ids
  S01, S02 ... that change when the detected set changes. Its detection values have no defaults (flags or the
  Parameter file's `sections` module); look at `<prefix>.review.png` with the user before using the sections, and
  map detection ids to persistent ids with `sections catalog`.
- **Domains** (`domains partition`, skill `tissue-domains`): one ROI file with classes `DOM.<LABEL>` and their
  domains `DOM.<LABEL>/D###`; class labels are DRAFT. `domains compose` cuts the tree at one level and opens the
  named groups (`SUP.<A+B>` above the class level, `DOM.<LABEL>.G<k>` below it), reusing the partition's polygons;
  `-r <roi>` keeps only expanded domains that touch an ROI. Follow every partition with `domains subfloor`: what
  the size floor dropped is a candidate, not a finding.
- **Another Sample's frame:** `align apply <rigid>.json -r <roi> -o <out>` moves ROIs from the moving Sample into
  the fixed one (`--inverse` for the way back) and writes the target Sample's catalogId.
