# Cells and regions as ROIs

The review loop needs one polygon per reviewed item, in the Catalog's µm, with an id the analysis table uses.

## Segmented cells

- **The cells of a selection**: `roi review build --boundaries <out>.boundaries.tsv` (from `cartoagent extract
  --cells`) or `--geojson cells.geojson` (one feature per cell: `properties.cell` or `cell_id`, the calls and
  metrics as properties, the cell's fragments as a Polygon or MultiPolygon). The ROI shown is the cell's largest
  fragment; the sheet's `n_fragments` counts the pieces, and a cell in several pieces is itself a segmentation
  flag.
- **Every cell inside a region**, for example to look at all cells of a structure or to fill in cells nobody drew:
  ```bash
  cartoagent roi from-cells -d <ds> -s <sample> --cell-model <cell model> -r <parent>.geojson \
      [--exclude <drawn>.geojson --exclude-distance <um>] [-k <K,K>] --prefix <PREFIX>_ -o <prefix>
  ```
  It writes one ROI per cell whose centroid lies inside the parent (holes excluded), `<prefix>.rois.geojson` and
  `<prefix>.cells.tsv`. `--exclude` drops cells whose centroid is within `--exclude-distance` µm of an ROI already
  drawn. That distance has no default: it was tuned on one Dataset and need not transfer; ask the user or take it
  from the Runbook's Parameter file (`--params`), and never shrink it to make more cells match.
- Get the parent region and the already-drawn ROIs from the session with the browser download
  (`skills/cartoscope-browser/SKILL.md`, Getting ROIs out) or from a Bookmark (`roi from-bookmark`), then pass them
  as `-r` and `--exclude`.

## Dense tissue: where segmentation fails

Segmentation misses or merges cells where cells are packed tightly (in the carto-ops measurement, most hand-drawn
cells without a segmented match were in one dense zone). Treat a region with visibly fewer segmented
cells than real ones as a finding to report, not something to tune away:

- say how many cells the segmentation gives there against what the background shows;
- do not lower `--exclude-distance` or loosen filters to make the counts agree;
- when the user wants those cells reviewed anyway, the fallback is **burst draw**: the user draws the cells by
  hand and each finished polygon becomes a numbered ROI (`skills/cartoscope-browser/reference/burst-draw.md`; a
  batch: confirm the prefix, numbers, colour and count). Download them afterwards, give each a `cell` id of your
  own (for example its title), and build the review set from that GeoJSON.

## Regions instead of cells

Any ROI can be reviewed the same way. Give each feature a unique `cell` property (the region id the analysis
table uses) and pass the GeoJSON to `roi review build --geojson`. Regions from a hexagon labelling come from
`roi from-hex`, structures from `roi detect`, hand-drawn ones from the browser download. Keep regions small enough
for a 400 KB Bookmark (`roi pack` simplifies a large set).
