# Visium HD / SpaceRanger Datasets: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook they
would leave results with no Record. Use them only when the user asks for that.

The clusters of square bins and SpaceRanger cells reach the records by position with the same code as the lite
scripts (cartoagent-lite's `position_labels.py`: the point-in-square and point-in-polygon tests and the one look-up
per position): for the same regions and layers, `composition`, `crosstab`, `sankey` and `draw molecules` give the
same numbers as lite's `composition.py` and `crosstab.py`, except where the outlines differ by their reading
(cartoagent reads them with pmpoint, lite in Python: about one position in 20,000 can fall on the other side of a
cell outline). Differences: cartoagent alone draws jittered molecule maps (`draw molecules`), crops and draws the H&E
at native resolution (`raster crop`, `draw raster`) and checks its registration (`raster register`), checks the
molecule file (`info --check-genes-all`), reads a Run directory's second decode (the fic route), writes square
pseudo-cells (`sc mex`), runs on whole Samples and writes a Record. In `SKILL.md`, "the check that the molecule file
keeps every record and label" is `info --check-genes-all` (section *genes_all completeness* below), "maps of jittered
molecules" is `draw molecules`, "the H&E image" is `raster show`, `draw raster` and `raster crop`, and "square
pseudo-cells" is `sc mex`.

**Scope in full.** Work with Visium HD / SpaceRanger Datasets imported by cartloader, with cartoagent. Covers what
a molecule record is (one gene in one 2 µm bin, with a UMI count, at the bin centre), SpaceRanger square-bin models
(8 and 16 µm) and SpaceRanger cells as `-cell` layers attached by position, the H&E raster (zooms and µm per pixel,
`raster show`, `draw raster`, `raster crop`), jittered molecule maps (`draw molecules --jitter`), pixel-mode vs
single-molecule decodes of one fit when the Catalog or a local Run directory holds both, the top-3 coverage
truncation of single-molecule decodes, genes_all completeness (`info --check-genes-all`; on a Run directory the fic
route), and square pseudo-cells for single-cell work (`sc mex`). Use for "Visium HD", "SpaceRanger", "2 µm bins",
"square bins", "sq008 / sq016", "H&E", "jitter", "bin-sized blocks in the map", "pixel mode vs single-molecule
mode", "FICTURE1 vs FICTURE2 mode", "why is coverage below 1".

Load skill `cartoagent` first. Maps in general: skill `spatial-maps`; layer comparisons: skill
`compare-annotations`. `<out>` = `<runbook>/common/<NN>-<what>/cache/<topic>/<prefix>` while
exploring, written out literally; a notebook's `results/` once something reads the file, and
`<runbook>/results/<topic>/<prefix>` in a Runbook of the earlier layout (one with `run.sh`). The rule: skill
`cartoagent`, *Where outputs go*.

## What a record is

- Visium HD captures RNA on a grid of 2 µm bins. cartloader writes one row per (bin, gene) at the **bin centre**,
  with a `count` (the UMI count, mostly 1). A row is a *record*, not a molecule. Every cartoagent statistic
  weights by `count`, so masses, fractions and `total_count` are UMI counts; `n_molecules` columns count records.
- In most Datasets all records of a bin share one (x, y): tens of records sit on each position, on a 2 µm lattice
  that is slightly rotated in µm space. Some Datasets were imported with each record moved inside its bin (SKILL.md,
  section 1): there the points below are milder.
- Consequences:
  - **Maps.** `draw factors` at 0.5 µm/px paints one dot per bin and blends the labels of the bin's records. Use
    `draw molecules` (below), `draw factors --scale 2`, or polygon maps (`draw cells`).
  - **Decodes.** A single-molecule decode gives each record its own top-3 posterior, so one bin can hold several
    K1 labels; a pixel-mode decode gives about one label per bin (below).
  - **Size.** A Tissue section holds hundreds of millions of records. Work on regions (`-r`, `--bbox`), not whole
    Samples, for anything per molecule; whole-Sample runs on a remote Catalog need `--allow-remote-whole` where a
    command offers it.

## SpaceRanger squares and cells as layers

`cartoagent info -d <ds>` lists the models and their families:
- **Square-bin models** (family `square`, ids such as `spaceranger-sq008`, `spaceranger-sq016`): SpaceRanger
  graph-based clusters of 8 µm or 16 µm square bins. Read them as cell types mixed at bin boundaries.
- **The SpaceRanger cell model** (family `cell`): SpaceRanger's H&E-based segmentation and its graph-based
  clusters. Usually only a `<cm>-cell` layer; no per-pixel decode of its cluster profiles.
- Each gives a layer `<id>-cell`. Visium HD records carry no cell id, so cartoagent attaches the label **by
  position**: each bin position takes the cluster of the square (point in square, nearest centre) or cell polygon
  (point in polygon) that holds it. Positions outside every polygon, or in one without a cluster (off-tissue
  squares), are missing (K -1), never a label. The join statistics are in the provenance (`joins`).
