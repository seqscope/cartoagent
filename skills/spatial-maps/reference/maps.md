# Maps: colours, orientation, rasters, panels

## Colour tables

- Every label-drawing command (`draw factors|cells|hex|molecules`, `roi show`, `sankey`, `plot`) accepts
  `--colors LAYER:TSV`: a TSV with `K` and `hex` (or `color`) columns and an optional `layer` column. A draw
  `legend.tsv`, a `colors match` / `colors export` output and a cartloader `-rgb.tsv` all qualify.
- **Repeating a layer merges in order** (later rows win): `--colors L:<matched>.colors.tsv --colors L:<fixes>.tsv`.
  A hand-fix TSV: header, `K` and `hex` required; `layer`, `name` and a `reason` column optional. Keep hand-made
  tables at the top of the Runbook (tracked), generated ones in the `cache/` or `results/` folder of the unit
  that makes them (the top-level `results/` in a Runbook of the earlier layout, one with `run.sh`).
- In `draw`, labels missing from a table keep their colour. In `plot`, a table is the layer's whole palette
  (missing labels turn grey): give plots a complete table, i.e. a draw `legend.tsv`.
- `draw` refuses a table for a layer it does not draw (exit 4).
- **One table per figure:** draw every layer once with all overrides, then pass that call's
  `<out>.factors.legend.tsv` to every other draw and plot of the figure.

## Matched colours across layers (`colors match`)

```bash
cartoagent crosstab -d <ds> -s <sample> -m <model> --cell-model <cm> --a <model> --b <cm>-cell --no-pvalue -o .../ct
cartoagent colors match .../ct.crosstab.tsv -d <ds> -s <sample> -o .../colors/<cm>_by_<model>
cartoagent draw factors ... -l <model>,<cm>-cell --colors <cm>-cell:.../colors/<cm>_by_<model>.colors.tsv -o ...
```
- **Match on the whole Sample** (no `-r` on the crosstab), not on the ROI shown: inside an ROI a misassigned
  label would take the colour of what it was misassigned to, hiding exactly what side-by-side maps should show.
- Assignment is one-to-one (Hungarian) on `frac_of_b`; a second label with the same best match gets a *shade*;
  labels below `--min-score` (0.3) get a *new* colour far from the reference palette. Output columns:
  `layer K name hex ref_layer ref_K ref_name score how`.
- `--reverse` colours A by B; `--ref-colors <tsv>` fixes the reference palette first; `--include-ref` writes both
  layers into one file. A `compare-models` table works the same way across models.
- Look at the result and agree the scheme with the user; record hand fixes with a `reason`.

## Label groups

`draw factors|cells --groups <groups.tsv>` (from `cartoagent groups draft`) colours every layer by group so
methods with different label sets share one legend; background groups are `#5a5a5a` (`--group-background`),
missing stays black. Not combinable with `--channels/--colors`. Flows between groups: `cartoagent sankey`.

## Pixel rule, highlight panels and masks (`draw factors`)

| Option | What a pixel shows |
|---|---|
| (default, `--pixel-mode blend`) | the average of its molecules' colours, each molecule a probability-weighted blend of its top labels |
| `--top-only` (`--pixel-mode top`) | the average of its molecules' colours, each molecule in its own top label's colour: a mixed pixel is a blend, not the majority label |
| `--pixel-mode majority` | exactly the colour of its most frequent top label; ties go to the higher summed probability, then the smaller label; no smoothing |
| `--island-smooth N` | its most frequent top label (ties: the label read first), then isolated pixels relabelled from their neighbours |

- `--pixel-mode majority` is counted by cartoagent, not punkst, in chunks; every layer and `--source` works. A
  decode layer from the Catalog and a saved punkst export (`--molecules`) are read chunk by chunk (a whole Sample
  works, with a few GB of memory at 16 Mpx); `<cell>-cell` layers, `--source table`, other `--molecules` tables and
  a Run directory's own output are held in memory whole, so give those a `--bbox` or `--mask-roi`. Not with
  `--island-smooth`.
- **Highlight panels.** `--channels K,K` alone drops the other labels before anything is counted. `--others COLOR`
  in the blend and top modes averages COLOR with the highlighted colours. With `--pixel-mode majority` (or
  `--island-smooth N`) every label competes first: `--others COLOR` paints the pixels another label won in COLOR,
  `--others-as-background` leaves them black, so the panel has exactly the pixels the label owns in the full map
  drawn with the same rule. The image record gives `n_pixels_highlighted` and `n_pixels_others`.
  `draw molecules --channels` always lets every label compete (majority per pixel).
