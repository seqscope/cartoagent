# Gradient profiles: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook they
would leave results with no Record. Use them only when the user asks for that.

`cartoagent profile axis`, `profile axis-options`, `profile axis-pick` and the table helpers of `plot profile`
compute with the same code as the lite scripts (`axis_profile.py`, `axis_trace.py`): for the same axis, window and
layers the tables hold the same rows and numbers, and the band and zone outlines are the same. Differences: cartoagent
cuts the band and zones to the `-r` ROIs (shapely), runs `axis-options` on several Tissue sections (`--sections`), takes
tuned values from a Parameter file, exits 3 with the chain options, and writes a Record; `plot profile` draws its own
figure (label groups, colour tables, Figure specs, the s × d heatmap), where lite draws a plain one. `profile
distance` computes with lite's `distance_profile.py` too: the grid, the structures and their distance fields, the
units, the band profile and the draws of the shuffled null are lite's, and the trend test and the empirical p are
lite's `stat_tests.py`; cartoagent hands in scipy's image steps and sparse counts (the same numbers, faster on a
whole Sample). For the same region, structures, host and values the band table and the `frac` and `dens` columns
are the same rows and numbers as the lite script's. Only cartoagent has: a whole Sample and `-s all`, cells as
units, `--covariate`, the `minor`, `adj`, `excl`, `near`, `clean`, size and factor-stratified estimates, the paired
ring contrast, shape fits, the factor tables, `--per-roi`, `--map-image`, Parameter files (its tuned values have no
default; lite's script has stated defaults) and Records. Lite's script alone takes structures as polygons
(`--structure-file`). `profile edge` computes with lite's `edge_profile.py`; only cartoagent has hexagons and cells
as units, several Samples in one run, Parameter files and Records. `profile band` and `profile meta` are cartoagent's
alone. Which factors lie near which, and
how far apart two factors are, is not a profile: it is punkst's `tile-op --shell-surface`, run through lite's
`shell_surface.py` (skill `characterize-programs`, its `reference/cartoagent.md`). In `SKILL.md`, "the labels along an axis" is `profile
axis` + `plot profile`, "candidate axes" is `profile axis-options` / `axis-pick`, "zones" is `--write-zones`, "a curved
band" is `profile band`, "the distance to structures" is `profile distance` and its meta-analysis `profile meta`, and
"labels across an edge" is `profile edge`.

**Scope in full.** Show how programs, cell types or genes change along a tissue axis or with the distance to a
structure, with cartoagent `profile axis` and `plot profile`: for example from unaffected to affected tissue along
an epithelium, from a lesion core outward, along a villus or a cortex-to-medulla line, across layers (depth from a
surface), or with the distance to islets, glomeruli or follicles (`profile distance`, `profile meta` across Samples
and donors). Covers drawing the axis by hand or from a factor mask (`profile axis-options` / `axis-pick`), band,
mask and bins, lines vs stacked vs an s x depth heatmap, gene curves, curved bands (`profile band`), zones handed
to `markers` and `de region` for punkst tests, and honest reporting.

`profile axis` and `profile band` only **aggregate** (sums, ratios, weighted quantiles of position). Every test of
a difference between positions goes through zone ROIs and punkst (`composition`, `markers`, `de region`; skill
`compare-conditions`). `profile distance` is the exception: it tests gene trends with the distance to a structure
with the quasi-Poisson score test (`poisson_trend_score`, kept in `lite/cartoagent_lite/stat_tests.py` and reached
through `cartoagent/stats.py`), because punkst has no such test. Geometry (sign of d,
caps, corners, zones): [axis-geometry.md](axis-geometry.md); the cartoagent notes on it are at the end of this page.

`<out>` = `<runbook>/common/<NN>-<what>/cache/<topic>/<prefix>` while exploring, written out literally (no shell
variables); a notebook's `results/` once something reads the file, and `<runbook>/results/<topic>/<prefix>` in a
Runbook of the earlier layout (one with `run.sh`). The rule: skill `cartoagent`, *Where outputs go*.

## 1. When a profile is the right display

| Question | Display |
|---|---|
| How does the composition change from A to B along this structure? | `profile axis` + `plot profile` (lines; `--stacked` for shares) |
| Is X layered (basal vs surface), and does the layering change along the structure? | `profile axis --depth-bin` + `plot profile --heatmap LAYER:K` |
| Which genes rise or fall along the axis? | `profile axis -g G,G` + `plot profile <out>.profile.genes.tsv` |
| Layers of a curved band (cornea, epidermis, cortex) seen from a centre | `profile band` + `plot profile <out>.band.depth.tsv` |
| Does a gene in the surrounding tissue change with the distance to many small structures? | `profile distance`, then `profile meta` across Samples; `profile distance --map-image` also writes the structure masks as a plain image with a scale sidecar for `plot panel` (`--orient`, `--map-scale`) |
| How do labels change across an edge, inside and outside (nuclei, a tumour border, a drawn region)? | `profile edge` + `plot profile <out>.edge.tsv` (section 7) |
| Is part A different from part B, and in which genes? | `--write-zones`, then `markers` / `de region` on the zone files (section 5) |
| Two separate regions with no continuous path between them | not a profile: skill `compare-conditions` |

## 2. Draw the axis

**By hand** (a structure you can see):
1. Map the region first (skill `spatial-maps`), with the programs that mark the structure:
   `cartoagent draw factors -d <ds> -s <sample> -m <model> --bbox <X0> <Y0> <X1> <Y1> --channels <K,K> -o <out>.map`.
   Images are y-down (row 0 = ymin). Read µm coordinates through the sidecar `<png>.json` (`px_to_um`), not by
   eye from pixel rows.
2. Place vertices along the structure (its midline, or its basal or surface edge when depth matters) in the
   direction you want `s` to run: start at the reference end (for example the unaffected end). Keep vertices
   further apart than the band half-width and bends gentle, or the band folds (warned).
3. Save the vertices as a GeoJSON LineString in the Runbook and pass `--axis-file`, or pass
   `--axis X0,Y0,X1,Y1,..`. The command writes `<out>.profile.axis.geojson` either way.

**From a factor mask** (a long structure that one or a few factors outline, such as a cartilage, an epithelium or
a vessel):
```bash
cartoagent profile axis-options -d <ds> -s <sample> -m <model> --factors <K,K> --links <L1,L2,L3> --min-points <N> -o <out>.axis
cartoagent profile axis-pick <out>.axis --link <L> --chains <I,J> -o <out>.axis.geojson
```
`axis-options` traces one candidate centre line per piece of the mask at each link distance, lists them in
`<out>.axis.options.tsv`, draws them in `<out>.axis.options.png` and **exits 3**. Show the user that figure and the
options, and let them pick the link and the chains (in axis order). `--links` and `--min-points` have no default:
they are choices per tissue (flags, or `axis_options.*` in a Parameter file). `--sections auto|FILE` traces each
Tissue section apart. `axis-pick` writes the LineString to the `-o` path (pass it to `profile axis --axis-file`) and
a figure beside it; `--reverse` flips the direction of `s`.

**Either way:** run `profile axis` once, then draw `<out>.profile.band.geojson` on the map
(`draw factors ... -r <out>.profile.band.geojson --outline`, or `roi show -r <out>.profile.band.geojson`) and
**look at it** before trusting any curve. Check which side d > 0 is on when the side matters (section 2 of
[axis-geometry.md](axis-geometry.md)): d > 0 is left of the travel direction in the y-up CartoScope view, so right of
it in `draw` images (`draw ... --orient yup` matches CartoScope again).

## 3. Run and draw

```bash
cartoagent profile axis -d <ds> -s <sample> -m <model> --axis-file <axis>.geojson --band 150 \
    -l <model>,<cm>-cell --mask <model>:<K,K> --bin 25 --depth-bin 25 -g <G1,G2> --write-zones 0,<S1>,<S2>,end -o <out>
cartoagent plot profile <out>.profile.tsv -d <ds> -k <model>:<K,K> -k <cm>-cell:<K,K> --smooth 3 --breaks <S1>,<S2>
cartoagent plot profile <out>.profile.tsv -d <ds> -k <model>:<K,K> --stacked
cartoagent plot profile <out>.profile2d.tsv -d <ds> --heatmap <model>:<K>
cartoagent plot profile <out>.profile.genes.tsv --smooth 3
```
- **Window.** `--band B` keeps |d| ≤ B µm (default 100). `--depth-range DMIN,DMAX` keeps a one-sided or offset
  window instead (write `--depth-range=-50,100` when DMIN is negative).
- **Mask.** `--mask LAYER:K,K` keeps molecules whose top label in LAYER is one of K. Report the mask. Zone files
  cannot carry it (section 5).
- **ROIs.** `-r` and `--bbox` keep the molecules inside; the band and zone files are cut to them.
- **Weights.** Posterior-weighted by default (count × P over K1..K3, as `composition`); `--weight top` (or
  `--hard`) counts K1 only.
- **Bins.** Pick `--bin` so a bin holds hundreds of molecules. `plot profile` blanks bins below `--min-count`
  (default 100, a display guard) and `--smooth N` is display only. Put zone breaks on multiples of `--bin`.
- **Which display.** Lines (default) for a few labels you name with `-k`; `--stacked` for the shares of the whole
  compartment; `--heatmap` for one label over s × d (layering); gene curves are per 1000 counts of the bin.
  `--groups <groups>.tsv` draws label groups (skill `compare-annotations`). Keep the colours of the maps
  (`--colors LAYER:TSV`). To change how it looks, use a Figure spec first (`--spec`, `--set`, `--text`).
- Open every image and look at it before reporting it.

## 4. Read and report

- `<out>.profile.tsv`: per bin × layer × K `mass fraction per1k n_molecules coverage` plus `bin_count`. Quote a
  fraction with its bin range and its coverage; missing is never a label.
- `<out>.profile.summary.tsv`: per label `share mean_s s_q10 s_q50 s_q90 peak_mass_s peak_fraction_s`. Descriptive
  positions, not tests.
- Per-zone fractions: sum `mass` over the bins of each zone, or run `composition -r <out>.zones.rois.geojson`
  (zone polygons reproduce the band's molecules up to boundary rounding, without the mask).
- **Honest reporting** as `SKILL.md` says; keep the axis file in the Runbook, with a note above its step saying who
  drew it and how. Names in legends are DRAFT unless approved in the Names table.

## 5. Statistics on zones (punkst)

`--write-zones S0,S1,..` writes `<out>.zones.rois.geojson` (all zones), `<out>.<zoneNN>.geojson` (one zone per file)
and `<out>.zones.tsv`. The ROI files carry the Dataset's Catalog id (`--catalog-id` to change it).
```bash
cartoagent composition -d <ds> -s <sample> -m <model> -r <out>.zones.rois.geojson -l <model>,<cm>-cell -o <out>.zones
cartoagent markers -d <ds> -s <sample> -m <model> -r <out>.zone01.geojson -r <out>.zone03.geojson --compare -l <model> -o <out>.z1z3
cartoagent de region -d <ds> -s <sample> -m <model> -r <out>.zone01.geojson -r <out>.zone03.geojson -l <model> -o <out>.z1z3
```
- `markers` and `de region` take one ROI per `-r`: use the per-zone files, not the collection.
- `de region` tests within each factor; the profile's `--mask` is not applied to zone files.
- Direction: `de region -r A -r B` gives beta > 0 = higher in B (skill `compare-conditions`).

## 6. Distance to structures, and many Samples

```bash
cartoagent profile distance -d <ds> -s <sample> -m <model> --structure-factors <model>:<K,K> --units bins:<UM> \
    --host-factors <model>:<K,K> -g <G1,G2> --bands <0,D1,D2,..> --null shuffle:<N> --params <params>.yaml -o <out>
cartoagent profile meta <out1>.distance.stats.tsv <out2>.distance.stats.tsv --donor-field donor --sample-sheet <sheet>.tsv --params <params>.yaml -o <out>.meta
```
- **Tuned values have no default.** The structure thresholds (`--structure-sigma`, `--structure-min-fraction`,
  `--structure-min-density`, `--structure-min-area`, `--structure-min-count`), `--min-unit-count`,
  `--host-min-fraction`, the covariate thresholds, `--bands`, and `--rim` / `--far` of `profile meta` come from
  flags or a Parameter file (`--params`); the command exits 4 when one is missing. Ask the user, show the values
  the help quotes and where they came from, and keep the Parameter file in the Runbook.
- **Look at the structures first:** `<out>.distance.map.png` shows the structure mask, the host units and the
  distance field.
- **Read the estimates.** `frac` (share of the host molecules) is the main one; `dens` (count per unit) and
  `adj` (covariates and tissue edge partialled out) check it; `near`, `clean`, the factor strata `F<k>` and
  `paired` (inner vs outer ring per structure) show where the trend lives. beta < 0 = lower farther from the
  structures, per doubling of d + 20 µm. With `--null shuffle:N`, `<estimate>_null_sd` > 1 means spatial
  autocorrelation the quasi-Poisson scale misses: prefer `<estimate>_p_perm`.
- **Meta-analysis across Samples and donors.** `profile meta` combines the Samples of a donor (fixed effect),
  then the donors (DerSimonian-Laird random effects with tau2 and I2, BH q over genes). The donor of each Sample
  comes from a Sample sheet (skill `find-datasets`); every table must use one unit kind (bins or cells). Report the
  calibrated (`<estimate>_cal`) result when a null was run.
- `--per-roi` with one ROI per separate tissue field gives pseudo-replicates within a Sample: they pool within
  the donor, they are not extra donors.

`profile band` gives curved bands a relative depth (0 = outer surface, 1 = inner) and an arc position from a centre
(`--center X,Y --theta T0,T1`, band molecules from `--band-mask` or `-r`); its tables have the `profile axis`
layout, so `plot profile` draws them. Draw `<out>.band.roi.geojson` on a map and check the inner and outer
boundaries before reading the depth profile.

## 7. Labels across an edge (`profile edge`)

Around the platform's nuclei (or cells): make the outlines first, with the same regions in both commands.
```bash
cartoagent roi from-cells -d <ds> --boundaries <nucleus boundaries>.parquet --cell-model <cm> -r <rois>.geojson --margin <UM> --one-file -o <out>
cartoagent profile edge -d <ds> --structure-file <out>.rois.geojson -l <model> -r <rois>.geojson --bins=-<IN>:<OUT>:<STEP> \
    --zones in=-<A>:0,rim=<B>:<C> --compare in/rim -o <out>
```
Around a region that cells or programs make (a tumour, a follicle):
```bash
cartoagent profile edge -d <ds> --structure-labels <cm>-cell:<K,K> --params <params>.yaml -l <model> --units hexagons \
    --bins=-<IN>:<OUT>:<STEP> --zones core=-<A>:-<B>,edge=-<B>:<B>,outside=<B>:<C> --compare edge/core --compare outside/core \
    --exclude-labels <model>:<K,K> -o <out>
cartoagent plot profile <out>.edge.tsv -d <ds> -k <model>:<K,K> [--value frac-rel] [--median] -o <out>
cartoagent plot table points <out>.edge.compare.tsv --label K --value log2_ratio --where zone_a=edge --layer <model> -d <ds> --vline 0 --show-n -o <out>
```
- **Look at `<out>.edge.map*.png` first.** The rule of a structure made by labels or genes (`--structure-sigma`,
  `--structure-min-fraction`, `--tissue-min-density`, `--structure-min-area`; module `profile_edge` of a Parameter
  file) has no default. `--tissue-min-density` is the density of ALL units, not the `--structure-min-density` of
  `profile distance`.
- **Correct the edge by hand.** Structures made by labels or genes are also written to
  `<out>.edge.structure.geojson`: one feature per region and Sample, holes kept, title
  `structure of <Sample>/<region>`. Change it in a GeoJSON editor and give it back with `--structure-file`, the same
  regions and the `--grid` that was printed; unchanged, it gives the same tables. A feature is used for its own Sample
  and region only. The outlines end at the tissue and a little beyond the largest distance around the region; neither
  end is an edge, because the property `tissue` holds the tissue that was found. CartoScope keeps the title and drops
  the other properties: then the rim of the tissue counts as an edge, and a warning says so. An outline you add without
  these properties is used for every region. In any structure file an outline with a property `sample` is used for that
  Sample only.
- **All Samples at once:** `--sample all` puts every Sample of a Multi-sample dataset into one set of tables.
- **`<out>.edge.regions.tsv`** tells apart `units_read` (in the region; those inside a hole of it are left out),
  `units_kept` (after `--mask`) and `units_used` (within the bins).
- **`--grid`** is a quarter of the narrowest bin or zone, an eighth for `--structure-file`. For a claim about a zone
  within a few squares of the edge, run once more with half of it.
- **Absolute** (`fraction`, `log2_ratio`; always written) is the share of all labels: what is this zone made of?
  **Relative** (`fraction_rel`, `log2_ratio_rel`; with `--exclude-labels` or `--within`) is the share of the labels
  that are kept: which of these labels prefer the edge? Say which one you quote.
- **Relative = absolute - the change of the kept labels as a whole** (`log2_ratio_kept`). At a boundary where one
  compartment ends, everything else rises together: look at both before you call a label enriched. A structure's own
  labels change at its edge by construction (the notes say so when they are in the table).
- **Empty ratios:** a label with less than one transcript (cell) in either zone gets no ratio, and the column `note` says
  so; the printed text counts these labels. `plot table` skips them. `--min-count` sets a higher floor.
- **Amounts:** `per_mm2` per bin and zone, over the region on tissue (structures made by labels or genes) or the whole
  region (outline files); a `--mask` does not make the area smaller.
- **Units.** `molecules` (default) and `hexagons` weigh by transcripts. `hexagons` needs a Run directory, because the
  Catalog's hexagon files hold no transcript counts. `cells` counts cells, so its shares are shares of cells.
  `n_molecules` counts the units read, whichever they are.
- **`--blocks UM`** adds an interval that describes this one section; it stays empty when more than 2.5 % of the draws
  hold less than one transcript of the label in a zone. Regions of one section are not independent
  either: `--median` and `--show-n` describe the regions, they are no test.
- `<out>.edge.notes.md` holds sentences ready for the caption.

## Geometry notes for cartoagent

- `profile axis-pick --reverse` or reversing the vertex list flips `s` and the sign of `d`.
- `plot profile --heatmap` draws d > 0 as "left of the axis".
- `profile axis -r` cuts the band and zone polygons to the union of the ROIs (one outline per zone); lite's script
  does not.
