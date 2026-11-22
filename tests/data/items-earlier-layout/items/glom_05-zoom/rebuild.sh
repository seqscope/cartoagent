#!/usr/bin/env bash
# Rebuild the display item glom_05-zoom (Glomerulus glom_05, magnified: t12-f48 factors beside the transcripts of their marker genes (draft names)).
# Generated from item.json by cartoagent (figures add / refresh / verify): edit item.json, not this file.
# Usage: bash rebuild.sh                 rebuild from the saved data in inputs/
#        bash rebuild.sh --from-source   rebuild from the original data (also checks it has not changed)
# The result is rebuilt/glom_05.zoom.panel.png; compare it with glom_05-zoom.png.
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

# Step s2: Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1355–1415 µm, y 1995–2055 µm at 0.5 µm per pixel.
if [ "$FROM_SOURCE" = 1 ]; then
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -l t12-f48 --top-only --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' --others '#3a3a3a' --draft-names --bbox 1355,1995,1415,2055 --scale 0.5 --fill-empty 2 -o rebuilt/glom_05-zoom-t12 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv
else
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -l t12-f48 --top-only --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' --others '#3a3a3a' --draft-names --bbox 1355,1995,1415,2055 --scale 0.5 --fill-empty 2 -o rebuilt/glom_05-zoom-t12 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --molecules inputs/data/glom_05-zoom-t12.genes_all.tsv
fi

# Step s3: Draw the gene map of PDPN, GPRC5A, EGFL7, RAMP2, IL1RL1, CRHBP (each pixel coloured by the gene of its transcripts) over x 1355–1415 µm, y 1995–2055 µm at 0.5 µm per pixel.
if [ "$FROM_SOURCE" = 1 ]; then
  cartoagent draw genes -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -g PDPN,GPRC5A,EGFL7,RAMP2,IL1RL1,CRHBP --colors '#D55E00,#D55E00,#0072B2,#0072B2,#009E73,#009E73' --density-background --background-max 0.35 --bbox 1355,1995,1415,2055 --scale 0.5 -o rebuilt/glom_05-zoom-genes
else
  cartoagent draw genes -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml -g PDPN,GPRC5A,EGFL7,RAMP2,IL1RL1,CRHBP --colors '#D55E00,#D55E00,#0072B2,#0072B2,#009E73,#009E73' --density-background --background-max 0.35 --bbox 1355,1995,1415,2055 --scale 0.5 -o rebuilt/glom_05-zoom-genes --molecules inputs/data/glom_05-zoom-t12.genes_all.tsv
fi

# Step s5: Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
if [ "$FROM_SOURCE" = 1 ]; then
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l t12-f48 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-t12 --scale 1 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv
else
  cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l t12-f48 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-t12 --scale 1 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
fi

# Step s6: Lay out the maps as one figure with titles, legends and scale bars.
cartoagent plot panel rebuilt/glom_05-zoom-t12.t12-f48.png rebuilt/glom_05-zoom-genes.genes.png -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --ncol 2 --draft-names --overview rebuilt/glom_05-t12.t12-f48.png --label-mode K:name --titles 't12-f48 factors (pixels),Transcripts of six marker genes' --title 'glom_05, magnified (draft names)' --legend t12-f48:rebuilt/glom_05-zoom-t12.factors.legend.tsv:31,5,27 --legend genes:rebuilt/glom_05-zoom-genes.genes.legend.tsv --legend-title 't12-f48 (draft names)' --legend-title 'Marker genes (transcripts)' -o rebuilt/glom_05.zoom --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv

echo "rebuilt rebuilt/glom_05.zoom.panel.png"