- **`--mask-roi <roi>.geojson`** (every `draw` kind): a pixel is kept when its centre is inside the polygon (any
  polygon of the file); the rest takes the background colour (black; `draw raster --background`; `draw molecules
  --background-color`). The polygon is in the Catalog's µm, whatever the `--orient` / `--rotate-deg`. With `--bbox`
  several masked panels share one frame; without `--bbox` and `-r` the frame is the polygon's box + `--pad`.
  `--outline` without `-r` outlines the mask. The mask is applied to the finished map (after `--fill-empty`) and is
  recorded in the `<png>.json` sidecar (`mask_roi`) and the provenance.
- **`--grow K,K:UM`** (`draw factors --pixel-mode majority`, display only): rare labels drawn as round dots, UM
  tissue µm larger on every side, on top of the finished map (after `--fill-empty`, before `--orient`, outlines and
  the scale bar). A pixel seeds a dot when it holds at least `--grow-min N` molecules of the label (default 1),
  even where another label wins it; dots are painted from the most frequent label to the rarest (`--grow-order
  K,K` to choose). With `--channels` the grown labels must be among them, in their `--channels` colours. With
  `--mask-roi` only pixels inside the polygon seed a dot, and a dot is cut at the polygon, so nothing is drawn
  outside it. Only molecules inside the frame are enlarged (a label just outside `--bbox` does not reach in), and
  a warning names a `--grow` label that has no molecule in the frame. Not with `--rigid`, and
  not in the blend, top or island-smooth modes, where punkst draws the map and cartoagent has no count of the
  molecules (the command says so). Each image record keeps `grow` (labels, radius in pixels, seed pixels, pixels
  painted, draw order, a `note`); the `<png>.json` sidecar keeps `grow.note` ("... enlarged by UM µm for
  visibility: not to scale") for a figure legend, and `legend.tsv` gets a `note` column.

```bash
cartoagent draw factors -d <ds> -s <sample> -l <model> --scale 8 --pixel-mode majority \
    --channels <K1,K2,K3> --others "#404040" --grow <K1,K2,K3>:24 -o <out>.overview
```

```bash
cartoagent draw factors -d <ds> -s <sample> -l <model> --bbox <X0 Y0 X1 Y1> --mask-roi <roi>.geojson \
    --pixel-mode majority -o <out>.full
cartoagent draw factors -d <ds> -s <sample> -l <model> --bbox <X0 Y0 X1 Y1> --mask-roi <roi>.geojson \
    --channels <K> --colors "#ffd000" --others-as-background -o <out>.K
```

## Scale-bar label in print units

`--scalebar UM` draws the bar at the bottom right. Its label font is (shorter image side / 22) pixels unless
`--scalebar-pt PT --print-width-mm MM` are given: then it is PT points on a page where the image (as displayed,
after `--orient`) is MM wide, i.e. PT × 0.3528 mm × (image width in pixels / MM) pixels. The sidecar records
`scalebar.label_px` and `scalebar.label_pt`. `plot panel` adds no bar of its own on an image that already carries
one.

## Orientation

- `--orient SPEC` on every `draw` subcommand, `roi show` and `plot panel`: `raw` (default, y down), `yup`
  (CartoScope view), `rot90|rot180|rot270` (clockwise, after any flip), combined as `yup+rot90`.
- Work out the spec from the user's view (their mockup or CartoScope screenshot): draw once, look at both images, compare
  which edge holds which structure.
- `--rotate-deg A`: any clockwise angle after `--orient` (nearest neighbour, frame expanded, black corners);
  prefer 90° multiples.
- `plot panel` reads each image's orientation from its sidecar and maps `-r` outlines and the scale bar through
  it; `plot panel --orient` orients raw draws at layout time instead.

## Rasters

- `raster show` lists each raster's kind (continuous: dapi, sge, hne; label: model rasters, other methods),
  zoom range, µm/px per zoom and bounds.
- `draw raster` resamples into the shared frame: continuous rasters at the coarsest zoom no coarser than
  `--scale` (lanczos), label rasters at max zoom (nearest, so colours stay exact). Missing tiles take
  `--background` (white for H&E, black otherwise). DAPI at 1 µm/px looks blurry: use `--scale 0.25`.
- `raster crop` keeps native resolution (max zoom unless `--zoom`), row 0 = ymin; its images are not in the
  `draw` frame, so use `draw raster` for overlays and panels.
- A model raster is the Catalog's pre-rendered map; `draw factors` recomputes from molecules and supports
  `--channels`, `--top-only` and recolouring.

## Sparse and binned data

- Binned platforms (e.g. 2 µm bins): every molecule of a bin sits on its centre, so `draw factors` at 0.5 µm/px
  shows dots. Use `draw molecules` (one point per UMI jittered ±0.8 µm, majority label per pixel; say so in the
  caption), `draw factors --scale 2`, or `draw cells --cell-model <square id>` (`--unlabeled none` hides
  off-tissue squares).
- `--fill-empty 2 --fill-dim 0.5` dims-fills empty pixels near drawn ones on sparse maps (display only; say so).
- `--island-smooth N` removes speckle (one label per pixel, then isolated pixels take their neighbours' label).

## Panels

```bash
cartoagent plot panel <a>.png <b>.png <dapi>.png --titles "A,B,DAPI" \
    --legend <layer>:<out>.factors.legend.tsv:K,K -r <roi>.geojson -o .../<figure>
```
Writes `<out>.panel.pdf` (every pixel) and `.panel.png`. Images are placed at one µm scale from their sidecars;
`-r` adds dashed outlines (skip it when the draws already used `--outline`). List every label with a visible
share in the legend (e.g. >= 1% in the ROI's `composition`), not only those the text names.

A locator above the panel row: `--overview <whole>.png` draws the whole-Sample image above the panels with a white
box around the field and dashed connectors to the row.

- `--overview-box ROI|XMIN,YMIN,XMAX,YMAX`: the box (default: the union of the panels' bounds from their sidecars).
- `--overview-mm MM`: the overview's width (default: the width of the panel row; 183 for a full page).
- `--connectors dashed|none`; `--overview-scale-bar UM` (0 = none).
- The box follows the overview's own µm-to-pixel map, so an oriented overview (`--orient yup`) works as long as
  its sidecar says so.

`--same-scale` lays out whole-Sample images by their µm/px instead of one width, with a scale bar on every row.

## Two sections of one block

Two Samples of serial sections (or one tissue on two platforms) have unrelated frames.

```bash
cartoagent align search --fixed <ds>:<A> --moving <ds>:<B> -l <layer> [--moving-layer <layer2>] \
    [--groups <groups>.tsv] -o .../align/<B>_to_<A>
cartoagent draw factors -d <ds> -s <A> --bbox <fixed box> --scale 2 -l <layer> -o .../maps/A
cartoagent draw factors -d <ds> -s <B> --rigid .../align/<B>_to_<A>.rigid.json --bbox <fixed box> --scale 2 \
    -l <layer> -o .../maps/B_in_A
cartoagent align apply .../align/<B>_to_<A>.rigid.json -r <roi in B>.geojson -o <roi>.in_A.geojson   # --inverse: A -> B
```
- Which labels count as the same group on both sides is the user's call: draft the groups file (`groups draft`),
  show it, and wait. Without `--groups` only the tissue outline is matched.
- Look at `<out>.overlay.png` and read the margins in `<out>.rigid.json` before relying on the transform: a small margin
  over the runner-up angle or the other mirror means it is not pinned down. Ask the user.
- `--rigid` draws in the FIXED Sample's µm: the same `--bbox`/`-r`, `--pad` and `--scale` on both draws give
  images that overlay pixel for pixel. The translation is rounded to whole pixels and a rigid scale other than 1 is
  checked, never applied.
- Without an alignment, compare patterns, not pixels.

## Names in legends

`draw`, `roi show` and `plot` take `--names LAYER:TSV` (a Names table) and `--draft-names`. Precedence per label:
`--names`, then the Runbook's Names tables, then the Catalog. Approved rows apply; draft rows only with
`--draft-names` (the caption must then say "draft names"); rejected rows never. A draw `legend.tsv` keeps the names
it was drawn with, so a panel legend built from it matches the map. `plot panel --name-genes N` shortens gene
lists in long names; `--label-mode K` shows ids only.

## Expansion assays

Catalog coordinates of an expansion assay are tissue µm x E (`info`: `expansion Ex`). `draw` keeps `--bbox`,
`--pad`, `--scale` and the sidecar's `um_per_px` and bounds in Catalog units (outlines and orientation need them)
and adds `expansion` and `tissue_um_per_px` to the sidecar. `--scalebar UM` spans UM x E Catalog units, labelled
"expansion-corrected (Ex)". `plot panel` and `--overview` size panels by tissue µm and label their bars the same
way, so panels of an expansion assay and of another platform share one tissue scale.
