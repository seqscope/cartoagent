# Define regions: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the script of `lite.md` by yourself: inside a Runbook it
would leave results with no Record. Use it only when the user asks for that.

`cartoagent roi detect` finds regions with the same detection code as the lite script and adds what cartoagent has:
the Dataset may be an Alias of the Runbook, the molecules are read once and cached, a local Run directory can be
the source, every run leaves a Record, and more routes make ROIs (boxes, circles, polygons, rings, ROIs drawn in
CartoScope or kept in a Bookmark, cells, hexagon labels, fixed-size windows). The blob outline is drawn with
shapely here, so it can differ from the lite script's by a few per cent of the area; the regions found are the
same. In `regions.md`, `--box` is `--bbox` here, and `-k` is short for `--factors`, `-g` for `--marker-genes`.

## Where the work goes

An ROI file is a CartoScope single-ROI wrapper (`catalogId`, `title`, `color`, `geometry`) in the Catalog's µm
frame; punkst, pmpoint and CartoScope read the files cartoagent writes. Write them under the Runbook:
`-o <runbook>/common/<NN>-<what>/cache/roi/<prefix>` while exploring, and from a notebook step with
`out="results/<prefix>"` once another notebook or a display item reads them (skill `cartoagent`, *Where outputs
go*; in a Runbook of the earlier layout, one with `run.sh`, keep writing to `<runbook>/results/roi/<prefix>`).

## Choose the route (ask when unclear)

Step 0 of `SKILL.md` decides between detecting and drawing; these are the commands of each route.

