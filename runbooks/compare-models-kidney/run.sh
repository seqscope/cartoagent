#!/usr/bin/env bash
# Reproduce this runbook (compare-models-kidney). The numbered sections are the steps of the README's Reproduce
# section, in the same order, with the exact parameters. Writes results/ next to this script (untracked) and
# refreshes the figures and tables in summary/ (tracked).
# Run from the repository root:   CARTOAGENT=.venv/bin/cartoagent bash runbooks/compare-models-kidney/run.sh
# About 10 minutes on a laptop the first time (the whole-Sample molecule export is cached afterwards).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$HERE/results"
SUM="$HERE/summary"
CA="${CARTOAGENT:-cartoagent}"                  # the cartoagent CLI
PY="${CARTOAGENT_PYTHON:-.venv/bin/python}"     # a Python with pandas and matplotlib (the checkout's venv)
# The Dataset, by its Alias in runbook.yaml (the Catalog s3://cartostore/data/batch=2026_05/xenium-geo-public-
# dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml); through the Runbook the commands
# read its Names tables (names/), the re-annotated names, which are DRAFT until the user approves them.
export CARTOAGENT_RUNBOOK=compare-models-kidney
D=kidney-sc
DN=--draft-names                                # every figure and caption with names says "draft names"
LAYERS=(t12-f48 scres1 xeniumranger xeniumranger-cell)   # the three models; Xenium Ranger twice (pixels, cells)
SCORED=("${LAYERS[@]}" t12-f24)                          # + the 24-factor LDA, a matched-resolution check
# Model-free ROI signatures: podocyte proxies + glomerular capillary genes; pan-immune genes
GLOM_GENES=PDPN,GPRC5A,SNCA,IGF1,EGFL7,RAMP2,CD34,PECAM1,ECSCR
IMM_GENES=PTPRC,TRAC,CD3E,CD3D,CD2,CD247,IL7R,CCR7,CD4,CD8A,MS4A1,CD79A,CD19,BANK1,TCL1A,MZB1,TNFRSF17,FKBP11,CD68,CD163,CD14,MRC1,FCGR3A,IRF8,CXCR4,GZMK,GZMA,NKG7,CYTIP,GPR183,CD27,LY86,SELL
mkdir -p "$OUT"/{info,roi,tables,pb,crosstab,markers,similarity,maps,scores,figures} "$SUM"

# 1. The Dataset: models, layers, and the Catalog's factor names (AI aliases: the OLD names)
"$CA" info "$D" > "$OUT/info/models.txt"
for M in t12-f48 t12-f24 scres1; do
  "$CA" info "$D" -m "$M" --factors --top 8 > "$OUT/info/$M.factors.txt"
done
"$CA" info "$D" --factors xeniumranger-cell --top 8 > "$OUT/info/xeniumranger.factors.txt"

# 2. The glomeruli, from marker genes alone (no model): podocyte proxies + glomerular capillary genes
"$CA" roi detect -d "$D" -m t12-f48 --target genes -g "$GLOM_GENES" --shape circle --sigma 12 --min-frac 0.15 \
  --min-density 0.1 --min-mass 300 --min-radius 30 --max-radius 150 --name glom -o "$OUT/roi/glom"
GLOM="$OUT/roi/glom.rois.geojson"                      # the 5 glomeruli

# 3. The infiltrate, from 33 pan-immune genes (no model), in the middle of the section
"$CA" roi detect -d "$D" -m t12-f48 --target genes -g "$IMM_GENES" --shape blob --sigma 20 --min-frac 0.2 \
  --min-radius 60 --min-mass 2000 --bbox 500,3800,1800,5600 --name infiltrate -o "$OUT/roi/infiltrate"
INF="$OUT/roi/infiltrate.infiltrate_01.geojson"        # the infiltrate in the middle (infiltrate_02 is not used)
REGION_OF=glom_01=glomeruli,glom_02=glomeruli,glom_03=glomeruli,glom_04=glomeruli,glom_05=glomeruli,infiltrate_01=infiltrate

