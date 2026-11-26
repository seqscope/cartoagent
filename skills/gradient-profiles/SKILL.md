---
name: gradient-profiles
description: >
  Show how programs, cell types or genes change along a tissue axis or with the distance to a structure, with
  cartoagent `profile axis`, `profile distance` and `plot profile`: along an epithelium or villus, from a lesion
  outward, across layers, around islets or follicles. Use for "gradient", "profile along", "transition from A to
  B", "distance from the lesion / surface / structure", "zones along", "depth profile".
---

# Gradient profiles

**Scope in full.** Show how programs, cell types or genes change along a tissue axis or with the distance to a
structure, with cartoagent `profile axis` and `plot profile`: for example from unaffected to affected tissue along
an epithelium, from a lesion core outward, along a villus or a cortex-to-medulla line, across layers (depth from a
surface), or with the distance to islets, glomeruli or follicles (`profile distance`, `profile meta` across Samples
and donors). Covers drawing the axis by hand or from a factor mask (`profile axis-options` / `axis-pick`), band,
mask and bins, lines vs stacked vs an s x depth heatmap, gene curves, curved bands (`profile band`), zones handed
to `markers` and `de region` for punkst tests, and honest reporting. Use for "gradient", "profile along",
"transition from A to B", "along the epidermis / villus", "distance from the lesion / surface / structure", "how
does X change with position", "zones along", "depth profile".

`profile axis` and `profile band` only **aggregate** (sums, ratios, weighted quantiles of position). Every test of
a difference between positions goes through zone ROIs and punkst (`composition`, `markers`, `de region`; skill
`compare-conditions`). `profile distance` is the exception: it tests gene trends with the distance to a structure
with the quasi-Poisson score test in `cartoagent/stats.py`, because punkst has no such test. Geometry (sign of d,
caps, corners, zones): [reference/axis-geometry.md](reference/axis-geometry.md).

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
`<out>.axis.options.tsv`, draws them in `<out>.axis.options.png` and **exits 3**. Show the user that figure and the options, and let them pick the link
and the chains (in axis order). `--links` and `--min-points` have no default: they are choices per tissue
(flags, or `axis_options.*` in a Parameter file). `axis-pick` writes the LineString to the `-o` path (pass it
to `profile axis --axis-file`) and a figure beside it; `--reverse` flips the direction of `s`.

**Either way:** run `profile axis` once, then draw `<out>.profile.band.geojson` on the map
(`draw factors ... -r <out>.profile.band.geojson --outline`, or `roi show -r <out>.profile.band.geojson`) and
**look at it** before trusting any curve. Check which side d > 0 is on when the side matters (section 2 of the
reference): d > 0 is left of the travel direction in the y-up CartoScope view, so right of it in `draw` images.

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
- **Mask.** `--mask LAYER:K,K` keeps molecules whose top label in LAYER is one of K (for example the epithelial
  programs), so the fractions describe that compartment, not whatever else falls in the band. Without it a thin
  structure in a wide band is diluted by its neighbours ('other' grows). Report the mask. Zone files cannot carry
  it (section 5).
- **Weights.** Posterior-weighted by default (count × P over K1..K3, as `composition`); `--weight top` (or
  `--hard`) counts K1 only.
- **Bins.** Pick `--bin` so a bin holds hundreds of molecules. `plot profile` blanks bins below `--min-count`
  (default 100, a display guard) and `--smooth N` is display only (rolling mean over N bins; blank bins stay
  blank). Put zone breaks on multiples of `--bin` so zones and bins align.
- **Which display.** Lines (default) for a few labels you name with `-k`; `--stacked` when the shares of the
  whole compartment are the point; `--heatmap` for one label over s × d (layering); gene curves are per 1000
  counts of the bin. `--groups <groups>.tsv` draws label groups (skill `compare-annotations`). Keep the
  colours of the maps (`--colors LAYER:TSV`).
- Open every image and look at it before reporting it.

## 4. Read and report

- `<out>.profile.tsv`: per bin × layer × K `mass fraction per1k n_molecules coverage` plus `bin_count`. Quote a
  fraction with its bin range and its coverage; missing is never a label.
- `<out>.profile.summary.tsv`: per label `share mean_s s_q10 s_q50 s_q90 peak_mass_s peak_fraction_s`, i.e. where
  each label's mass sits along the axis. Good for ordering labels along the gradient ("K1 peaks near s ≈ 640 µm,
  K2 near 1040 µm"). These are descriptive positions, not tests.
