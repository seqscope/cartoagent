# How to rebuild glom_05-zoom

**What it shows.** Glomerulus glom_05, magnified: t12-f48 factors beside the transcripts of their marker genes (draft names). The image as made is `glom_05-zoom.png`; its legend is `glom_05-zoom.caption.md`.

**Checked.** Checked on 2026-11-10: rebuilt from the saved data with cartoagent 30fdeb3, it is identical to the original `glom_05-zoom.png` kept in this folder (0 of 1892380 pixels differ).

## Where the data came from

- kidney-sc: the online Catalog `s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml`, Sample `xenium-human-kidney-igan-bull2024-20260615-sc` (its dated id pins the data; online Catalogs carry no checksum).
- The part of the data the item uses is saved in `inputs/data/` (8.849 MB), so the rebuild does not need the full data.
- The box of the 2 maps `rebuilt/glom_05-zoom-t12.t12-f48.png`, `rebuilt/glom_05-zoom-genes.genes.png`: x 1355–1415 µm, y 1995–2055 µm, 0.5 µm per pixel.
- The box of the map `rebuilt/glom_05-t12.t12-f48.png` (region glom_05): x 1335–1556 µm, y 1928–2150 µm, 1 µm per pixel.
- The field boxed on the overview `rebuilt/glom_05-t12.t12-f48.png`: x 1355–1415 µm, y 1995–2055 µm.
- Region glom_05: outline `inputs/rois/glom.glom_05.geojson`.

## To rebuild it, step by step

Run these commands from this folder, in this order (or run `bash rebuild.sh`, which does the same). They write into `rebuilt/`; the last one makes `rebuilt/glom_05.zoom.panel.png`, which should match `glom_05-zoom.png`. No AI agent is involved. You need cartoagent installed (`cartoagent` on PATH).

1. Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1355–1415 µm, y 1995–2055 µm at 0.5 µm per pixel. From the saved data piece. *(step s2)*

   ```bash
   cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -l t12-f48 --top-only --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' --others '#3a3a3a' --draft-names --bbox 1355,1995,1415,2055 --scale 0.5 --fill-empty 2 -o rebuilt/glom_05-zoom-t12 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --molecules inputs/data/glom_05-zoom-t12.genes_all.tsv
   ```

2. Draw the gene map of PDPN, GPRC5A, EGFL7, RAMP2, IL1RL1, CRHBP (each pixel coloured by the gene of its transcripts) over x 1355–1415 µm, y 1995–2055 µm at 0.5 µm per pixel. From the saved data piece. *(step s3)*

   ```bash
   cartoagent draw genes -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -g PDPN,GPRC5A,EGFL7,RAMP2,IL1RL1,CRHBP --colors '#D55E00,#D55E00,#0072B2,#0072B2,#009E73,#009E73' --density-background --background-max 0.35 --bbox 1355,1995,1415,2055 --scale 0.5 -o rebuilt/glom_05-zoom-genes --molecules inputs/data/glom_05-zoom-t12.genes_all.tsv
   ```

3. Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel. From the saved data piece. *(step s5)*

   ```bash
   cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l t12-f48 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-t12 --scale 1 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
   ```

4. Lay out the maps as one figure with titles, legends and scale bars. *(step s6)*

   ```bash
   cartoagent plot panel rebuilt/glom_05-zoom-t12.t12-f48.png rebuilt/glom_05-zoom-genes.genes.png -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --ncol 2 --draft-names --overview rebuilt/glom_05-t12.t12-f48.png --label-mode K:name --titles 't12-f48 factors (pixels),Transcripts of six marker genes' --title 'glom_05, magnified (draft names)' --legend t12-f48:rebuilt/glom_05-zoom-t12.factors.legend.tsv:31,5,27 --legend genes:rebuilt/glom_05-zoom-genes.genes.legend.tsv --legend-title 't12-f48 (draft names)' --legend-title 'Marker genes (transcripts)' -o rebuilt/glom_05.zoom --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv
   ```

## To use the original data instead

`bash rebuild.sh --from-source` reads the original data instead of the saved pieces (this also checks that the source has not changed).
It runs the same commands without their `--molecules` option in step(s) s2, s3, s5.

The choices below were made once and are replayed from `inputs/`. To make them again (the rebuild then uses the new result only if you copy it into `inputs/`), run:

- Find the regions (`roi detect`). Their outlines are kept in inputs/, so a rebuild uses the same outlines.

  ```bash
  cartoagent roi detect -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -m t12-f48 --target genes -g PDPN,GPRC5A,SNCA,IGF1,EGFL7,RAMP2,CD34,PECAM1,ECSCR --shape circle --sigma 12 --min-frac 0.15 --min-density 0.1 --min-mass 300 --min-radius 30 --max-radius 150 --name glom -o rebuilt/recompute/s4/glom
  ```

`cartoagent figures verify glom_05-zoom --runbook compare-models-kidney --recompute` does this and says whether the choices come out the same.

These were made once (by judgement or by hand) and are only replayed from `inputs/`:

- Kept as made by `cartoagent annotate apply`: inputs/names/kidney-sc.t12-f48.tsv. (record: `results/annotate/t12-f48.verified.annotations.provenance.json`)

## Good to know

- Draft names: some labels are draft names (`--draft-names`), not yet approved.
- The cartoagent code had uncommitted edits when this was made (CONTEXT.md, cartoagent/commands/draw.py, cartoagent/commands/figures.py, cartoagent/figures.py, cartoagent/molecules.py, cartoagent/report/assets/report.css, cartoagent/report/render.py, cartoagent/report/spec.py, cartoagent/runbook.py, cartoagent/tools.py, docs/reference/cli-contract.md, docs/reference/repository.md, mkdocs.yml, skills/display-items/SKILL.md, skills/display-items/reference/item-conventions.md, tests/test_cli_parity.py).

## Versions

- cartoagent commit `8669a48`: made step s1 (results kept as made, never rerun)
- cartoagent commit `30fdeb367663e53ae0c83c5b09546abe498ea057` (with uncommitted edits): made steps s2, s3, s4, s5, s6
- tools: punkst v0.1.2-47-g0294f8d, spatula v1.2.0-36-g1eabdb7, pmpoint v1.0.0-33-ge4960de
- Python 3.12.14, matplotlib 3.11.2, Pillow 13.0.0, numpy 2.5.4, pandas 3.1.0, scipy 1.18.1

Rebuilds use the cartoagent you have installed; `cartoagent figures verify glom_05-zoom --runbook compare-models-kidney` says whether the result still matches. Full record: `item.json` (format: cartoagent display item, version 1).