# 3b. Re-annotate every layer without the Catalog's names (skills/annotate-factors). The evidence is computed here;
#     the Annotator (a Claude Code agent that never saw the old names) wrote annotations/<layer>.annotations.json
#     and an independent Verifier wrote annotations/<layer>.batchNN.review.json -> <layer>.verdicts.tsv; those two
#     agent steps are recorded, not re-run. apply_verdicts.py carries the Verifier's corrections (final) into the
#     annotation, and `annotate apply --names-out` writes the DRAFT rows of the Names tables in names/.
mkdir -p "$OUT/annotate"
for L in t12-f48 t12-f24 xeniumranger scres1; do
  MODE=(); [ "$L" = scres1 ] && MODE=(--mode cell_type)       # projected snRNA-seq cell types
  "$CA" annotate evidence "$D" -l "$L" ${MODE[@]+"${MODE[@]}"} --organism human --tissue "kidney (IgA nephropathy study)" \
    -r glomeruli="$GLOM" -r infiltrate="$INF" -o "$OUT/annotate/$L"
  "$PY" "$HERE/apply_verdicts.py" "$HERE/annotations/$L"
  "$CA" annotate apply "$HERE/annotations/$L.verified.annotations.json" --evidence "$OUT/annotate/$L.evidence.json" \
    -o "$OUT/annotate/$L.verified" --annotator "Claude Code agent (Annotator) + Verifier corrections" \
    --names-out "$HERE/names/kidney-sc.$L.tsv"
done
"$PY" "$HERE/names_compare.py" --layer t12-f48="$OUT/annotate/t12-f48" --layer t12-f24="$OUT/annotate/t12-f24" \
  --layer xeniumranger="$OUT/annotate/xeniumranger" --layer scres1="$OUT/annotate/scres1" \
  --curated "$HERE/names-changes.tsv" --out "$OUT/tables/annotations"

# 4. The overview figure: the section with the ROIs
"$CA" roi show -d "$D" -m t12-f48 --map raster --roi "$GLOM" --roi "$INF" --orient rot90 -o "$OUT/roi/overview"

# 5. Composition and coverage of each region in each layer (top label per molecule)
"$CA" composition -d "$D" --roi "$GLOM" --roi "$INF" --layers "$(IFS=,; echo "${SCORED[*]}")" --hard $DN \
  -o "$OUT/tables/regions"

# 6. Gene x label pseudobulk per layer and ROI, and of the whole section (for the glomerular gene enrichment)
for L in "${SCORED[@]}"; do
  "$CA" pseudobulk -d "$D" --roi "$GLOM" --roi "$INF" -l "$L" --hard -o "$OUT/pb/$L"
done
"$CA" pseudobulk -d "$D" -l t12-f48 --hard -o "$OUT/pb/t12-f48.whole"

# 7. (i) Gene enrichment of the glomeruli (summed over labels: no model), then the marker-set scores
glom_files() { local L=$1; echo "$OUT/pb/$L.glom_01.pseudobulk.tsv,$OUT/pb/$L.glom_02.pseudobulk.tsv,$OUT/pb/$L.glom_03.pseudobulk.tsv,$OUT/pb/$L.glom_04.pseudobulk.tsv,$OUT/pb/$L.glom_05.pseudobulk.tsv"; }
"$PY" "$HERE/score.py" enrich --region-pb $(glom_files t12-f48 | tr , ' ') \
  --whole-pb "$OUT/pb/t12-f48.whole.pseudobulk.tsv" --out "$OUT/scores/glomeruli"
PBG=(); PBI=()
for L in "${SCORED[@]}"; do
  PBG+=(--pb "$L=$(glom_files "$L")"); PBI+=(--pb "$L=$OUT/pb/$L.infiltrate_01.pseudobulk.tsv")
done
"$PY" "$HERE/score.py" markers --markers "$HERE/markers.tsv" --region glomeruli "${PBG[@]}" \
  --names "$OUT/tables/regions.composition.tsv" --out "$OUT/scores/glomeruli"
"$PY" "$HERE/score.py" markers --markers "$HERE/markers.tsv" --region infiltrate "${PBI[@]}" \
  --names "$OUT/tables/regions.composition.tsv" --out "$OUT/scores/infiltrate"