- **Coverage:** squares cover nearly all tissue; cells less (bins between cells; often 90-97% of the count).
  Report it next to every fraction.
- Cluster numbers are the Catalog's (cartloader numbers them from 0), not SpaceRanger's "Cluster N" labels; check
  them with `info --factors <id>-cell`. In a Multi-sample dataset a SpaceRanger model is fitted per Sample:
  cluster K of one Sample is not cluster K of another, so never pool them. Names are DRAFT.
- They work wherever a layer does (`extract -l`, `composition`, `crosstab`, `sankey`, `draw factors`,
  `draw molecules`), but not in `de region`, which needs a pixel-level decode.

```bash
cartoagent draw cells -d <ds> -s <sample> --bbox <X0> <Y0> <X1> <Y1> --scale 0.5 --cell-model <sq> -o <out>.squares
cartoagent draw cells -d <ds> -s <sample> --bbox <X0> <Y0> <X1> <Y1> --scale 0.5 --cell-model <cm> --grow 0.25 -o <out>.cells
cartoagent composition -d <ds> -s <sample> -m <model> -r <roi>.geojson -l <model>,<cm>-cell,<sq>-cell -o <out>
```
- `--grow 0.25` (display only) closes the hairline gaps between SpaceRanger's staircase cell outlines at
  0.5 µm/px. On whole-Sample square maps `--unlabeled none` hides the off-tissue squares.
- Very small boxes (a few µm) can come back without polygons: use boxes of tens of µm or more.
- `composition --seg-metrics` reports cells as NA here (no cell ids in the records); a record is "in a cell" when
  the cell layer labels it.

## H&E raster

- The H&E is a basemap raster (`hne`; `info` lists the rasters). cartloader stores µm as EPSG:3857 metres with
  origin 0, so tiles map to µm directly: µm/px at zoom z = 2R / 2^z / tile_px (R = 20037508.34).
  `raster show` prints the zoom range, tile size, µm/px per zoom and the bounds in µm:
  ```bash
  cartoagent raster show -d <ds> -s <sample> --raster hne
  ```
  The top zoom can be upsampled from the scan: compare its µm/px with the scan's native µm/px (about 0.27 for
  SpaceRanger images); the zoom below is about native.
- Draw it in the shared frame, so it lines up pixel for pixel with factor, cell and molecule maps of the same
  `-r`/`--bbox`, `--pad` and `--scale`; crop at native resolution with `raster crop`:
  ```bash
  cartoagent draw raster -d <ds> -s <sample> --bbox <X0> <Y0> <X1> <Y1> --scale 0.5 --raster hne -o <out>
  cartoagent raster crop -d <ds> -s <sample> --bbox <X0>,<Y0>,<X1>,<Y1> --raster hne -o <out>
  ```
  `draw raster` takes the coarsest zoom whose µm/px is ≤ `--scale` (lanczos resampling); missing tiles at the slide
  edge take `--background` (white for H&E). Look at the crop: tissue sharp, no seams.
- Before reading map details against the H&E, check the registration: `raster register -d <ds> -s <sample>
  --raster hne -r <roi>.geojson -o <out>.reg` (skill `spatial-maps`).

## Jittered molecule maps

`draw molecules` spreads each record's UMIs as points with a uniform offset in [-J, +J) µm around the bin centre
(`--jitter`, default 0.8 for 2 µm bins), then gives each pixel the majority label of its points (no colour
blending). All maps of one call share the same points, so layers differ only in their labels.
```bash
cartoagent draw molecules -d <ds> -s <sample> -m <model> --bbox <X0> <Y0> <X1> <Y1> --scale 0.5 \
    -l <model>,<cm>-cell,<sq>-cell -g <G1,G2> --density -o <out>
```
- The jitter is a display device: write "molecules jittered ±0.8 µm around their bin centre" in the caption.
  With J = 0.8 a bin covers 1.6 µm, so faint grid lines can show at 0.5 µm/px; `--jitter 1.0` or
  `--fill-empty 1` softens them (agree it with the user). `--no-expand` draws one point per record instead of
  one per UMI.
- The jitter is a deterministic hash of (x, y, gene, occurrence, `--seed`), so a rerun over the same frame gives
  the same points. Keep `--seed` and `--jitter` the same for maps that must align.
- Memory grows with records × layers (several GB for a region of a few mm): draw regions, not whole Samples.

## Pixel-mode vs single-molecule decodes

One fitted model can be decoded two ways by punkst `pixel-decode`:
- **single-molecule mode** (FICTURE2): each record gets its own top-3 posterior. Soft: on 2 µm bins with a large
  K, P1 is often about 0.5 and one bin holds several K1 labels.
- **pixel mode** (FICTURE1 mode): posteriors per pixel on a fixed grid (for example 0.5 µm); each record takes
  the label of the pixel that holds it. On 2 µm bins this is close to one hard label per bin.