- Per-zone fractions: sum `mass` over the bins of each zone, or run `composition -r <out>.zones.rois.geojson`
  (zone polygons reproduce the band's molecules up to boundary rounding, without the mask).
- Several layers on one axis (programs, segmented-cell clusters, per-pixel cluster profiles): where they disagree
  on the position of a transition is often the finding (skill `compare-annotations`).
- **Honest reporting.** One axis on one Tissue section is one observation: say so, and never call a curve a trend
  across Samples. The axis is a choice: keep its file in the Runbook, say who drew it and how, and check that the
  conclusion survives a moved vertex, another band width or another bin width. Names in legends are DRAFT unless
  approved in the Names table.

## 5. Statistics on zones (punkst)

`--write-zones S0,S1,..` writes the band between consecutive positions as CartoScope ROIs:
`<out>.zones.rois.geojson` (all zones) and `<out>.<zoneNN>.geojson` (one zone per file), plus `<out>.zones.tsv`
(s range, area, molecule counts per zone).
```bash
cartoagent composition -d <ds> -s <sample> -m <model> -r <out>.zones.rois.geojson -l <model>,<cm>-cell -o <out>.zones
cartoagent markers -d <ds> -s <sample> -m <model> -r <out>.zone01.geojson -r <out>.zone03.geojson --compare -l <model> -o <out>.z1z3
cartoagent de region -d <ds> -s <sample> -m <model> -r <out>.zone01.geojson -r <out>.zone03.geojson -l <model> -o <out>.z1z3
```
- `markers` and `de region` take one ROI per `-r`: use the per-zone files, not the collection.
- `de region` tests within each factor, which already restricts the comparison to a compartment; the profile's
  `--mask` is not applied to zone files, so say whether the zone result matches the masked profile.
- Direction: `de region -r A -r B` gives beta > 0 = higher in B (skill `compare-conditions` for reading fdr,
  low_n and the rest).

## 6. Distance to structures, and many Samples

`profile distance` asks whether a gene in a host tissue changes with the distance to structures (islets in
acinar tissue, glomeruli in cortex, follicles in lymph node), using many structures of one Sample at once:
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
  distance field. Wrong structures make every test wrong.
- **Read the estimates.** `frac` (share of the host molecules) is the main one; `dens` (count per unit) and
  `adj` (covariates and tissue edge partialled out) check it; `near`, `clean`, the factor strata `F<k>` and
  `paired` (inner vs outer ring per structure) show where the trend lives. beta < 0 = lower farther from the
  structures, per doubling of d + 20 µm. With `--null shuffle:N`, `<estimate>_null_sd` > 1 means spatial
  autocorrelation the quasi-Poisson scale misses: prefer `<estimate>_p_perm`.
- **Meta-analysis across Samples and donors.** `profile meta` combines the Samples of a donor (fixed effect),
  then the donors (DerSimonian-Laird random effects with tau2 and I2, BH q over genes). The donor is the unit: a
  claim across donors needs the meta table, and a gene significant in one donor only is a single-donor result.
  The donor of each Sample comes from a Sample sheet (skill `find-datasets`); every table must use one unit kind
  (bins or cells). Report the calibrated (`<estimate>_cal`) result when a null was run.
- `--per-roi` with one ROI per separate tissue field gives pseudo-replicates within a Sample: they pool within
  the donor, they are not extra donors.

`profile band` gives curved bands (a cornea, an epidermis, a cortex) a relative depth (0 = outer surface, 1 =
inner) and an arc position from a centre (`--center X,Y --theta T0,T1`, band molecules from `--band-mask` or
`-r`); its tables have the `profile axis` layout, so `plot profile` draws them. Draw `<out>.band.roi.geojson` on
a map and check the inner and outer boundaries before reading the depth profile.

## Ask the user when

- Which structure the axis follows, where it starts (the reference end), and the band or depth window.
- Which chains to pick after `profile axis-options` (exit 3), and which link distance.
- Whether to mask to a compartment, and with which labels; where the zone breaks go.
- Every tuned value of `profile distance` and `profile meta`, and which Samples belong to which donor.

## Pitfalls

- A fraction curve says nothing about how many molecules a bin holds: show `bin_count` or keep `--min-count`.
- Coverage differs between layers (`-cell` layers miss molecules outside cells): fractions are of the labelled
  mass; quote coverage next to them.
- A profile that crosses a fold, a tear or the tissue edge shows the gap, not biology: look at the band map.
- Smoothing makes curves look cleaner than the data: state `--smooth` in the caption.
- Zone tests compare two pieces of one Tissue section; they say nothing about other Samples.
