# How to rebuild glom_05-panel

**What it shows.** The image `glom_05-panel.png` (made as `results/figures/glom_05.panel.png` in the Runbook).

**Checked.** Checked on 2026-11-10: rebuilt from the saved data with cartoagent ec08f22, it is identical to the original `glom_05-panel.png` kept in this folder (0 of 1565768 pixels differ).

## Where the data came from

- kidney-sc: the online Catalog `s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml`, Sample `xenium-human-kidney-igan-bull2024-20260615-sc` (its dated id pins the data; online Catalogs carry no checksum).
- The part of the data the item uses is saved in `inputs/data/` (9.518 MB), so the rebuild does not need the full data.
- The box of the 4 maps `rebuilt/glom_05-t12.t12-f48.png`, `rebuilt/glom_05-sc.scres1.png`, `rebuilt/glom_05-xr.xeniumranger.png`, `rebuilt/glom_05-xrc.xeniumranger-cell.png` (region glom_05): x 1335–1556 µm, y 1928–2150 µm, 1 µm per pixel.
- Region glom_05: outline `inputs/rois/glom.glom_05.geojson`.

## To rebuild it, step by step

Run these commands from this folder, in this order (or run `bash rebuild.sh`, which does the same). They write into `rebuilt/`; the last one makes `rebuilt/glom_05.panel.png`, which should match `glom_05-panel.png`. No AI agent is involved. You need cartoagent installed (`cartoagent` on PATH).

1. Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel. From the saved data piece. *(step s3)*

   ```bash
   cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l t12-f48 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-t12 --scale 1 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
   ```

2. Draw the map of scres1 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel. From the saved data piece. *(step s5)*

   ```bash
   cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l scres1 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 17,25,19 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-sc --scale 1 --names scres1:inputs/names/kidney-sc.scres1.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
   ```

3. Draw the map of xeniumranger (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel. From the saved data piece. *(step s7)*

   ```bash
   cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l xeniumranger --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 12,19,22 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-xr --scale 1 --names xeniumranger:inputs/names/kidney-sc.xeniumranger.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
   ```

4. Draw the map of xeniumranger-cell (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel. From the saved data piece. *(step s8)*

   ```bash
   cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l xeniumranger-cell --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 12,19,22 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-xrc --scale 1 --names xeniumranger-cell:inputs/names/kidney-sc.xeniumranger.tsv --molecules inputs/data/glom_05-xrc.molecules.tsv
   ```

5. Lay out the maps as one figure with titles, legends and scale bars. *(step s9)*

   ```bash
   cartoagent plot panel rebuilt/glom_05-t12.t12-f48.png rebuilt/glom_05-sc.scres1.png rebuilt/glom_05-xr.xeniumranger.png rebuilt/glom_05-xrc.xeniumranger-cell.png -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --ncol 4 --draft-names --titles 't12-f48 (pixels),snRNA-seq scres1 (pixels),Xenium Ranger (pixel decode),Xenium Ranger (cells)' --label-mode K:name --title 'glom_05 (draft names)' --legend t12-f48:rebuilt/glom_05-t12.factors.legend.tsv:31,5,27 --legend scres1:rebuilt/glom_05-sc.factors.legend.tsv:17,25,19 --legend xeniumranger:rebuilt/glom_05-xr.factors.legend.tsv:12,19,22 -o rebuilt/glom_05.panel --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --names scres1:inputs/names/kidney-sc.scres1.tsv --names xeniumranger:inputs/names/kidney-sc.xeniumranger.tsv
   ```

## To use the original data instead

`bash rebuild.sh --from-source` reads the original data instead of the saved pieces (this also checks that the source has not changed).
It runs the same commands without their `--molecules` option in step(s) s3, s5, s7, s8.

The choices below were made once and are replayed from `inputs/`. To make them again (the rebuild then uses the new result only if you copy it into `inputs/`), run:

- Find the regions (`roi detect`). Their outlines are kept in inputs/, so a rebuild uses the same outlines.

  ```bash
  cartoagent roi detect -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -m t12-f48 --target genes -g PDPN,GPRC5A,SNCA,IGF1,EGFL7,RAMP2,CD34,PECAM1,ECSCR --shape circle --sigma 12 --min-frac 0.15 --min-density 0.1 --min-mass 300 --min-radius 30 --max-radius 150 --name glom -o rebuilt/recompute/s1/glom
  ```

`cartoagent figures verify glom_05-panel --runbook compare-models-kidney --recompute` does this and says whether the choices come out the same.

These were made once (by judgement or by hand) and are only replayed from `inputs/`:

- Kept as made by `cartoagent annotate apply`: inputs/names/kidney-sc.t12-f48.tsv. (record: `results/annotate/t12-f48.verified.annotations.provenance.json`)
- Kept as made by `cartoagent annotate apply`: inputs/names/kidney-sc.scres1.tsv. (record: `results/annotate/scres1.verified.annotations.provenance.json`)
- Kept as made by `cartoagent annotate apply`: inputs/names/kidney-sc.xeniumranger.tsv. (record: `results/annotate/xeniumranger.verified.annotations.provenance.json`)

## Good to know

- Draft names: some labels are draft names (`--draft-names`), not yet approved.
- The cartoagent code had uncommitted edits when this was made (CONTEXT.md, cartoagent/commands/draw.py, cartoagent/commands/figures.py, cartoagent/figures.py, cartoagent/molecules.py, cartoagent/report/assets/report.css, cartoagent/report/render.py, cartoagent/report/spec.py, cartoagent/runbook.py, cartoagent/tools.py, docs/reference/cli-contract.md, docs/reference/repository.md, mkdocs.yml, skills/display-items/SKILL.md, skills/display-items/reference/item-conventions.md, tests/test_cli_parity.py).

## Versions

- cartoagent commit `30fdeb367663e53ae0c83c5b09546abe498ea057` (with uncommitted edits): made steps s1, s3, s5, s7, s8, s9
- cartoagent commit `8669a48`: made steps s2, s4, s6 (results kept as made, never rerun)
- tools: punkst v0.1.2-47-g0294f8d, spatula v1.2.0-36-g1eabdb7, pmpoint v1.0.0-33-ge4960de
- Python 3.12.14, matplotlib 3.11.2, Pillow 13.0.0, numpy 2.5.4, pandas 3.1.0, scipy 1.18.1

Rebuilds use the cartoagent you have installed; `cartoagent figures verify glom_05-panel --runbook compare-models-kidney` says whether the result still matches. Full record: `item.json` (format: cartoagent display item, version 1).
