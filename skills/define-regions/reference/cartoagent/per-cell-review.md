# Per-cell review: cells as ROIs, verdicts back into the table

Use this when a reading of segmented cells depends on what is physically inside or next to a few cells: a
spillover claim, a suspected merged cell, an unexpected co-expression. CartoScope is the one place that shows the
outline, the neighbours and the molecules together. `cartoagent roi review` turns a short list of cells into ROIs
the user can look at, gives them a sheet to fill, and joins the verdicts back onto the analysis table by cell id.

## The loop

1. **Cell polygons.** Either the boundaries table of `cartoagent extract --cells` (`<out>.boundaries.tsv`: `roi
   cell_id K name x y area vertices`), or a GeoJSON FeatureCollection with one feature per cell: `properties.cell`
   (or `cell_id`) is the id used by the analysis table, the other properties are the calls and metrics, and the
   geometry is the cell's fragments as a Polygon or MultiPolygon in the Catalog's µm frame.
2. **Selection** (`selection.tsv`: `cell`, `title`, `reason`, optional `color`), chosen by a rule you write down
   in the note above the step (for example: the three strongest cases per class, plus two clean references per class).
3. **Build:**
   ```bash
   cartoagent roi review build <ds> -s <sample> --geojson cells.geojson --select selection.tsv \
       --sheet-cols call,depth,n_foreign --colors ABC=#3399FF,DEF=#FF9900 --group <token> \
       -o <runbook>/common/<NN>-<what>/results/review/<set>
   ```
   Outputs: `per_roi/NN_<title>.geojson` (one ROI per cell, the files to upload, in list order),
   `rois_native.json` (all of them), `verification_sheet.tsv`, `stage_rois.js` with `--stage-js`, and
   `review.provenance.json`. The catalogId is the Sample's Catalog id (`--catalog-id` overrides it);
   the zoomLevel is the one the Catalog states, else 18 (`--zoom` overrides it).
4. **Look.** Check `capabilities.browser` of `cartoagent --json info` first (skill `cartoscope-roi-geojson`,
   `reference/cartoagent.md`): local data opens only through its verified public copy; with no public copy there is
   no browser review: offer maps of each ROI instead (`roi show`, `draw factors`, `draw cells`; skill
   `spatial-maps`) for the user to judge. Otherwise:
   - **Stage** the set: `cartoagent cartoscope stage -d <ds> -s <sample> -r <set>/rois_native.json --playwright
     <set>` (do not pass `--group` again: the titles already carry it).
   - **The session** (optional; a batch: confirm site, Dataset, count and titles once):
     ```bash
     cartoagent cartoscope script review-session -d <ds> -s <sample> --rois .playwright-mcp/<set> \
         --layers-under bg:<background> --layers-under 'factor:<cell model>,mode=CELLS,radius=0.6' \
         --genes-over '<Group>=<GENE>+<GENE>:#RRGGBB' --first-roi <title> -o .playwright-mcp/<set>/session.js
     ```
     Layers go in bottom-up: backgrounds, factor layers, then the ROIs, then gene groups, each with a pinned colour.
     Over a background, a cell model in CELLS mode with radius 0.6 keeps the nuclei visible. Run it with
     `browser_run_code_unsafe({ filename: '.playwright-mcp/<set>/session.js' })`: it opens the launch link, adds
     the layers, uploads the ROIs, checks their count and titles, sets their fill to 0.3, frames the first ROI and
     saves nothing. If it throws, the message names the step; a rerun starts a new session.
   - **The Bookmark file** (no account, no approval): write `<set>/review.bookmark.yaml` (the Dataset, the layers
     bottom first, each gene as its own layer with its colour, `rois:` naming `rois_native.json`, `view: fit: rois`),
     then `cartoagent bookmark write <set>/review.bookmark.yaml` and `cartoagent bookmark check
     <set>/review.bookmark.json --settings <set>/review.bookmark.yaml`, which must end with "The Bookmark matches the
     analysis." Factor names come from the Runbook's Names table (approved rows; draft rows only with
     `--draft-names`). Gene groups and hidden factors are not written to a file yet: list genes one per layer, or
     use the session above. Write the settings, `write` and `check` as steps of the notebook that made the set.
   - **Hand over** the file and the sheet: open `<site>/datasets`, click **Bookmark**, choose the file, **Preview**,
     **Open bookmark**; ROIs load after a few seconds, gene layers after up to a minute; walk the ROIs in the
     sheet's `list_order` (the layer search box with the group token narrows the list). When ROIs were added or
     redrawn, the reviewer saves the session as a file (**Save and share current work**, a title and a
     description, Offline, **Download**) and sends it back.
   - **A returned file:** `cartoagent bookmark check <file> --settings <set>/review.bookmark.yaml` says what
     changed, and `cartoagent bookmark read <file> -o <set>/returned` turns it into ROI files and settings.
   - **A link** only when the user asks for one (skill `cartoscope-bookmark`, `reference/cartoagent.md`: approved
     on its own, always Unlisted).
5. **Fill** `verdict` and `note` in the sheet, one row per cell. The filled sheet is a Judgement: it is kept in
   the group's `results/` (never in `cache/`, which a full run empties) and listed under `judgements:` in
   `runbook.yaml`. In a Runbook of the earlier layout (one with `run.sh`) the set is under
   `<runbook>/results/review/<set>`.
