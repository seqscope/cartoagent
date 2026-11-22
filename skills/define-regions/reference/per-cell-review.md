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
4. **Look** (the browser half): the user, or the agent with the `review-in-cartoscope` skill (browser rules in `cartoscope-browser`), uploads `per_roi/`
   into a CartoScope session of the same Dataset, adds the layers under and over the ROIs, and saves an Unlisted
   Bookmark for the reviewer. Each Bookmark save is approved on its own and is always Unlisted; the `per_roi/`
   upload is confirmed once for the batch.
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
