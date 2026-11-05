#!/usr/bin/env bash
# Smoke test inside the image (make docker-test): every tool runs and reads a public CartoStore Dataset remotely.
# Dataset: xenium-human-kidney-igan-bull2024-20260516 (public); a 100 x 100 µm box.
set -euo pipefail
B="s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516"
H="https://cartostore.s3.amazonaws.com/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516"
T="$(mktemp -d /tmp/smoke.XXXX)"
BOX=(--xmin 900 --xmax 1000 --ymin 4000 --ymax 4100)
fail() { echo "[smoke] FAIL: $*" >&2; exit 1; }

cartoagent --json doctor --strict > "$T/doctor.json" || fail "doctor --strict"
echo "[smoke] doctor ok"

punkst export-pmtiles --in "$B/genes_all.pmtiles" --tile-size 500 "${BOX[@]}" --out "$T/box" 2> "$T/punkst.log" \
  || { tail -5 "$T/punkst.log"; fail "punkst export-pmtiles"; }
n=$(($(wc -l < "$T/box.tsv") - 1))
[[ $n -gt 1000 ]] || fail "punkst exported only $n molecules"
echo "[smoke] punkst export-pmtiles: $n molecules"

pmpoint export-polygon --in "$H/xeniumranger-boundaries.pmtiles" "${BOX[@]}" --write-vertices --out-tsv "$T/cells.tsv" \
  2> "$T/pmpoint.log" || { tail -5 "$T/pmpoint.log"; fail "pmpoint export-polygon"; }
n=$(($(wc -l < "$T/cells.tsv") - 1))
[[ $n -gt 10 ]] || fail "pmpoint exported only $n polygons"
echo "[smoke] pmpoint export-polygon: $n polygons"

pmtiles show "$H/t12-f48-pixel-pixel-raster.pmtiles" > "$T/raster.txt" || fail "pmtiles show"
grep -q "tile type: png" "$T/raster.txt" || fail "pmtiles: unexpected raster header"
echo "[smoke] pmtiles show: ok"

spatula --help > /dev/null 2>&1 || spatula 2>&1 | grep -qi "spatula" || fail "spatula does not run"
echo "[smoke] spatula: ok"

rm -rf "$T"
echo "[smoke] all passed"