6. **Merge:**
   ```bash
   cartoagent roi review merge --sheet <set>/verification_sheet.tsv --cells cells.tsv [--id-col cell_id] \
       -o <set>/cells_verified.tsv
   ```
   The verdict outranks the automated call for those cells. Cite the Bookmark next to the result.

## Verdicts

| verdict | meaning |
|---|---|
| `spillover` | foreign molecules inside the outline come from a neighbour; the outline itself is plausible |
| `merged-cell` | the outline covers two cells |
| `real-expression` | the molecules belong to this cell |
| `mis-assigned` | the outline is another cell type that passed the call (the cell is the neighbour's type) |
| `clean` | a reference cell with nothing foreign in it |
| `unclear` | the viewer does not settle it |

Free text goes in `note`. `merge` exits 4 on any other verdict; an empty verdict means "not reviewed yet".

## Design points

- **A dozen ROIs, not the cohort.** The reviewer's attention is the limit. Pick the cells that decide the
  question plus a few clean references, and give each a `reason`.
- **Titles encode the call**, so the reviewer sees the claim before the cell: `<CLASS>_<why>_<nn>`, e.g. a
  class code, `spill` or `clean`, and a number. The part before the first `_` is the class. It picks the colour
  (`--colors CLASS=#HEX`, a `color` column in the selection wins, else grey) and the ordering group.
- **Order.** CartoScope's ROI list does not show which outline is which on the map. `--order abut` (default)
  chains each class by nearest neighbour, so touching cells sit next to each other in the list; `--order given`
  keeps the selection order. The order is the `per_roi/` file order and the sheet's `list_order`.
- **A group is a title prefix.** `--group <token>` makes every title `<token>/<title>`; CartoScope's layer search
  box filters on it. Keep the token short and upload into a session that holds no other ROIs.
- **Titles and cells are unique.** CartoScope keys restored ROIs by title, so a duplicate title duplicates rows in
  its layer list; `build` refuses both duplicate titles and a cell selected twice (it would have no single
  verdict). Never upload onto a Bookmark that already carries the same titles.
- **The outline shown is the cell's largest fragment.** The sheet's `n_fragments` counts the fragments; a cell in
  several pieces is itself a segmentation flag.
- **Metric columns are a choice.** `--sheet-cols` names the properties copied onto the sheet (`''` for none);
  without it `build` exits 4.
- **Rebuilds are clean.** A rebuild into the same folder removes the old `per_roi/` files, so a shorter
  selection never uploads last time's cells.
- **Cell ids are text.** A numeric id in the GeoJSON or the boundaries table matches the same id in the
  selection and in the analysis table.

## Reading the verdicts

- Report counts per verdict and per class, with the selection rule next to them: a verdict describes the selected
  cells, not the cohort. A dozen cells chosen as the strongest cases say how often the strongest cases are
  artefacts, not how common the effect is.
- A clean reference judged `spillover` or `merged-cell` questions the reference set itself; say so.
- `unclear` is a result. Do not ask the reviewer to choose again unless the user wants a second pass; a second pass
  is a new sheet column or a new set, never an overwrite.
- An empty verdict means "not reviewed": report those cells as such, not as clean. Keep the automated call beside
  the verdict in `cells_verified.tsv`, and cite the Bookmark file the reviewer used next to every number that rests
  on the verdicts.

## Cells the segmentation missed

- **Every cell inside a region**, for example to fill in cells nobody drew:
  ```bash
  cartoagent roi from-cells -d <ds> -s <sample> --cell-model <cell model> -r <parent>.geojson \
      [--exclude <drawn>.geojson --exclude-distance <um>] [-k <K,K>] --prefix <PREFIX>_ -o <prefix>
  ```
  It writes one ROI per cell whose centroid lies inside the parent (holes excluded), `<prefix>.rois.geojson` and
  `<prefix>.cells.tsv`. `--exclude` drops cells within `--exclude-distance` µm of an ROI already drawn. That
  distance has no default: ask the user or take it from the Runbook's Parameter file (`--params`), and never shrink
  it to make more cells match. The parent and the drawn ROIs come from a Bookmark file (`bookmark read`), a saved
  link (`roi from-bookmark`) or the live session (skill `cartoscope-roi-geojson`, Get ROIs out).
- **Dense tissue.** Segmentation misses or merges cells where cells are packed tightly. Treat a region with visibly
  fewer segmented cells than real ones as a finding to report, not something to tune away: say how many cells the
  segmentation gives there against what the background shows, and do not loosen filters to make the counts agree.
  When the user wants those cells reviewed anyway, the user draws them with burst draw (skill
  `cartoscope-burst-draw`; a batch: confirm the prefix, numbers, colour and count); download them, give each a
  `cell` id of your own (for example its title), and build the review set from that GeoJSON.

## Regions instead of cells

Any ROI can be reviewed the same way. Give each feature a unique `cell` property (the region id the analysis table
uses) and pass the GeoJSON to `roi review build --geojson`. Regions from a hexagon labelling come from `roi
from-hex`, structures from `roi detect`, hand-drawn ones from the browser download. Keep a set small enough for a
400 KB online Bookmark if a link may be wanted (`roi pack` simplifies a large set).
