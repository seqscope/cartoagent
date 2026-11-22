#!/usr/bin/env bash
# Rebuild the display item glom_05-panel.
# Generated from item.json by cartoagent (figures add / refresh / verify): edit item.json, not this file.
# Usage: bash rebuild.sh                 rebuild from the saved data in inputs/
#        bash rebuild.sh --from-source   rebuild from the original data (also checks it has not changed)
# The result is rebuilt/glom_05.panel.png; compare it with glom_05-panel.png.
# Needs cartoagent installed, with its .venv/bin first on PATH (`cartoagent` and the `python` the scripts need).
set -euo pipefail
cd "$(dirname "$0")"
FROM_SOURCE=0
case "${1:-}" in
  --from-source) FROM_SOURCE=1 ;;
  "") ;;
  *) echo "usage: bash rebuild.sh [--from-source]" >&2; exit 2 ;;
esac
mkdir -p rebuilt

# Step s3: Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
if [ "$FROM_SOURCE" = 1 ]; then
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l t12-f48 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-t12 --scale 1 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv
else
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l t12-f48 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-t12 --scale 1 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
fi

# Step s5: Draw the map of scres1 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
if [ "$FROM_SOURCE" = 1 ]; then
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l scres1 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 17,25,19 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-sc --scale 1 --names scres1:inputs/names/kidney-sc.scres1.tsv
else
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l scres1 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 17,25,19 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-sc --scale 1 --names scres1:inputs/names/kidney-sc.scres1.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
fi

# Step s7: Draw the map of xeniumranger (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
if [ "$FROM_SOURCE" = 1 ]; then
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l xeniumranger --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 12,19,22 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-xr --scale 1 --names xeniumranger:inputs/names/kidney-sc.xeniumranger.tsv
else
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l xeniumranger --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 12,19,22 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-xr --scale 1 --names xeniumranger:inputs/names/kidney-sc.xeniumranger.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
fi

# Step s8: Draw the map of xeniumranger-cell (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
if [ "$FROM_SOURCE" = 1 ]; then
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l xeniumranger-cell --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 12,19,22 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-xrc --scale 1 --names xeniumranger-cell:inputs/names/kidney-sc.xeniumranger.tsv
else
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l xeniumranger-cell --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 12,19,22 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-xrc --scale 1 --names xeniumranger-cell:inputs/names/kidney-sc.xeniumranger.tsv --molecules inputs/data/glom_05-xrc.molecules.tsv
fi

# Step s9: Lay out the maps as one figure with titles, legends and scale bars.
cartoagent plot panel rebuilt/glom_05-t12.t12-f48.png rebuilt/glom_05-sc.scres1.png rebuilt/glom_05-xr.xeniumranger.png rebuilt/glom_05-xrc.xeniumranger-cell.png -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --ncol 4 --draft-names --titles 't12-f48 (pixels),snRNA-seq scres1 (pixels),Xenium Ranger (pixel decode),Xenium Ranger (cells)' --label-mode K:name --title 'glom_05 (draft names)' --legend t12-f48:rebuilt/glom_05-t12.factors.legend.tsv:31,5,27 --legend scres1:rebuilt/glom_05-sc.factors.legend.tsv:17,25,19 --legend xeniumranger:rebuilt/glom_05-xr.factors.legend.tsv:12,19,22 -o rebuilt/glom_05.panel --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --names scres1:inputs/names/kidney-sc.scres1.tsv --names xeniumranger:inputs/names/kidney-sc.xeniumranger.tsv

echo "rebuilt rebuilt/glom_05.panel.png"