# 8. (ii) Pixel-level agreement: every pair of layers, molecule by molecule (top label)
for P in t12-f48:scres1 t12-f48:xeniumranger scres1:xeniumranger t12-f48:xeniumranger-cell \
         scres1:xeniumranger-cell xeniumranger:xeniumranger-cell; do
  A=${P%%:*}; B=${P#*:}
  "$CA" crosstab -d "$D" --roi "$GLOM" --roi "$INF" --a "$A" --b "$B" --hard -o "$OUT/crosstab/$A.$B"
done
"$PY" "$HERE/score.py" agreement --crosstab "$OUT"/crosstab/*.crosstab.tsv --group "$REGION_OF" \
  --out "$OUT/scores/pairs"

# 9. Gene programs: the genes that mark each label inside each region (punkst de-chisq, label vs the rest)
for L in "${SCORED[@]}"; do
  "$CA" pseudobulk -d "$D" --roi "$GLOM" -l "$L" --hard --pool -o "$OUT/pb/$L.glomeruli"
  "$CA" markers -d "$D" -l "$L" --pseudobulk "$OUT/pb/$L.glomeruli.pseudobulk.tsv" --top 8 \
    -o "$OUT/markers/$L.glomeruli"
  "$CA" markers -d "$D" -l "$L" --roi "$INF" --top 8 -o "$OUT/markers/$L.infiltrate"
done

# 10. Factor profiles compared directly (gene distributions on the measured panel; no spatial information)
for P in t12-f48:scres1 t12-f48:xeniumranger scres1:xeniumranger; do
  A=${P%%:*}; B=${P#*:}
  "$CA" compare-models -d "$D" --models "$A,$B" --genes panel -o "$OUT/similarity/$A.$B"
done

# 11. Maps. Glomerulus glom_05 (the largest): each layer's best label (step 7) for podocytes (vermillion),
#     glomerular endothelium (blue) and the mesangial candidate set (green); every other label grey.
#     Infiltrate: t12-f48's immune factors and programs in distinct colours; the single immune label of the
#     other layers in pink; every other label grey.
G5="$OUT/roi/glom.glom_05.geojson"
GREY='#3a3a3a'
ROLE='#D55E00,#0072B2,#009E73'
draw() { "$CA" draw factors -d "$D" --top-only --others "$GREY" $DN "$@"; }
draw -l t12-f48 --roi "$G5" --pad 25 --channels 31,5,27 --colors "$ROLE" -o "$OUT/maps/glom_05-t12"
draw -l scres1 --roi "$G5" --pad 25 --channels 17,25,19 --colors "$ROLE" -o "$OUT/maps/glom_05-sc"
draw -l xeniumranger --roi "$G5" --pad 25 --channels 12,19,22 --colors "$ROLE" -o "$OUT/maps/glom_05-xr"
draw -l xeniumranger-cell --roi "$G5" --pad 25 --channels 12,19,22 --colors "$ROLE" -o "$OUT/maps/glom_05-xrc"
draw -l t12-f48 --roi "$INF" --pad 10 --channels 13,22,43,17,23,15,10,37,25,38,40,20 \
  --colors '#E69F00,#D55E00,#F0E442,#0072B2,#56B4E9,#009E73,#7FD8B6,#1B7837,#FFFFFF,#9F8FEF,#AA0000,#8C564B' \
  -o "$OUT/maps/infiltrate-t12"
draw -l scres1 --roi "$INF" --pad 10 --channels 29 --colors '#FF66CC' -o "$OUT/maps/infiltrate-sc"
draw -l xeniumranger --roi "$INF" --pad 10 --channels 23 --colors '#FF66CC' -o "$OUT/maps/infiltrate-xr"
draw -l xeniumranger-cell --roi "$INF" --pad 10 --channels 23 --colors '#FF66CC' -o "$OUT/maps/infiltrate-xrc"
TITLES="t12-f48 (pixels),snRNA-seq scres1 (pixels),Xenium Ranger (pixel decode),Xenium Ranger (cells)"
"$CA" plot panel "$OUT/maps/glom_05-t12.t12-f48.png" "$OUT/maps/glom_05-sc.scres1.png" \
  "$OUT/maps/glom_05-xr.xeniumranger.png" "$OUT/maps/glom_05-xrc.xeniumranger-cell.png" -d "$D" --ncol 4 $DN \
  --titles "$TITLES" --label-mode K:name --title "glom_05 (draft names)" \
  --legend "t12-f48:$OUT/maps/glom_05-t12.factors.legend.tsv:31,5,27" \
  --legend "scres1:$OUT/maps/glom_05-sc.factors.legend.tsv:17,25,19" \
  --legend "xeniumranger:$OUT/maps/glom_05-xr.factors.legend.tsv:12,19,22" -o "$OUT/figures/glom_05.panel"
"$CA" plot panel "$OUT/maps/infiltrate-t12.t12-f48.png" "$OUT/maps/infiltrate-sc.scres1.png" \
  "$OUT/maps/infiltrate-xr.xeniumranger.png" "$OUT/maps/infiltrate-xrc.xeniumranger-cell.png" -d "$D" --ncol 4 $DN \
  --titles "$TITLES" --label-mode K:name --title "infiltrate_01 (draft names)" \
  --legend "t12-f48:$OUT/maps/infiltrate-t12.factors.legend.tsv:13,22,43,17,23,15,10,37,25,38,40,20" \
  --legend "scres1:$OUT/maps/infiltrate-sc.factors.legend.tsv:29" \
  --legend "xeniumranger:$OUT/maps/infiltrate-xr.factors.legend.tsv:23" -o "$OUT/figures/infiltrate.panel"

# 11b. A magnified field of glom_05 (60 x 60 µm at 0.5 µm per pixel): t12-f48's three labels beside the transcripts
#      of two marker genes per label in the same colours, with the glom_05 map of step 11 as locator.
#      Display item glom_05-zoom; its legend is items/glom_05-zoom/glom_05-zoom.caption.md.
ZBOX=1355,1995,1415,2055
"$CA" draw factors -d "$D" -l t12-f48 --top-only --channels 31,5,27 --colors "$ROLE" --others "$GREY" $DN \
  --bbox "$ZBOX" --scale 0.5 --fill-empty 2 -o "$OUT/maps/glom_05-zoom-t12"
"$CA" draw genes -d "$D" -g PDPN,GPRC5A,EGFL7,RAMP2,IL1RL1,CRHBP \
  --colors '#D55E00,#D55E00,#0072B2,#0072B2,#009E73,#009E73' --density-background --background-max 0.35 \
  --bbox "$ZBOX" --scale 0.5 -o "$OUT/maps/glom_05-zoom-genes"
"$CA" plot panel "$OUT/maps/glom_05-zoom-t12.t12-f48.png" "$OUT/maps/glom_05-zoom-genes.genes.png" -d "$D" --ncol 2 $DN \
  --overview "$OUT/maps/glom_05-t12.t12-f48.png" --label-mode K:name \
  --titles "t12-f48 factors (pixels),Transcripts of six marker genes" --title "glom_05, magnified (draft names)" \
  --legend "t12-f48:$OUT/maps/glom_05-zoom-t12.factors.legend.tsv:31,5,27" \
  --legend "genes:$OUT/maps/glom_05-zoom-genes.genes.legend.tsv" --legend-title "t12-f48 (draft names)" \
  --legend-title "Marker genes (transcripts)" -o "$OUT/figures/glom_05.zoom"

# 12. Flows of molecules between the labels of the three models, per region (top label per molecule), with the
#     factor number on every node (K:name)
SK=(--layers scres1,t12-f48,xeniumranger-cell --titles "snRNA-seq (scres1),t12-f48,Xenium Ranger cells" --hard
    --min-node 0.02 --label-mode K:name --name-genes 1 --width 230 --height 85 $DN)
"$CA" sankey -d "$D" --roi "$GLOM" --pool glomeruli "${SK[@]}" --title "Glomeruli (5 ROIs pooled; draft names)" \
  -o "$OUT/figures/glomeruli"
"$CA" sankey -d "$D" --roi "$INF" "${SK[@]}" --title "Immune infiltrate (draft names)" -o "$OUT/figures/infiltrate"

# 12b. Marker dot plots: each method's labels (rows) x the marker sets of markers.tsv (columns); dot area ~
#      sqrt(share of the gene's molecules the label holds within its method), colour = log2 enrichment vs the
#      method's other labels (punkst de-chisq where reported)
GT_G="Podocyte:PDPN,GPRC5A,SNCA,IGF1;Glomerular endothelium:EGFL7,RAMP2,CD34,PECAM1,ECSCR,SOX18,ERG,CLEC14A,BTNL9"
GT_G+=";Mesangial (candidate):PDGFRB,IL1RL1,TBX3,INMT,CRHBP;Tubule:GATM,NAT8,UMOD,AQP2,EPCAM;Immune:PTPRC,CD14,CD163,TRAC,MS4A1"
"$CA" plot dotplot -d "$D" $DN --label-mode K:name --name-genes 2 \
  --block "t12-f48=t12-f48:$OUT/pb/t12-f48.glomeruli.pseudobulk.tsv:$OUT/markers/t12-f48.glomeruli.markers.tsv" \
  --block "snRNA-seq (scres1)=scres1:$OUT/pb/scres1.glomeruli.pseudobulk.tsv:$OUT/markers/scres1.glomeruli.markers.tsv" \
  --block "Xenium Ranger cells=xeniumranger-cell:$OUT/pb/xeniumranger-cell.glomeruli.pseudobulk.tsv:$OUT/markers/xeniumranger-cell.glomeruli.markers.tsv" \
  --rows t12-f48:31,27,5,others --rows "snRNA-seq (scres1):17,24,25,19,others" \
  --rows "Xenium Ranger cells:12,22,19,17,10,others" --genes "$GT_G" \
  --title "Glomeruli (5 ROIs): marker genes by label (draft names)" -o "$OUT/figures/glomeruli"
GT_I="T cell:TRAC,CD3E,CD2,IL7R,CCR7;Cytotoxic T / NK:CD8A,GZMK,GZMA,NKG7,GNLY,KLRD1;Treg:FOXP3,CTLA4"
GT_I+=";B cell:MS4A1,CD79A,CD19,BANK1,TCL1A;Plasma cell:MZB1,TNFRSF17,DERL3,PRDM1;Macrophage / monocyte:CD68,CD163,CD14,MRC1,FCGR3A,VSIG4"
GT_I+=";Dendritic cell:CD1C,FCER1A,CLEC10A,LAMP3;pDC:LILRA4,PLD4;Mast cell:CPA3,MS4A2;Proliferation:MKI67,TOP2A;IFN-gamma:CXCL9,CXCL10;Stroma:CCL19,C7,PDGFRA"
"$CA" plot dotplot -d "$D" $DN --label-mode K:name --name-genes 2 \
  --block "t12-f48=t12-f48:$OUT/pb/t12-f48.infiltrate_01.pseudobulk.tsv:$OUT/markers/t12-f48.infiltrate.markers.tsv" \
  --block "snRNA-seq (scres1)=scres1:$OUT/pb/scres1.infiltrate_01.pseudobulk.tsv:$OUT/markers/scres1.infiltrate.markers.tsv" \
  --block "Xenium Ranger cells=xeniumranger-cell:$OUT/pb/xeniumranger-cell.infiltrate_01.pseudobulk.tsv:$OUT/markers/xeniumranger-cell.infiltrate.markers.tsv" \
  --rows t12-f48:13,22,43,40,17,23,10,15,37,25,41,38,20,others --rows "snRNA-seq (scres1):29,9,19,16,others" \
  --rows "Xenium Ranger cells:23,15,2,10,others" --genes "$GT_I" \
  --title "Immune infiltrate: marker genes by label (draft names)" -o "$OUT/figures/infiltrate"

# 12c. Marker shares: which label of each layer receives each marker set's molecules. The matching labels in
#      marker-sets.<region>.tsv are those whose (draft) name names the cell type; a label that names several
#      types (one catch-all immune label) matches each of them
for R in glomeruli infiltrate; do
  [ "$R" = glomeruli ] && ROI_R="$GLOM" || ROI_R="$INF"
  "$CA" composition -d "$D" --roi "$ROI_R" --layers t12-f48,scres1,xeniumranger,xeniumranger-cell $DN \
    --gene-sets "$HERE/marker-sets.$R.tsv" -o "$OUT/tables/$R"
  "$CA" plot marker-shares "$OUT/tables/$R.marker-shares.tsv" -d "$D" $DN --label-mode K:name --name-genes 2 \
    --legend-ncol 2 -o "$OUT/figures/$R"
done

# 12d. Crosstab dot plots of t12-f48 against the other two models, in glom_05 and the infiltrate
for B in scres1 xeniumranger-cell; do for R in glom_05 infiltrate_01; do
  "$CA" plot crosstab "$OUT/crosstab/t12-f48.$B.crosstab.tsv" -d "$D" $DN --style dot --roi "$R" --bars top,right \
    --others --coverage --label-mode K:name --name-genes 1 --min-share 0.01 \
    --title "$R: t12-f48 x $B (draft names)" -o "$OUT/figures/$R.t12-f48.$B"
done; done

# 12e. Where t12-f48 factor 31 sits in the glomeruli: radial profiles around each detected glomerulus
mkdir -p "$OUT/radial"
while IFS=$'\t' read -r ID KIND CX CY RAD _; do
  [ "$ID" = roi_id ] && continue
  H=$("$PY" -c "print(round($RAD + 60))")
  BB=$("$PY" -c "print(','.join(str(round(v)) for v in ($CX-$H, $CY-$H, $CX+$H, $CY+$H)))")
  "$CA" extract -d "$D" -l t12-f48 --bbox "$BB" -o "$OUT/radial/$ID"
done < "$OUT/roi/glom.rois.tsv"
"$PY" "$HERE/radial.py" --rois "$OUT/roi/glom.rois.tsv" --extract "$OUT/radial" \
  --series "t12-f48 31 (podocyte-like)=K:31" --series "t12-f48 27 (tuft program)=K:27" \
  --series "t12-f48 5 (capillary endothelium)=K:5" --series "PDPN, GPRC5A, SNCA, IGF1 genes=G:PDPN,GPRC5A,SNCA,IGF1" \
  --series "IL1RL1, CRHBP, TBX3 genes=G:IL1RL1,CRHBP,TBX3" --out "$OUT/radial/glomeruli"
"$CA" roi show -d "$D" -m t12-f48 -k 31,27 --colors '#D55E00,#0072B2' --others '#2a2a2a' --roi "$GLOM" \
  --orient rot90 $DN -o "$OUT/radial/k31-overview"

# 13. The Summary: the figures (lossless WebP) and tables the README shows
"$CA" report image "$OUT/roi/overview.overview.png" "$SUM/regions.webp"
"$CA" report image "$OUT/figures/glom_05.panel.png" "$SUM/glomerulus-maps.webp"
"$CA" report image "$OUT/figures/infiltrate.panel.png" "$SUM/infiltrate-maps.webp"
"$CA" report image "$OUT/scores/glomeruli.scores.png" "$SUM/glomeruli-scores.webp"
"$CA" report image "$OUT/scores/infiltrate.scores.png" "$SUM/infiltrate-scores.webp"
"$CA" report image "$OUT/figures/glomeruli.sankey.png" "$SUM/glomeruli-flows.webp"
"$CA" report image "$OUT/figures/infiltrate.sankey.png" "$SUM/infiltrate-flows.webp"
for R in glomeruli infiltrate; do
  "$CA" report image "$OUT/figures/$R.dotplot.png" "$SUM/$R-dotplot.webp"
  "$CA" report image "$OUT/figures/$R.marker-shares.png" "$SUM/$R-marker-shares.webp"
done
for R in glom_05 infiltrate_01; do for B in scres1 xeniumranger-cell; do
  "$CA" report image "$OUT/figures/$R.t12-f48.$B.crosstab.png" "$SUM/$R-crosstab-$B.webp"
done; done
"$CA" report image "$OUT/radial/glomeruli.radial.png" "$SUM/k31-radial.webp"
"$CA" report image "$OUT/radial/k31-overview.overview.png" "$SUM/k31-overview.webp"
for F in glomeruli.enrichment glomeruli.scores glomeruli.summary glomeruli.per-roi-f1 infiltrate.scores \
         infiltrate.summary pairs.agreement pairs.best-match; do
  cp "$OUT/scores/$F.tsv" "$SUM/$F.tsv"
done
for P in t12-f48.scres1 t12-f48.xeniumranger scres1.xeniumranger; do
  cp "$OUT/similarity/$P.compare-models.matched.tsv" "$SUM/similarity.$P.tsv"
done
cp "$OUT/roi/glom.rois.tsv" "$SUM/glomeruli.rois.tsv"
cp "$OUT/roi/infiltrate.rois.tsv" "$SUM/infiltrate.rois.tsv"
cp "$OUT/tables/regions.composition.tsv" "$SUM/regions.composition.tsv"
cp "$OUT/tables/annotations.names-compare.tsv" "$SUM/annotations.old-vs-new.tsv"
cp "$OUT/tables/annotations.names-counts.tsv" "$SUM/annotations.counts.tsv"
for R in glomeruli infiltrate; do   # the Sankey data without its "files" block (absolute output paths of this machine)
  "$PY" -c 'import json,sys; d=json.load(open(sys.argv[1])); d.pop("files", None); json.dump(d, open(sys.argv[2], "w"), indent=1)' \
    "$OUT/figures/$R.sankey.json" "$SUM/$R.sankey.json"
done
cp "$OUT/radial/glomeruli.radial.tsv" "$OUT/radial/glomeruli.radial-zones.tsv" "$SUM/"
for R in glomeruli infiltrate; do cp "$OUT/tables/$R.marker-shares.tsv" "$SUM/"; done
cp "$HERE/markers.tsv" "$SUM/markers.tsv"

# 14. The Summary page: summary/report.html from summary/report.yaml (numbers re-read from the TSVs above)
"$CA" report check --runbook compare-models-kidney --numbers
"$CA" report build --runbook compare-models-kidney
