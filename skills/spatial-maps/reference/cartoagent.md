# Spatial maps: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the script of `lite.md` by yourself: inside a Runbook it
would leave results with no Record. Use it only when the user asks for that.

`cartoagent draw factors` and `cartoagent draw genes` draw with the same pixel grid, outline, scale bar and punkst
commands as the lite script (the same Dataset, box, `--pad` and `--scale` give the same image), and add what
cartoagent has: the Dataset may be an Alias of the Runbook, the molecules are cached, a local Run directory can be
the source, every run leaves a Record, and many more kinds of map are drawn. In `SKILL.md`, "the box" is `--bbox`
here and "the micrometres per pixel" is `--scale`.

**What only cartoagent draws today** (the lite script will gain them in this order): a whole Sample from its
molecules, the majority
label per pixel (`--pixel-mode majority`) and `--mask-roi`; orientation (`--orient yup`, `--rotate-deg`);
molecule maps (`draw molecules`); image rasters (`draw raster`); panels (`plot panel`); hexagons and cells (`draw
hex`, `draw cells`). The interactive map stays here.

**Views across Samples, and a whole section** (`SKILL.md`, section 7). One window per Sample is `roi detect --shape
window --size W,H -s <sample>` (per Sample; hosts, genes scored on molecules, several windows, windows inside an
ROI and Parameter files are cartoagent's), then `draw ...` of each window at one `--scale`, then `plot panel
--same-scale` for the grid; the whole section is `draw raster` or `draw hex` of the Sample, and `plot panel
--overview` marks the fields on it.
Lite's `sample_views.py` ([lite.md](lite.md), section 5) does the plain version in one run and writes no Record:
its `windows` picks one window per Sample from the hexagons with the same sums and the same pick rule
(`box_sum`, `pick_windows`, which `roi detect --shape window` now takes from lite), and its `overview` reads the
Catalog's ready-made factor picture. Its window is a block of whole grid cells with the mean over all hexagons;
`roi detect` adds hosts, the gene score and the Record. Use the commands inside a Runbook; use the script only when
the user asks for the quick view.

**Scope in full.** Draw pixel-aligned spatial maps of a Dataset with cartoagent: factors, segmentation clusters,
external labels, genes, cell or square polygons, hexagons, jittered molecules and raster PMTiles (DAPI, H&E, model
rasters; `raster show` / `raster crop`), for an ROI, a box or the whole Sample. Covers frame and scale,
highlighting labels, matched colours across layers (`colors match`), colour tables, orientation (`--orient yup`),
panels with legends (`plot panel`), locators (`--overview`), hexagon heatmaps (`draw hex --heat`), one scale for a
grid (`--same-scale`), image registration (`raster register`), a second Sample in the first one's frame (`draw
--rigid`), and the interactive map of a notebook. Use for "show me a map of X", "draw factor / gene / cell type X",
"where is X on the tissue", "highlight", "same colours in both maps", "DAPI", "H&E", "cell boundaries", "heatmap of
factor K", "locator", "rotate the map", "make a panel", "is the image aligned", "serial section", "interactive
map", "pan and zoom".

Every `draw` image of one frame (same `-r`/`--bbox`, `--pad`, `--scale`) has the same size and bounds, so maps of
different layers and tools overlay pixel for pixel. Each writes `<out>[.<roi>].<what>.png`, a `<png>.json`
sidecar (µm → pixel), `<out>.<what>.legend.tsv` and provenance. A `--bbox` whose edges are not multiples of
`--scale` is widened outward to them, so that maps of other boxes share one pixel grid: the log then gives the
frame drawn, and the sidecar keeps the box as given (`bbox_given`). A box with edges on multiples of `--scale` is
drawn exactly. Colours, orientation, rasters and panels in
detail: [cartoagent/maps.md](cartoagent/maps.md).

## What to draw

| Want | Command | Image |
|---|---|---|
| factors / clusters / external labels per pixel | `draw factors -l <layer>[,<layer>]` | `<out>.<layer>.png` |
| genes, one colour each (≤ 3–4) | `draw genes -g G1,G2 [--density-background --background-max 0.25]` | `<out>.genes.png` |
| cell (or square-bin) polygons by cluster | `draw cells --cell-model <cm> [--edges '#000000'] [--grow 0.25]` | `<out>.<cm>-cells.png` |
| hexagon (training unit) view | `draw hex -m <model> [--soft]` | `<out>.<model>-hex.png` |
| one factor's hexagon posterior, Samples on one scale | `draw hex -m <model> --heat K [--sample all] [--vmax auto]` | `<out>[.<sample>].<model>-hex-heat-K.png` + `.colorbar.png`, `.caption.md` |
| DAPI / H&E / model raster in the frame | `draw raster --raster dapi[,<name>]` | `<out>.<name>-raster.png` |
| binned-platform molecules, jittered (Visium HD: skill `visium-hd`) | `draw molecules -l <layer> [--jitter 0.8]` | `<out>.<layer>-molecules.png` |
| whole Sample with ROIs and a few factors | `roi show -k <K,K> [-r <roi>]` (skill `define-regions`) | `<out>.overview.png` |
| native-resolution raster crop | `raster crop --raster dapi,<model>` | `<out>.<raster>.png` |
| is the DAPI / H&E on the transcripts? | `raster register <ds> --raster dapi -r <roi>` | `<out>.register.tsv/.json`, `.overlay.png` |
| the moving Sample in a fixed Sample's frame | `draw <kind> ... --rigid <align>.rigid.json --bbox <fixed box>` | as the kind |
| whole section above the zoom panels (locator) | `plot panel <zoom>.png .. --overview <whole>.png` | `<out>.panel.png` |
| several layers in one picture (DAPI, H&E, factors, hexagons, genes, cells, ROI) | `draw overlay --layer <bottom> --layer ...` (below) | `<out>.overlay.figure.png` + `.caption.md` |
| the view of a Bookmark as a picture | `draw overlay --from <settings>.yaml` or `--from <file>.json` (below) | as above, y up |

```bash
cartoagent draw factors -d <ds> -s <sample> -m <model> --cell-model <cm> -r <roi>.geojson --pad 40 --outline \
    -l <model>,<cm>-cell -o <runbook>/common/<NN>-<what>/cache/maps/<roi>
cartoagent draw genes  -d <ds> -s <sample> -r <roi>.geojson --pad 40 --scale 2 -g <G1,G2> --density-background -o ...
cartoagent raster show -d <ds> -s <sample>                       # rasters, kind, zooms, µm/px, bounds
cartoagent draw raster -d <ds> -s <sample> -r <roi>.geojson --pad 40 --scale 0.25 --raster dapi -o ...
```

## Several layers in one picture

`cartoagent draw overlay` draws the stacks of `SKILL.md` section 6 with lite's code: the same Dataset, box, scale and
layers give the same picture as the lite script. It adds the usual cartoagent parts: `-d` takes an Alias, a
CartoStore id or an address, `-s` picks the Sample, punkst is found as for every other command (never downloaded),
the molecules are cached, and a Record (`<out>.overlay.provenance.json`) names the layers and every chosen value.

`--layer` is given once per layer, bottom first; the settings of a layer follow it after commas (`reference/lite.md`,
section 4, has the table). The region is `-r <roi>.geojson` (one picture per ROI, `--pad` 40 by default, the outline
on top) or `--bbox X0 Y0 X1 Y1` (one picture). The six usual stacks:

```bash
cartoagent draw overlay -d <ds> -r <roi>.geojson --layer dapi --layer factors:<model> -o <prefix>
cartoagent draw overlay -d <ds> -r <roi>.geojson --layer dapi --layer genes:<GENE1>+<GENE2> -o <prefix>
cartoagent draw overlay -d <ds> -r <roi>.geojson --layer dapi --layer cells -o <prefix>
cartoagent draw overlay -d <ds> -r <roi>.geojson --layer factors:<model> --layer cells -o <prefix>
cartoagent draw overlay -d <ds> -r <roi>.geojson --layer cells --layer genes:<GENE1>+<GENE2> -o <prefix>
cartoagent draw overlay -d <ds> -r <roi>.geojson --layer dapi --layer cells --layer genes:<GENE1>+<GENE2> -o <prefix>
```

A few factors in focus: `--layer factors:<model>,only=<K>+<K>`. H&E goes first: `--layer hne --layer cells`.
`--auto off` keeps the colours as given and only writes a clash into the caption file. The model's hexagons, each
in the colour of its top factor: `--layer hexagons:<model>` (no punkst; the Catalog's `hex` file, else
`hex_coarse`). Cells filled by cluster: `--layer cells,fill=cluster` (`only=`, `outline=on`).

**The view of a Bookmark.** `--from <settings>.yaml` or `--from <file>.json` draws what CartoScope shows for it: its
Dataset, its layers in order with their colours, names and hidden factors, its ROIs on top, and the area its view
shows in a window of `--width` by `--height` screen pixels (default 1600 by 1000; a Bookmark does not hold the window size). The
picture has y up, as in CartoScope. Leave out `-d`: the Dataset is the Bookmark's, and a `-d` that names another
Dataset exits 4. ROI files of a settings file are read relative to the settings file. `--layer` adds layers on top,
`--bbox` draws another area. A wide view (more than 2 µm per screen pixel) leaves gene layers out; a smaller `--bbox`
or `--layer genes:<gene>` draws them. The caption file lists what the picture does not show as the Bookmark has it; the
Record names the file and its sha256.

```bash
cartoagent draw overlay --from <runbook>/common/<NN>-<what>/<name>.bookmark.yaml -o <prefix>
cartoagent draw overlay --from <file>.bookmark.json --width 1920 --height 1080 --layer cells -o <prefix>
```

- **Files:** `<prefix>[.<roi>].overlay.figure.png` (the picture, its legend and a scale bar; no caption text),
  `.overlay.caption.md` (the caption: read it and give it with the figure), `.overlay.png` (the stack alone) with
  its `.json`, `.overlay.legend.tsv`, and the Record `<prefix>.overlay.provenance.json`.
- **In a Runbook** the files go where the other maps go: `-o <runbook>/common/<NN>-<what>/cache/maps/<name>` while
  exploring, and the `results/` of that unit when a notebook step makes it.
- Factor names are the Catalog's (`--names` and the Runbook's Names tables are not applied here); the caption file
  says when they are draft names. The Catalog address of a Dataset in another bucket than S3 is not read.

## Frame and scale

- Frame: `-r <roi>` (one image per ROI; a FeatureCollection gives one per feature), `--bbox X0 Y0 X1 Y1`
  (one frame in CartoScope coordinates; ROIs only outlined), or neither (whole Sample).
- `--scale` µm/px: leave it out for factor and cell maps (auto from molecule density, logged; 1 for Xenium).
  Genes ~2× coarser, DAPI finer (0.25; native zoom is listed by `raster show`), mm-scale regions 2–5. A whole
  Sample at 1 µm/px is unreadable: use `roi show` or `--scale 4`, crop with `--bbox` for detail.
- **For print, choose the scale from the size on the page.** A map shown W mm wide at D dpi has W / 25.4 x D
  pixels across; with a field F µm wide it needs F / (W / 25.4 x D) µm/px or finer (a 2 mm field at 85 mm and
  600 dpi: about 1 µm/px; a 500 µm field: 0.25 µm/px). A coarser map is enlarged on the page and shows its pixels.
- **Scale-bar label in print:** `--scalebar UM` alone sizes its label from the image (shorter side / 22 pixels),
  which is under 5 pt on a map printed 35 mm wide. For a figure give the size on the page:
  `--scalebar UM --scalebar-pt 7 --print-width-mm <width of this image on the page>`.
- **Turning by an odd angle** (`--rotate-deg` that is not a multiple of 90) gives stair-stepped edges between
  colours; add `--rotate-smooth 2` (or 3) for a figure. Each pixel then blends its neighbours, so do not read
  labels from such an image.
- **Crop in µm, not in pixels:** draw the window with `--bbox X0 Y0 X1 Y1` (or an ROI) rather than cutting a
  drawn image by pixel positions, which move when `--scale` changes. For the same reason give the fill radius
  of a sparse map in tissue µm (`--fill-empty-um`), not in pixels (`--fill-empty`).
- **Cost.** A per-pixel map of a whole Sample streams every molecule once (tens of seconds to minutes from a
  remote Catalog; cached afterwards, and shared with every later command on the same frame). For whole sections
  prefer `draw hex` or `draw raster`, which read pre-built tiles; draw fields per pixel. `--refresh` re-extracts.
  A model raster (`draw raster --raster <model>`) is a finished picture in the Catalog's own colours: it takes
  seconds, but it has no `--colors`, so a whole-Sample map in a figure's colour table is still `draw factors`.
- Maps are drawn y down (row 0 = ymin); CartoScope shows y up. Use `--orient yup` to match CartoScope, the same
  `--orient` for every image of a figure, and ask the user which view their figure uses.
- **Expansion assays** (`info` shows `expansion Ex`): `--bbox`, `--pad`, `--scale` and ROIs stay in Catalog
  units, as CartoScope shows them. `--scalebar UM` is in tissue µm (the bar spans UM x E Catalog units) and is
  labelled "expansion-corrected (Ex)"; the result reports tissue µm/px. `plot panel` sizes every panel by tissue µm,
  so an expansion map and an ordinary one share one scale bar (it warns that the factors differ). Say
  "expansion-corrected" in the caption.

## Highlight and colour (decisions to agree with the user)

- **How a pixel gets its colour** (`draw factors --pixel-mode`): by default, and also with `--top-only`, each
  molecule is coloured and the colours of a pixel are averaged, so a pixel with molecules of two labels shows a
  blend that belongs to neither (`--top-only` is not the majority label of the pixel). `--pixel-mode majority`
  gives every pixel its most frequent top label (ties: the higher summed probability) in exactly that label's
  colour; `--island-smooth N` does the same count and then removes isolated pixels. Say which rule a map uses in
  the caption ("posterior-blended", "top label, averaged", "majority label per pixel").
- **A few labels:** `--channels K,K --colors "#hex,#hex" --others "#404040"` (black then means no label only).
  With `--channels` alone the other labels are dropped first, so a highlighted label is drawn wherever it has a
  molecule. For a panel that shows only the pixels the label owns in the full map, add `--others-as-background`
  (every label competes, the losers stay black) or `--pixel-mode majority --others "#404040"` (the losers muted),
  and draw the full map with `--pixel-mode majority` too.
- **Rare labels on a whole-section map** (`draw factors --pixel-mode majority --grow K,K:UM`): at a coarse scale a
  rare label seldom wins a pixel, so it vanishes. `--grow` turns every pixel holding at least `--grow-min N`
  (default 1) of its molecules, whoever wins the pixel, into a round dot UM tissue µm larger on every side, painted
  on top in the label's colour, rarest last (`--grow-order K,K` to choose). The dots are NOT to scale: the Record,
  the image's `.json` file, the legend table and the log say so, and the caption must say "enlarged by UM µm for
  visibility". A dot is about 2 × UM across: for dots about 0.3 mm across on paper, UM ≈ 0.15 × (µm of tissue
  per mm of the printed map); look at the map at its printed size before choosing. Use it for overviews only,
  never for a figure that compares sizes or areas.
- **Only one region** (`--mask-roi <roi>.geojson`, any `draw` kind): everything outside the polygon is
  background; no `extract -r` first. Give several masked panels the same `--bbox` and they share one frame; the
  mask follows `--orient` / `--rotate-deg`. Without `--bbox` and `-r` the frame is the polygon's box + `--pad`.
- **Same biology, same colour across layers:** whole-Sample `crosstab --a <model> --b <cm>-cell --no-pvalue`,
  then `colors match <ct>.crosstab.tsv -d <ds> -s <sample> -o <colors/x>`, then
  `draw factors ... --colors <cm>-cell:<colors/x>.colors.tsv`. Check the `how` column (matched / shade / new):
  two clusters sharing a shade can hide the split a figure is about; fix with a hand TSV layered on top.
- **Hand palette:** `colors export -l <layer>` writes `K name hex`; edit and pass `--colors <layer>:<tsv>`.
- One colour table per figure; pass the draw `legend.tsv` to `plot panel --legend <layer>:<tsv>[:K,K]`.
- **Colours of a saved CartoScope view:** `roi from-bookmark` (skill `define-regions`) writes
  `<out>.<layer>.colors.tsv`; pass it as `--colors LAYER:TSV` to reproduce the Bookmark's colours.

## Locators, heatmaps and basemaps

- **Every magnified view gets a locator.** Draw the whole Sample at a coarse scale (`draw raster --raster dapi
  --scale 5`, `draw molecules --density --scale 5`, or `draw factors --channels <the view's K> --others <muted>`),
  then `plot panel <zoom PNGs> --overview <whole>.png`: a white box marks the field (from the zoom sidecars, or
  `--overview-box <roi>.geojson`) and dashed lines lead to the panel row. Draw the overview with the same
  `--orient` as the zooms.
- **Hexagon locators:** a hexagon map of the whole Sample (`draw hex -m <model> --scale 5`, or `--heat K` for one
  factor; no `-r`) writes the same `<png>.json` sidecar, so it works as the `--overview` image. Hexagons stay solid
  at a coarse scale where a per-pixel map turns sparse. Each pixel takes the nearest hexagon centre within
  `--radius` (default: the hexagon side read from the model id), so keep `--scale` well below the hexagon size or
  the hexagons merge into blocks. For a Multi-sample dataset draw the overview of the zooms' own Sample (`-s`).
- **Context colour:** in a highlight map only the labels the figure is about get full colours; every other label
  is one muted dark colour (`--others`), clearly separable from the black background but far dimmer. Agree it with
  the user; never use the all-factor colours for a locator. Too bright a context colour outshines the story; one as
  dark as the background cannot be told apart from it: look at both before choosing.
- **Under the view, the image:** when the Catalog has DAPI (or H&E), draw the same field with `draw raster` in the
  same frame (same `-r`/`--bbox`, `--pad`, `--orient`) and place it beside the factor view, or stack both in one
  picture with `draw overlay`.
- **A density basemap is not a stain.** The `sge` basemap and `draw molecules --density` show transcript density:
  they outline tissue, lumens and crypts but are not DAPI or H&E. Say so in the caption. When the Catalog has no
  H&E, say so instead of implying one.
- **Before overlaying factors on DAPI or H&E,** check that the raster sits on the transcripts: `raster register
  <ds> --raster dapi -r <roi> -o <out>`. It warns when the median offset exceeds 2 µm; report the offset (dx, dy)
  and do not read map details at that scale against the image.
- **One factor as a heatmap (hexagons):** `draw hex --heat K --sample all` draws every Sample at one µm/px with
  one shared top of the colour ramp (`--vmax auto`: the largest per-Sample 99th percentile, rounded up to 0.05),
  every hexagon opaque. CartoScope's own heatmap fades hexagons led by another factor; this one does not, and the
  caption it writes says so. Pass the same `--vmax V` to separate runs that must compare, and state V.
- **Hexagons or pixels:** for a whole-section view, hexagons (`draw hex`) read better than per-pixel maps, which
  turn sparse below about 2 µm/px; use pixels for fields.
- **Grids at one magnification:** `plot panel <whole-Sample PNGs> --same-scale --ncol N` lays the images out by
  their µm/px (exit 4 for an image without a sidecar), with a scale bar on every row.
- **Print size:** for a panel at its printed width (`plot panel --print-width-mm`, `--text-pt`, `--letters top`,
  `--absent-note`) and the figures manifest, see skill `display-items`.

## Names in legends and captions

- A legend shows, per label: the `--names LAYER:TSV` Names table if given, else the Runbook's Names table
  (approved rows), else the Catalog's name, which is usually AI-generated (DRAFT). `info --factors` shows which
  source each name comes from.
- Draft rows of a Names table apply only with `--draft-names` (on `draw`, `roi show`, `plot`). A figure made with
  it must say "draft names" in its caption; the provenance records it. Never approve a name to tidy a legend:
  `names approve` only on the user's word.
- With no approved names, either show K only (`plot panel --label-mode K`) or write "AI names (DRAFT)" in the
  caption.
- Draw and plot every image of one figure with the same names, as with colours: pass the same `--names` and
  `--draft-names` to every call.

## The interactive map

A view can also be shown live, with pan and zoom, in a notebook cell. It is for looking only: the static image
is the result that is checked, kept and shown in a report, and nothing may be computed from the map. Offer it
when the user works in JupyterLab and wants to look around a field; do not use it in place of a `draw` image.

```python
from cartoagent import viewer

desc = viewer.describe("<alias>", bbox=[xmin, ymin, xmax, ymax], scale=0.5, layers=["dapi", "cells"],
                       outlines=["../../common/<NN>-<what>/results/<rois>.geojson"])
nb.draw(desc, out="cache/maps/<name>")     # the static images of the same description, as draw steps
viewer.show_map(desc)                      # the map; prints one line and makes no file
```

- **One description, two drawings.** `viewer.describe` takes the same frame, scale and orientation as the `draw`
  commands (`bbox`, or `roi="<file>", pad=25`; `orient`, `rotate_deg`). `nb.draw` runs the matching `draw
  raster` and `draw cells` commands; the map shows the same frame at the same µm per pixel.
- **Layers today:** image layers by name (`"dapi"`, an H&E raster), cell outlines and fills (`"cells"`,
  `"cells:<cell model>"`), and ROI outlines. **Not built yet:** maps coloured by label (factors, hexagons) and
  molecules or genes on the map; draw those with `draw factors`, `draw hex`, `draw genes`, `draw molecules`.
- **JupyterLab only.** In a run from the command line, in a plain Python session or without the extra, one line
  says why there is no map and the static image is still made. A run by `cartoagent notebook run` prints only
  the fixed line, so the stored notebook does not change.
- **Where the tiles come from.** A Dataset in CartoStore or another public bucket is read by the browser
  directly. Local files with tiles (a local Catalog, a Run directory with its PMTiles) are read through the
  connection JupyterLab already has, so no second port is opened: over an SSH tunnel to a cluster, forwarding
  the one Jupyter port is enough. A Dataset opened as FICTURE2 output only has no tiles: there is no map, only
  the static image.
- **Looking around, then fixing the view.** While exploring, `m = viewer.show_map(desc)` and `m.print_view()`
  prints the current view as `--bbox ...` in µm; copy it into the description. In a notebook that must run
  clean, `viewer.show_map(desc)` stands alone on its line: its value is `None` there.
- **A page to open without JupyterLab:** `viewer.to_html(desc, "results/<name>.map.html", image="<static
  image>.png")` writes one local HTML file with the map and the static image side by side, for a Dataset in a
  public bucket (a layer read from a local file is refused). It is a local file; never upload it.
- **Install:** `pip install 'cartoagent[map]'` and JupyterLab 4.4 or newer (`pip install jupyterlab`) in the
  same environment; running notebooks from the command line needs `'cartoagent[notebook]'`.

## Brightening blended colours

`draw factors` (blend mode) and `draw hex --soft` take `--stretch quantile` (with `--stretch-quantile`,
`--stretch-target`, `--gamma`): it only brightens the picture, keeps each hue and leaves black black. It is
refused on maps drawn in exact label colours. The Record and the sidecar say it was used; say so in the figure
legend ("brightness stretched; display only").

## Look before reporting

Open every image and look at it. Check: the structure is in frame and the outline is where expected; colours are distinct and
match the legend; density is legible (else change `--scale`); black areas are understood; the same biology has
the same colour in every panel; a magnified view has its locator. Describe each image in one line with its path,
what its basemap is (DAPI, H&E, transcript density) and whether its names are draft.

## Pitfalls

- Several models and no `-l`/`-m`: exit 3 lists layers; ask which one.
- `draw cells` needs `cells_pmtiles` in `info` assets; at 0.5 µm/px use `--grow 0.25` against hairline gaps.
- Frames align only within one Sample; draw each Sample with its own `-s`. Two Samples of one tissue (serial
  sections, two platforms) overlay only through a Rigid alignment: `align search`, checked with the user, then
  `draw <kind> --rigid` (reference: "Two sections of one block").
- `--scalebar` only on standalone images; `plot panel` draws its own scale bar (and none on an image that
  already carries one). A panel title that holds a comma: give `--titles` once per image.
- `--rigid`: `--bbox` and `--roi` are in the FIXED Sample's µm. Draw the fixed Sample with the same box and scale
  and the two images overlay pixel for pixel (translation rounded to whole pixels; the rigid scale is never applied).
- `plot panel --overview` needs the overview's sidecar: draw the overview with cartoagent, not from a local TIFF.
