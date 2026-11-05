# The CartoScope screens

From the CartoScope User Manual of October 2026 (Lee Lab, University of Michigan; official documentation:
seqscope.github.io/cartoscope3o). Screens change between builds: when the page differs from this, trust the page
and note the difference in [compat.md](compat.md). This page says what each screen is for, so you can talk with
the user in CartoScope's own words; the selectors the scripts use are in the modules, not here.

## Catalog

Four pages from the top bar: **Summary** (counts and charts of the catalog), **Collections** (multi-Dataset
studies), **Datasets** (cards with filters: free text, tissue, disease, platform, organism, factor and background
layers, collection, source, a gene present, gene count, molecule count, area, date) and **Bookmarks** (saved
views, filtered by scope public or unlisted, by owner, author and date; needs sign-in). **URL** loads an external
Dataset by its link. A card's copy-link icon gives a link that opens that Dataset. The list pages query the
catalog with an in-browser engine; when a network blocks `extensions.duckdb.org` the lists stay empty.

## Launching

Clicking a Dataset title asks whether to add layers now (a wizard: background, then one factor set, then genes;
**Skip all** opens the map) or to load the Dataset only (layers later with **Load**). A launch link opens a
"Launch ... Session" dialog whose confirm button is **Load**. A whole section takes 10 to 30 s to load; the status
bar shows progress and the zoom; at low zoom the points are thinned (the status bar shows the fraction drawn).

## The viewer

- **Header**: Dataset title and id; the **Gene**, **Factor**, **ROI** and **Inspect** drawers; overview map
  toggle; **Save map as PNG or PDF**; **Copy dataset link** (opens the Dataset, not the current edits); the
  bookmark icon (save, needs sign-in); Dataset information; help, documentation and sign-in.
- **Layer panel**: one row per layer, from the left: eye (show or hide), type badge (BG, Gene, Factor, ROI),
  colour, name, settings, drag handle. The top row draws on top. Above the list: select all, hide, colour,
  settings and delete for selected rows, a search box and Visibility and Type chips. **Load** adds layers. Factor
  rows also carry the factor set and the mode.
- **Map toolbar**: collapse the panel, fit, zoom, ruler, compass (north), rotate and flip, reset, polygon (draw
  an ROI; key `p`), trash (delete the selected polygon).
- **Overview map** with the field of view as a red box; **status bar** with zoom, thinning, rotation, pitch, flip
  and the view's x and y extent in µm; a scale bar.

## Layers

- **Background**: greyscale density of all molecules (stands in for H&E or DAPI where none is published).
  Settings: opacity (default 80%), bring to front or send to back.
- **Gene**: each molecule of a gene, or of a gene group, as a point. Settings: name, colour, opacity (80%), radius
  (2.2 px by default; about 0.6 reads as molecules at high zoom), order. The Gene drawer lists every gene with its
  count; **Upload** takes a text file of gene symbols; Group mode (tick genes, name, colour, **Add**) makes one
  layer from several genes.
- **Factor**: the programs of a factor set (FICTURE / punkst), numbered 0..K-1. Modes: **RASTER** (pre-rendered
  tiles; fastest; no per-factor interaction), **HEX** (hexagons from the posterior table; needed for highlighting,
  hover, Inspect and ROI factor statistics), **RAW_PIXEL** (per-pixel assignment; finest, heaviest). Cell-model
  rows can have other modes (for example CELLS, BOUNDARIES, CELL&BOUND). A MULTI-SAMPLE ANALYSIS tag marks a model
  trained jointly over the samples of a collection.

## The Factor drawer

Factor set selector; **Explore Factors** (single-click a chip: marker table; double-click: UMAP; Spatial Map
Interaction: Double-Click or Hover; Spatial Map Visualization: Heatmap or Flat Color; both need HEX or RAW_PIXEL);
the factor chips with **Export**, **Colors**, **Reset** and **View**; the UMAP; the **Overview** table (id, alias,
weight, top 20 genes); a factor's marker table (fold change, -log10 p, count) and volcano.

- **Colors**: shuffle, upload or export a colour map (TSV/CSV), reset, pick one factor's colour.
- **Export**: DE table, pseudobulk, model, summary, UMAP data and images.
- **Alias**: load the AI aliases, **Upload Alias** (a TSV), **Export Alias**, **Clear Alias**, **Reset to
  Curated Alias**; an alias can also be edited by double-clicking it in the Overview table. The manual's own
  advice: aliases are suggestions; check them against the marker genes before using them in a figure.
- **Selective view**: double-click chips to highlight factors (additive); the others dim to a background opacity
  (default 5%; **View** sets 0 to 90%, and a flat background). **Reset** clears it. Heatmap colours each hexagon
  by the posterior of the highlighted factor.

## ROIs

- **Create**: draw vertex by vertex, double-click to close; click a border to edit (drag anchors or midpoints);
  **Confirm**, name it, choose "Load all data immediately" or "Load data based on current level" (for a large
  region), **Create**. A new ROI is filled opaque: lower its opacity to about 25% to see the tissue.
- **Upload** loads polygons from files; **Manage** lists, renames, exports and deletes ROIs.
- **ROI Stats**: pick the ROI, then **Gene** (each gene's count, fold change against the rest of the section,
  -log10 p; opens sorted by fold change, so sort by Log10P or Count) or **Factor** (per factor of a chosen set:
  hexagon count, fold change, -log10 p).
- **Comparison**: two ROIs, per gene or factor; **Conditional** restricts it to one factor.

## Inspect

Pick a visible gene layer or a non-RASTER factor layer and Click or Hover mode, **Start**, then click a hexagon:
its id, µm coordinates, molecule count, top factor with its posterior, and every factor's probability and alias.

## Saving and sharing

| Need | Where |
|---|---|
| a figure of the view | download icon: **Export Map** (PNG or PDF, chosen DPI; the map only) |
| a link to the Dataset | link icon (not the current edits) |
| a view to return to | bookmark icon: a Bookmark, public or unlisted, needs sign-in |
| factor tables, colours, names | Factor drawer: **Export**, **Colors**, **Alias** |
| ROI tables and polygons | ROI drawer: download icon, **Manage** |

## Multi-sample sessions

On the test deployment (`test.cartoscope.app`, as of October 2026): from a collection's Datasets page, **Launch**
sets up a grid of samples (rows, columns, order). **Load** adds a layer to every sample; one layer row serves all
slots, and a factor highlight applies in every slot. Layouts: Gallery, Focus, Dual-Focus. The **Sample** drawer
compares two groups of samples (chi-square on pooled counts and/or DESeq2 on per-sample pseudobulk; BH FDR or
Sidak FWER; Gene, Factor or Conditional) with a table and a volcano. Read such a comparison for anatomy first:
groups that differ in which regions the sections cover differ in those regions' genes. Headless: `cartoagent de
samples`, `cartoagent da` (`skills/compare-conditions/SKILL.md`).

## Troubleshooting (from the manual)

- Catalog lists empty: the network blocks `extensions.duckdb.org`.
- Factor highlight, hover and Inspect greyed out: the factor layer is in RASTER mode; switch to HEX.
- ROI gene table looks like noise: it is sorted by fold change; sort by Log10P.
- Slow map: RASTER for whole sections, HEX or RAW_PIXEL zoomed in; load ROI data by the current level.
- Dark bands across a Seq-Scope section: gaps between sequencing tiles, not a display fault.