| The user describes | Route |
|---|---|
| compact, round structures | `roi detect --shape circle` |
| compact, irregular (infiltrates, nests, hot spots of a program) | `roi detect --shape blob` |
| coarse zones, a diffuse program, a gradient, a "lesion" with no compact marker | **do not detect**: ask for a CartoScope-drawn ROI, or propose `roi make --rect/--polygon` from coordinates read off an overview and confirm them |
| a region the user drew | `roi make --from <export> --name <name>`, then `roi show` to confirm where it lands |
| ROIs downloaded from the browser (download file or a Playwright result file) | `roi make --from <file> --from-name <title> --name <name>`; `roi show -r <file>` reads every ROI in it |
| ROIs of a saved CartoScope Bookmark | `roi from-bookmark BOOKMARK_ID|URL -o <prefix>` (opt-in: when it exits 4 "not configured", use the browser route). Writes `<prefix>.rois.geojson`, one ROI file per title, `<prefix>.bookmark.json` and `<prefix>.<layer>.colors.tsv`. Exit 5 = ROIs stored without geometry: nothing is written; use the browser route |
| a control next to a focal structure (ROI vs surroundings) | `roi make --from <hot>.geojson --ring GAP,OUTER [-d <ds> --within-layer <model> --within-factors <K,K>]` |
| fields of a fixed size for magnified views ("best 3 fields of W x H") | `roi detect --shape window --size W,H --top N` |
| a control region | a ring around the structure (`--ring`, kept to the same tissue with `--within-factors`), or a matched-size box or circle in comparable tissue away from it (or `markers --rest`) |
| one ROI per segmented cell in a region (e.g. to review cells in CartoScope) | `roi from-cells <ds> -r <parent>.geojson [--exclude <drawn>.geojson --exclude-distance <um>] -o <prefix>` (the distance has no default: ask, or take it from the Runbook's Parameter file) |
| the platform's own outlines (Xenium `nucleus_boundaries` or `cell_boundaries`, `.parquet` or `.csv.gz`) as one file that distances are measured to | `roi from-cells <ds> --boundaries <file> --cell-model <cm> [-k <K,K>] -r <roi>.geojson --margin <um> --one-file -o <prefix>`, then `profile edge --structure-file <prefix>.rois.geojson` (skill `gradient-profiles`) |
| zones from a hexagon labelling (top factor, or a label table) as ROIs | `roi from-hex <ds> -m <model> [-r <roi>] [--simplify 1] [--min-hex N] -o <prefix>`; holes are dropped from the ROIs and written as `role: hole` features for display |
| many ROIs to load into one CartoScope Bookmark | `roi pack <rois>.geojson -d <ds> -o <prefix>` (fits the 400 KB Bookmark item; nothing is uploaded) |
| one ROI per Tissue section of a slide or chip | skill `section-identification` (`sections detect <ds> -s <sample> -o <prefix>`; look at `<prefix>.review.png` with the user; exit 3 = review flags to show) |
| "partition the tissue into domains" | skill `tissue-domains` (`domains partition` writes the classes and their domains as one ROI file) |
| domains at mixed granularity (a coarse cut, a few classes opened up) | `domains tree <prefix> -o <dir>`, then `domains compose <prefix> --tree <dir>/tree.json --expand <CLASS> [--max-kb 300] -o <frontier>.geojson` (skill `tissue-domains`) |
| the same region on another Sample of the tissue (serial section, other platform) | `align search` (checked with the user), then `align apply <rigid>.json -r <roi>.geojson -o <roi>.moved.geojson` (skill `spatial-maps`, reference "Two sections of one block") |
| which existing labels (hand-drawn ROIs, a reviewed partition) cover each region | `roi concordance --regions <p>.geojson --anchors <a>.geojson [--rename <map>.tsv] -o <out>.tsv` |

## 1 · Choose the factors

```bash
cartoagent info <ds> -s <sample> --factors <model> [--draft-names]   # K, name, label status, colour, top genes
cartoagent info <ds> -s <sample> -g <G1,G2,...>                       # marker genes on the panel?
```

## 2 · Detect

```bash
cartoagent roi detect -d <ds> -s <sample> -m <model> -k <K,K> --shape blob --name <prefix> \
    [--bbox x0,y0,x1,y1] -o <runbook>/common/<NN>-<what>/cache/roi/<prefix>
cartoagent roi detect -d <ds> -s <sample> -m <model> -g <G1,G2> --shape circle --name <prefix> -o ...
```

- `-k` targets factors directly; `-g` lets marker genes vote for factors (table `<out>.factors.tsv`, the log names
  the picks); `-l <layer>` detects on another decode layer (e.g. a cell model per pixel). One of them must be
  given; every other value has a starting value for the shape (`roi detect --help` lists them).
- **Comparing models in the regions?** Use `--target genes -g <G1,G2,...>`. The genes' own molecules are then
  the target and no model is involved, so no model defines the regions it is scored in. A gene's share of a
  structure's molecules is small (a few %), so lower `--min-frac` (about 0.1–0.2 for a 5–10 gene set). Add genes of
  the other cell types the structure is dense in, and drop genes that other tissue also expresses. Check that the
  same ROIs come back at two thresholds.
- Outputs: `<out>.rois.tsv` (`roi_id kind cx cy radius area score n_molecules factors genes target_mass ...`),
  `<out>.rois.geojson` (all), `<out>.<roi_id>.geojson` (each), `<out>.overview.png`, the Record.
- The first run streams the Sample's molecules (tens of seconds remotely; cached afterwards). `--bbox` limits the
  search for a quick look; ROIs whose centre lies outside it are dropped (logged), so a large structure on its edge
  vanishes.
- **Open `<out>.overview.png` and look at it after every run** and tune (`regions.md`) before reporting any count.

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
  fullest window's tissue) are skipped, so a field does not sit off the section; ties go to the window with more
  kept hexagons. `--step-um` sets the grid the windows slide on (default 12 µm; an earlier field picker used 50 µm
  bins for gene scoring, so pass `--step-um 50` to match it). The size of one screenshot field is a Runbook value,
  not a default.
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
- **Rings:** `--ring GAP,OUTER` writes the band from GAP to OUTER µm around the source and opens its hole with a
  0.5 µm slit, so the ring keeps its hole (a ring written with its hole would lose it in the molecule table: punkst
  export-pmtiles reads the outer outline only and pmpoint rejects a hole).
  `min_distance` in the result is measured on the written file: rounding and the punkst vertex nudge can bring it
  up to about 0.3 µm below GAP, and a ring that would touch the source after rounding exits 4 (use GAP >= 1 µm).

## Review with the user

```bash
cartoagent roi show -d <ds> -s <sample> -m <model> -r <a>.geojson [-r <b>.geojson] -k <K,K> \
    --colors "#ffd000,#00e5ff" [--zoom --pad 50] -o .../roi/review
```

Open the image and look at it. Unhighlighted labels are `#404040` (`--others dim` keeps their colours at 40%), so
black means no molecules. Show candidates (overview + `composition` across them) and let the user choose a
"representative" ROI: that is a biological judgement. Record the rule and its numbers in the note above the step.
For "is this the one / does it merge with that one" questions add `--highlight <name>[,<name>]` (red first, others
pale).

**Pick one ROI from many (record the rule):**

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

## Explore them in CartoScope

A Bookmark file of the regions over the factor map: write its settings (the Catalog's background, the model's
factor layer, the ROI file, `view: fit: rois`) and run `cartoagent bookmark write` and `cartoagent bookmark check`
(skill `cartoscope-bookmark`). Its description says how the regions were chosen.

## CartoScope round trip

- **In (reads, free).** ROIs the user drew: they download them, or the `cartoscope-roi-geojson` skill reads them out of
  the live session (`downloadRoisGeojson`); the download file, or a Playwright result spilled to a file, goes
  straight into `roi make --from <file> --from-name '<title>' --name <name> -o <prefix>` (titles kept, µm
  unchanged). Any wrapper, list of wrappers, Feature, FeatureCollection or bare Polygon/MultiPolygon in µm loads;
  holes are dropped with a warning; vertices punkst would reject are nudged by <= 0.2 µm (logged). Always
  `roi show -r <file>` and ask the user whether it landed where they meant.
- **Coordinates:** the Catalog frame, y up as CartoScope shows it. Coordinates read off CartoScope go straight
  into `--rect/--circle/--polygon` and `--bbox`. Maps are drawn y down (`--orient yup` shows the CartoScope view).
- **A saved Bookmark's ROIs:** `roi from-bookmark <id or link> [--titles T1,T2 | --title-prefix P] -o <prefix>`
  reads them without a browser, only when the user has set up the read (`cartoagent doctor` says whether it is
  configured). Exit 4 "not configured": open the Bookmark in the browser (a read) and download the ROIs. Exit 5:
  the Bookmark stores ROIs without geometry, nothing is written; use the browser. It never changes the Bookmark.
  `<prefix>.<layer>.colors.tsv` reproduces the Bookmark's layer colours in `draw --colors`.
- **Export for upload:** `roi detect` and `roi make -d <ds>` write the Catalog id and zoom (a `zoomLevel` or `zoom`
  key in catalog.yaml, else 18; the key names are provisional until a Catalog states one); otherwise `roi make`
  needs `--catalog-id <the Sample's Dataset id>` (with `--from`, the source's is kept); `--catalog-id` always
  overrides. `cartoscope stage` writes the Sample's catalogId and zoom into every staged file whatever the source
  carried.
- **Out (session changes, confirmed once per batch).** Stage the set first:
  `cartoagent cartoscope stage -d <ds> -s <sample> -r <rois>.geojson [--group <token>] [--playwright <name>]`
  writes `per_roi/NN_<title>.geojson` with the Sample's catalogId, refuses duplicate titles and flags files over
  400 KB (many ROIs: `roi pack` first; domain sets: `domains compose --max-kb 300`). Upload only through the
  `cartoscope-roi-geojson` skill, in the user's own signed-in browser, after the user confirms the batch (host,
  Dataset and Sample, count, the list of titles); a changed batch is a new confirmation. Otherwise hand the user
  the staged folder and say how to upload it (ROI drawer, Upload, pick the `per_roi/` files). Titles must be unique
  in the session: CartoScope keys restored ROIs by title, so never upload onto a session or Bookmark that already
  holds the same titles. `--group <token>` prefixes every title so the layer list's search box can filter the set.
- **Saving** the session as a Bookmark is a separate approval for that one Bookmark, always Unlisted; record its
  URL in the note above the step it belongs to. Uploaded ROIs live only in the tab until then.
- A FeatureCollection (`<out>.rois.geojson`) given to `composition`, `crosstab` or `draw -r` counts as one ROI per
  feature (one table row or image each); punkst or pmpoint reading the file directly see the union.

## Building ROIs from other geometry

- **from-cells:** holes of the parent ROI exclude cells; `--exclude-distance` is a tuned value (Parameter file
  key `xr_boundaries.exclude_distance`) and exits 4 without one; `--max-rois` guards against thousands of files.
  Cells with zero area are skipped and counted. `--margin UM` keeps every outline that touches the region grown by UM
  (the nearest nucleus may lie just outside): give the same regions here and to `profile edge`. `--one-file` writes
  one file with the corners as they are; it is for distances and for marks on a figure, not for punkst or pmpoint.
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

## Review cells by eye, export to a collaborator

- A per-cell call that depends on what is inside or next to a few cells (spillover, merged cells): `roi review
  build` turns a short selection into CartoScope ROIs and a verification sheet; `roi review merge` joins the
  verdicts back by cell id. Loop, verdicts and design points:
  [cartoagent/per-cell-review.md](cartoagent/per-cell-review.md).
- ROIs for someone else to compute on: `roi export` writes the files, MANIFEST.json (frame, bboxes, derivation,
  limitations, ranked asks) and a README with an UNSENT message draft; the user sends it.
  [cartoagent/collaborator-export.md](cartoagent/collaborator-export.md).

## Pitfalls

- An ROI file carries over across models and Samples of the same section; factor ids do not.
- Multi-sample work: put the Sample in the ROI name (`<sample>_<name>`) and always pass `-s`.
- **Cost and cache.** The first detection or command on a whole Sample streams its molecules once; every later
  command on the same ROI geometry (any model, Layer or name) reuses the cached Extract. A renamed copy keeps the
  cache; `--buffer`, a re-detection or an edited vertex makes a new Extract.

## Report back, in a Runbook

Besides what `SKILL.md` lists, give the paths of the ROI files and of the overview, and record the factors, every
value changed after looking, and the user's choice of region in the note above the step that uses them.