Compare them **only when the Dataset holds both** for the same Sample: two model ids in `info`, each with its own
decode layer, or, on a local Run directory, one Model whose FICTURE2 output holds two decodes (the one the Catalog names is the Model's Layer, the
other is the Layer `<m>-<decode>`, listed in `capabilities.local_only_layers` of `cartoagent --json info`; it is read on the fic
route only, so these commands run with the default `--source auto` or `--source fic`). Check first that they are
decodes of one fit: same K, and `compare-models --a <m1> --b <m2>` gives a near-perfect one-to-one match. Then:
```bash
cartoagent composition -d <ds> -s <sample> -r <roi>.geojson -l <m1>,<m2> -o <out>
cartoagent crosstab -d <ds> -s <sample> -r <roi>.geojson --a <m1> --b <m2> --no-pvalue -o <out>.soft
cartoagent crosstab -d <ds> -s <sample> -r <roi>.geojson --a <m1> --b <m2> --hard --no-pvalue -o <out>.hard
cartoagent sankey -d <ds> -s <sample> -r <roi>.geojson -l <m2>,<m1> --titles 'Pixel mode,Single-molecule mode' -o <out>
cartoagent draw molecules -d <ds> -s <sample> -r <roi>.geojson -l <m1>,<m2> -o <out>
```
- Agreement = the crosstab diagonal (K_a = K_b) over the total. Soft and `--hard` diagonals differ: say which.
  Partial K1 agreement is expected at large K; read the off-diagonal pairs (neighbouring factors trading mass)
  before calling it disagreement. `compare-annotations/reference/cartoagent/resolution_summary.py` lists, per label, how its
  mass splits over the other decode.
- Compare fractions (of the labelled mass), not masses.
- When the other mode exists only as a separate Dataset, its records are not in this Catalog's molecule table:
  there is no per-molecule crosstab. Tell the user, and offer composition on the same ROI file in each Dataset
  (only if `info` shows the same bounds, i.e. the same SpaceRanger run). cartoagent does not attach decodes from
  outside the Catalog or the Run directory.
- A pixel-mode decode read on the fic route labels the records on pixel edges that the Catalog's PMTiles lose, so
  its coverage and shares differ slightly from `--source pmtiles`. Read both decodes on one route, and say which.

## Coverage and top-3 truncation

`coverage` is the top-3 posterior mass over the total count. A single-molecule decode with many factors spreads
posterior beyond the top 3, so its coverage is below 1 (around 0.9 at K ≈ 200) **by top-3 truncation**, not
because records are unlabelled: nearly every record has a K1. Pixel mode is about 1. Say this next to every
coverage you report for a single-molecule decode; `--hard` compositions count every record that has a K1, so
their coverage shows the truly unlabelled share.

## genes_all completeness

Commands that read every record use the Catalog's `genes_all.pmtiles`. On dense Visium HD Catalogs it can keep
fewer records than the per-gene `genes_bin<N>.pmtiles`, or lose a decode column for whole tiles. Check once per
Dataset, before trusting counts:
```bash
cartoagent info -d <ds> -s <sample> --check-genes-all
```
It reports the share of records genes_all keeps and, per decode, the share of records with a label. Below 95%
commands warn; below 50% commands that read genes_all exit 4. Report the share with any count or coverage. Pass
`--box x0,x1,y0,y1` to check a box in the region you analyse. On a local Run directory (`access.mode` `local-run`
or `local-fic`) the fic route reads the FICTURE2 output instead, which keeps every record and label: run the
molecule commands with `--source fic` (the default `auto` does where the files exist) and report the route.

## Single-cell views: square pseudo-cells

Visium HD records have no cell id, so `sc mex` sums them into B × B µm square pseudo-cells (default 8 µm,
SpaceRanger's bin size; `--bin-um` to change), not into SpaceRanger cells:
```bash
cartoagent sc mex -d <ds> --samples <sample> -r <roi>.geojson -l <model> --bin-um 8 -o <out>.mex
```
- A pseudo-cell is a square of tissue, not a cell: it mixes the cells it overlaps. Say "8 µm square pseudo-cells"
  wherever the MEX is used, and do not call per-square tests cell-type DE without that caveat (the Wilcoxon
  methods of `de cells` treat units as independent; the Sample is the replicate).
- `cell_factors.tsv.gz` (with `-l`) gives each pseudo-cell's K1 counts per factor: a quick per-square
  composition.

## Check

- Open every image and look at it. Molecule maps: structures visible, no bin-sized blocks (jitter on), grey only where points are
  unlabelled. H&E: sharp, white background, aligned with the molecule map of the same frame.
- Report coverage for every layer, with the truncation note for single-molecule decodes and the genes_all share.
- Sankey and map titles show layer ids: pass `--titles` (Sankey) or label panels for figures.
