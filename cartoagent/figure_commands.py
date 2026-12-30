"""Which command makes which figure or table: one list, keyed by the words a scientist uses.

The list (ROWS) is the single source of
- `cartoagent agents figures` (text, `--markdown`, `--json`),
- the table of the core skill (skills/cartoagent/SKILL.md, between the two marker comments BEGIN / END; the text
  there must equal `markdown_block()`, tests/test_figure_commands.py),
- the `example:` lines that end the `--help` of every command on the list (EXAMPLES, attached with
  `help_example(command)` where the command's parser is made).

A row: `ask` (the request in plain words), `steps` (the commands in the order they run; a step that is a tuple
gives alternatives), `skill` (the skill that holds the worked recipe), `example` (one line with placeholders) and,
where a figure can be drawn again from its own table, `redraw` (that line, written to another prefix). Placeholders are upper case: DS (a Dataset: an Alias of the Runbook, a CartoStore id, or a Catalog
path or URL), ROI.geojson / ROIS.geojson (one or several regions), LAYER, MODEL, OUT (an output prefix).

This module imports nothing heavy: every command module reads it while the parser is built.
"""

from __future__ import annotations

import argparse
import re

BEGIN = "<!-- figure-commands:begin (written by `cartoagent agents figures --markdown`; do not edit by hand) -->"
END = "<!-- figure-commands:end -->"

HEADING = "Which command makes which figure or table"
RULE = ("A figure or table on this list is made with its command. A saved script is only for work that no "
        "command does.")
HELP_HINT = "The `--help` of each command ends with an example; put your own names in place of DS and OUT."

ROWS = [
    {"id": "marker-dotplot",
     "ask": "dot plot of marker genes by label, for one or several models (layers) in a region",
     "steps": ["pseudobulk --hard --pool", "markers --pseudobulk", "plot dotplot"],
     "skill": "marker-dotplot",
     "example": "cartoagent plot dotplot -d DS --block 'TITLE=LAYER:OUT.pseudobulk.tsv:OUT.markers.tsv' "
                "--rows 'TITLE:12,31,others' --genes 'THEME:GENE1,GENE2' -o OUT",
     "redraw": "cartoagent plot dotplot --tidy OUT.dotplot.tsv --cell-mm 3.2 -o OUT.wide"},
    {"id": "top-markers",
     "ask": "top marker genes of one layer, picked by rank (dot plot or heatmap); to choose the genes yourself "
            "or to show several models, use the row above",
     "steps": ["markers", "plot markers"],
     "skill": "characterize-programs",
     "example": "cartoagent plot markers OUT.markers.tsv --pseudobulk OUT.pseudobulk.tsv -d DS --top 5 -o OUT"},
    {"id": "crosstab-table",
     "ask": "crosstab: a table of how the labels of two layers overlap, per region or for several regions "
            "together, with two agreement numbers (NMI, ARI)",
     "steps": ["crosstab"],
     "skill": "compare-annotations",
     "example": "cartoagent crosstab -d DS -r ROIS.geojson -a LAYER_A -b LAYER_B --hard --pool NAME -o OUT"},
    {"id": "crosstab-figure",
     "ask": "crosstab figure: heatmap, or dot plot with share bars",
     "steps": ["crosstab", "plot crosstab --style dot"],
     "skill": "compare-annotations",
     "example": "cartoagent plot crosstab OUT.crosstab.tsv -d DS --style dot --bars top --coverage "
                "--titles 'NAME_A,NAME_B' -o OUT"},
    {"id": "flows",
     "ask": "flows between the labels of two or three layers (Sankey): one figure per region, or one for "
            "several regions together",
     "steps": ["sankey"],
     "skill": "compare-annotations",
     "example": "cartoagent sankey -d DS -r ROIS.geojson -l LAYER_A,LAYER_B,LAYER_C --hard --pool NAME -o OUT"},
    {"id": "composition-table",
     "ask": "composition: the share of each label in a region, with the coverage",
     "steps": ["composition"],
     "skill": "compare-annotations",
     "example": "cartoagent composition -d DS -r ROIS.geojson -l LAYER_A,LAYER_B -o OUT"},
    {"id": "composition-bars",
     "ask": "stacked bars of composition, per region and layer; or of a crosstab, one bar per label of the first "
            "layer",
     "steps": ["composition", "plot composition"],
     "skill": "compare-annotations",
     "example": "cartoagent plot composition OUT.composition.tsv -d DS --missing -o OUT"},
    {"id": "marker-shares",
     "ask": "marker shares: which labels receive the molecules of known marker genes",
     "steps": ["composition --gene-sets", "plot marker-shares"],
     "skill": "compare-annotations",
     "example": "cartoagent plot marker-shares OUT.marker-shares.tsv -o OUT"},
    {"id": "marker-ceiling",
     "ask": "marker ceiling: the largest marker share any labelling could reach",
     "steps": ["marker-ceiling", "plot ceiling"],
     "skill": "compare-annotations",
     "example": "cartoagent plot ceiling OUT.ceiling.tsv -o OUT"},
    {"id": "neighbours-table",
     "ask": "do two labels sit next to each other (co-localize, neighbourhood): a table of label pairs within a "
            "radius, per region, against a spatial null",
     "steps": ["coloc"],
     "skill": "characterize-programs",
     "example": "cartoagent coloc -d DS -m MODEL -r ROIS.geojson -k all --soft --radii 7,15,30 -o OUT.soft"},
    {"id": "neighbours-figure",
     "ask": "which labels sit next to one label, region by region: a grid of partners by regions with the calls "
            "and how many regions repeat them",
     "steps": ["coloc --soft", "coloc --hard", "coloc calls", "plot coloc"],
     "skill": "characterize-programs",
     "example": "cartoagent plot coloc OUT.calls.tsv -d DS -o OUT"},
    {"id": "neighbours-crosstab",
     "ask": "which labels sit next to which, all labels at once (the co-localization matrix): one plain label x "
            "label dot plot for a disk (sphere) or a ring (shell), dot size = share of a label's neighbours, "
            "colour = log2 fold over chance; or a heatmap of the fold alone (`--style heatmap`)",
     "steps": ["coloc --contacts-table", "plot neighbours"],
     "skill": "characterize-programs",
     "example": "cartoagent plot neighbours OUT.contacts.tsv -d DS -o OUT"},
    {"id": "similarity",
     "ask": "similarity heatmap between the factors of two models",
     "steps": ["compare-models", "plot similarity"],
     "skill": "compare-models",
     "example": "cartoagent plot similarity OUT.compare-models.tsv -o OUT"},
    {"id": "de",
     "ask": "differential expression between two regions or two Samples: volcano or dot plot",
     "steps": [("de region", "de samples"), "plot de"],
     "skill": "compare-conditions",
     "example": "cartoagent plot de OUT.A_vs_B.tidy.tsv -d DS --style both -o OUT"},
    {"id": "abundance",
     "ask": "abundance of each factor across Samples: test and strip plot",
     "steps": ["da samples", "plot da"],
     "skill": "compare-conditions",
     "example": "cartoagent plot da OUT.da.tsv -o OUT"},
    {"id": "explained",
     "ask": "how much of the gene changes between two regions, or two groups of Samples, the label composition "
            "explains: a table, and a figure of the observed against the predicted change, one dot per gene",
     "steps": ["pseudobulk --samples", "explained", "plot table scatter"],
     "skill": "compare-conditions",
     "example": "cartoagent plot table scatter OUT.explained.genes.tsv --x log2fc --y log2fc_predicted "
                "--size molecules --label gene --where layer=LAYER --diagonal -o OUT"},
    {"id": "profiles",
     "ask": "profile lines: how labels or genes change along an axis in the tissue",
     "steps": ["profile axis", "plot profile"],
     "skill": "gradient-profiles",
     "example": "cartoagent plot profile OUT.profile.tsv -d DS --smooth 3 -o OUT"},
    {"id": "edge-profile",
     "ask": "how labels change with the distance from an edge (nuclei, a tumour border, a drawn region), inside and "
            "outside: shares per distance, and log2 ratios between named zones",
     "steps": ["profile edge", "plot profile"],
     "skill": "gradient-profiles",
     "example": "cartoagent plot profile OUT.edge.tsv -d DS -k MODEL:9,16 --median -o OUT"},
    {"id": "map-factors",
     "ask": "map of factors or clusters, pixel by pixel",
     "steps": ["draw factors"],
     "skill": "spatial-maps",
     "example": "cartoagent draw factors -d DS -r ROI.geojson --pad 40 --outline -l LAYER_A,LAYER_B -o OUT"},
    {"id": "map-genes",
     "ask": "map of chosen genes, one colour each",
     "steps": ["draw genes"],
     "skill": "spatial-maps",
     "example": "cartoagent draw genes -d DS -r ROI.geojson --pad 40 -g GENE1,GENE2 -o OUT"},
    {"id": "map-raster",
     "ask": "stain image of a region (DAPI, H&E)",
     "steps": ["draw raster"],
     "skill": "spatial-maps",
     "example": "cartoagent draw raster -d DS -r ROI.geojson --pad 40 --raster dapi -o OUT"},
    {"id": "map-cells",
     "ask": "map of cell outlines coloured by cluster",
     "steps": ["draw cells"],
     "skill": "spatial-maps",
     "example": "cartoagent draw cells -d DS -r ROI.geojson --pad 40 --cell-model CELL_MODEL -o OUT"},
    {"id": "map-molecules",
     "ask": "map of single molecules as points",
     "steps": ["draw molecules"],
     "skill": "spatial-maps",
     "example": "cartoagent draw molecules -d DS -r ROI.geojson -l LAYER -o OUT"},
    {"id": "map-hex",
     "ask": "hexagon map of a whole Sample, or one factor as a heat map",
     "steps": ["draw hex"],
     "skill": "spatial-maps",
     "example": "cartoagent draw hex -d DS -m MODEL --scale 5 -o OUT"},
    {"id": "map-overlay",
     "ask": "several layers in one picture: DAPI or H&E under factors, hexagons, genes or cells; the view of a "
            "Bookmark",
     "steps": ["draw overlay"],
     "skill": "spatial-maps",
     "example": "cartoagent draw overlay -d DS -r ROI.geojson --layer dapi --layer factors:MODEL -o OUT"},
    {"id": "panel",
     "ask": "several images side by side at one scale, with titles, a scale bar and legends",
     "steps": ["plot panel"],
     "skill": "display-items",
     "example": "cartoagent plot panel A.png B.png DAPI.png --titles 'Programs,Cells,DAPI' -o OUT"},
    {"id": "page",
     "ask": "one page from finished panels: rows, stacked panels, letters, US letter or another page size, margins, "
            "a figure tag, PNG / TIFF / PDF",
     "steps": ["figures compose"],
     "skill": "display-items",
     "example": "cartoagent figures compose --row A.png,B.png --row C.png --letters -o OUT"},
    {"id": "result-table",
     "ask": "a chart of any result table that no other row draws: bars, lines, forest, heatmap, volcano, box, "
            "violin, ridge, UpSet, scatter, or a dot per replicate with the median",
     "steps": ["plot table"],
     "skill": "display-items",
     "example": "cartoagent plot table points OUT.tsv --label K --value share --layer LAYER "
                "--names LAYER:NAMES.tsv -o OUT"},
    {"id": "roi-review",
     "ask": "review map of regions (ROIs) on the tissue",
     "steps": ["roi show"],
     "skill": "define-regions",
     "example": "cartoagent roi show -d DS -r ROIS.geojson --zoom -o OUT"},
]


# ---------------------------------------------------------------- examples shown at the end of --help

DS_NOTE = ("DS is the Dataset: an Alias of the Runbook, a CartoStore id, or a Catalog path or URL. Add -s SAMPLE "
           "and -m MODEL when it has several.")

DOTPLOT_LINES = [
    "cartoagent pseudobulk -d DS -r glom.rois.geojson -l t12-f48 --hard --pool -o pb/t12-f48.glom",
    "cartoagent markers -d DS -l t12-f48 --pseudobulk pb/t12-f48.glom.pseudobulk.tsv --top 0 -o mk/t12-f48.glom",
    "cartoagent plot dotplot -d DS --draft-names --label-mode K:name \\\n"
    "    --block 'Pixel programs=t12-f48:pb/t12-f48.glom.pseudobulk.tsv:mk/t12-f48.glom.markers.tsv' \\\n"
    "    --block 'Segmented cells=xeniumranger-cell:pb/xeniumranger-cell.glom.pseudobulk.tsv:"
    "mk/xeniumranger-cell.glom.markers.tsv' \\\n"
    "    --rows 'Pixel programs:31,27,5,others' --rows 'Segmented cells:12,22,19,others' \\\n"
    "    --genes 'Podocyte:PDPN,GPRC5A;Endothelium:EGFL7,PECAM1;Immune:PTPRC,CD14' -o fig/glom",
    "cartoagent plot dotplot --tidy fig/glom.dotplot.tsv --cell-mm 3.2 -o fig/glom.wide",
]
DOTPLOT_NOTE = (
    "--block computes the standard measures (dot size and colour) from each layer's gene counts table "
    "(`cartoagent pseudobulk`) and its markers table (`cartoagent markers --pseudobulk` on that same table). "
    "--tidy OUT.dotplot.tsv redraws a table that an earlier run of this command wrote, without computing "
    "anything; a table that holds other measures (for example the share of all molecules in the region) is "
    "not such a table. Write a redraw to another prefix than the first run (the last line): at the same prefix "
    "it replaces the Record that names the gene counts and markers tables. Leave out --rows to show every label. "
    "For the whole Sample from the tables the Catalog publishes (no pseudobulk, no map read): "
    "cartoagent plot dotplot -d DS --published LAYER --top 2 -o OUT.")

EXAMPLES = {
    "pseudobulk": {
        "lines": ["cartoagent pseudobulk -d DS -r ROIS.geojson -l LAYER --hard --pool -o OUT",
                  "cartoagent pseudobulk -d DS --samples all -l LAYER --hard -o OUT"],
        "note": "The first line writes OUT.pseudobulk.tsv: one gene counts table for all the ROIs together (--pool), "
                "each molecule counted for its top label (--hard). `cartoagent markers --pseudobulk` and `cartoagent "
                "plot dotplot --block` read it. The second writes one table per Sample, OUT.SAMPLE.pseudobulk.tsv, "
                "which `cartoagent explained --layer 'NAME=OUT.{sample}.pseudobulk.tsv'` reads; --pool-samples NAME "
                "adds the Samples up into one table. " + DS_NOTE},
    "markers": {
        "lines": ["cartoagent markers -d DS -l LAYER -r ROI.geojson --top 10 -o OUT",
                  "cartoagent markers -d DS -l LAYER --pseudobulk OUT.pseudobulk.tsv --top 0 -o OUT"],
        "note": "The first line tests the labels inside one ROI. The second tests a gene counts table from "
                "`cartoagent pseudobulk` (several ROIs together) and keeps every gene that passes (--top 0): "
                "this is the markers table `cartoagent plot dotplot --block` takes. " + DS_NOTE},
    "crosstab": {
        "lines": ["cartoagent crosstab -d DS -r ROIS.geojson -a LAYER_A -b LAYER_B -o OUT",
                  "cartoagent crosstab -d DS -r ROIS.geojson -a LAYER_A -b LAYER_B --hard --pool NAME -o OUT.pooled",
                  "cartoagent plot crosstab OUT.pooled.crosstab.tsv -d DS --style dot --bars top --coverage "
                  "--titles 'NAME_A,NAME_B' -o OUT.pooled",
                  "cartoagent crosstab -d DS -r ROIS.geojson -a LAYER_A -b LAYER_B --hard --genes GENE1,GENE2 "
                  "--by gene -o OUT.genes"],
        "note": "The first line writes OUT.crosstab.tsv with one block per ROI. The second puts all the ROIs "
                "together under the name NAME, each molecule counted for its top label (--hard), and once also when "
                "ROIs overlap (--count-overlaps: once per ROI). The third draws it, with plain names for the two "
                "layers. The last makes one block per gene: --by splits every region by a property of the molecule "
                "(gene, in_cell, or a measured column with cut points). Each run also prints two agreement numbers "
                "of the two layers per ROI (NMI and ARI; `nmi` and `ari` in the JSON result). " + DS_NOTE},
    "sankey": {
        "lines": ["cartoagent sankey -d DS -r ROI.geojson -l LAYER_A,LAYER_B --titles 'Cells,Pixel programs' -o OUT",
                  "cartoagent sankey -d DS -r ROIS.geojson -l LAYER_A,LAYER_B,LAYER_C --hard --pool NAME -o OUT"],
        "note": "The second line draws three layers as three columns, for all the ROIs together under the name "
                "NAME. For a figure of a set width with no blank border: --total-width-mm 180 --trim. "
                + DS_NOTE},
    "composition": {
        "lines": ["cartoagent composition -d DS -r ROIS.geojson -l LAYER_A,LAYER_B -o OUT",
                  "cartoagent plot composition OUT.composition.tsv -d DS --missing -o OUT",
                  "cartoagent composition -d DS -r ROIS.geojson -l LAYER_A,LAYER_B --gene-sets SETS.tsv -o OUT",
                  "cartoagent composition -d DS -r ROIS.geojson -l MODEL --mask CELL_MODEL-cell:2 --pool NAME "
                  "-o OUT.masked",
                  "cartoagent composition -d DS --samples all -l MODEL --sample-fields condition -o OUT.samples"],
        "note": "The first line writes OUT.composition.tsv and the second draws its stacked bars. The third "
                "writes the marker shares, OUT.marker-shares.tsv, which `cartoagent plot marker-shares` draws. "
                "The fourth counts only the molecules in cells of cluster 2, for all the ROIs together. The last "
                "puts the rows of several Samples into one table, with a column of the Sample sheet. "
                + DS_NOTE},
    "marker-ceiling": {
        "lines": ["cartoagent marker-ceiling DS -r ROIS.geojson --gene-sets SETS.tsv --layer LAYER -o OUT",
                  "cartoagent plot ceiling OUT.ceiling.tsv -o OUT"],
        "note": DS_NOTE},
    "compare-models": {
        "lines": ["cartoagent compare-models -d DS --models MODEL_A,MODEL_B -o OUT",
                  "cartoagent plot similarity OUT.compare-models.tsv -o OUT"],
        "note": "The first line writes OUT.compare-models.tsv and a first heatmap; the second redraws the "
                "heatmap with other options."},
    "coloc": {
        "lines": ["cartoagent coloc -d DS -m MODEL -r ROIS.geojson -k all --soft --radii 7,15,30 --window-um 250 "
                  "--windows-table --report-min-share 0.001 -o OUT.soft",
                  "cartoagent coloc -d DS -m MODEL -r ROIS.geojson -k all --hard --radii 7,15,30 --window-um 250 "
                  "--report-min-share 0.001 -o OUT.hard"],
        "note": "Each line writes one result block per ROI of ROIS.geojson to its OUT.*.pairs.tsv: fold = "
                "observed / expected for every pair of labels within 7, 15 and 30 um and in the rings between "
                "them. Keep -k all: the expected counts are fitted over the full table of labels, so a shorter "
                "list changes them. The second line repeats the run with one label per pixel; `cartoagent coloc "
                "calls` needs both. Add --self for one more row per label: how much it sits next to itself. "
                + DS_NOTE},
    "coloc calls": {
        "lines": ["cartoagent coloc calls OUT.soft.pairs.tsv OUT.hard.pairs.tsv --focus 12 --radius 15 "
                  "--ring 15-30 -o OUT",
                  "cartoagent coloc calls A.soft.pairs.tsv,B.soft.pairs.tsv A.hard.pairs.tsv,B.hard.pairs.tsv "
                  "--focus 12 --radius 15 -o OUT",
                  "cartoagent plot coloc OUT.calls.tsv -d DS -o OUT"],
        "note": "12 is the id of the focus label. Writes OUT.calls.tsv (focus x partner x region) and "
                "OUT.replication.tsv (focus x partner: regions with a clear call / testable regions). The second line "
                "takes two Samples in one run: a comma list of their soft tables and one of their hard tables. When "
                "they share a region name (a whole Sample is always 'all'), the regions are called SAMPLE/REGION. "
                "Combine only Samples of one joint fit or of the same external model: label K must be the same label "
                "in all."},
    "plot coloc": {
        "lines": ["cartoagent coloc calls OUT.soft.pairs.tsv OUT.hard.pairs.tsv --focus 12 --radius 15 "
                  "--ring 15-30 -o OUT",
                  "cartoagent plot coloc OUT.calls.tsv -d DS --groups 'replicated:31,5;not replicated:27,8' "
                  "--cols roi_a,roi_b,roi_c --print-width-mm 120 -o OUT",
                  "cartoagent plot coloc OUT.calls.tsv -d DS --style fold --col-labels 'roi_a=R1,roi_b=R2,roi_c=R3' "
                  "--print-width-mm 90 -o OUT.fold",
                  "cartoagent plot coloc OUT.calls.tsv -d DS --style fold --transpose --col-rotation 45 "
                  "--print-width-mm 90 --trim --title '' -o OUT.fold.byregion",
                  "cartoagent plot coloc OUT.calls.tsv -d DS --style fold --estimate-only grey --color-ticks log2 "
                  "--color-title 'log₂ fold' --no-call grey --print-width-mm 90 -o OUT.fold.log2"],
        "note": "Rows are the partners of the focus label, columns the regions. --groups sets the rows and their "
                "headers (or --rows 31,5,27 for the order alone); leave both out to show every partner. -d gives "
                "the label names and the colour chips. Also writes OUT.coloc.tsv, the cells it drew. The third "
                "line is the small figure: the fold alone as the cell fill, half a page wide, the regions "
                "shown as R1 to R3; its colour carries no interval, and the calls stay in the tables and the "
                "caption. The line after it turns that figure (--transpose: regions as rows, partners as "
                "columns), without a title and cut to what is drawn (--trim), still exactly 90 mm wide. The "
                "last line labels the colour bar of the small figure in log2 (-2 to 2, titled 'log₂ fold'), as "
                "`plot neighbours` does, and draws the cells without a call grey under one key entry; the "
                "caption says how many of them have no estimate and how many have one with too little support. "
                "Its --no-call grey draws the testable cells without a clear call in a lighter grey, with a key "
                "entry of their own ('no clear call'), so that only the clear calls are coloured; the caption "
                "counts the cells of each group and gives the rule of a clear call. To keep every testable cell "
                "coloured and set the clear calls apart instead, give --mark-clear outline (a frame inside the "
                "cell) or dot, with --mark-label for its key entry. For several Samples make one calls table of all "
                "of them (`cartoagent coloc calls` with comma lists); --col-labels 'S1/all=S1,S2/all=S2' shortens "
                "the column names."},
    "plot neighbours": {
        "lines": ["cartoagent coloc -d DS -m MODEL -r ROIS.geojson -k all --radii 7,15,30 --contacts-table -o OUT",
                  "cartoagent plot neighbours OUT.contacts.tsv -d DS -o OUT",
                  "cartoagent plot neighbours OUT.contacts.tsv -d DS --band ring:15-30 -o OUT.shell",
                  "cartoagent plot neighbours OUT.contacts.tsv -d DS --band 15,ring:15-30 --roi roi_a "
                  "--mark unsupported -o OUT.roi_a",
                  "cartoagent plot neighbours OUT.contacts.tsv -d DS --legend-pos lower-left --print-width-mm 110 "
                  "--trim -o OUT.print"],
        "note": "The first line writes OUT.contacts.tsv (--contacts-table), with the fold of each label next to "
                "itself in it. The second is the plain figure: one panel, the 15 um disk (every neighbour within "
                "15 um), every label of at least 1% of the regions, all regions together; dot size = share of "
                "the row label's neighbours, colour = log2 fold over chance, the diagonal = the label itself. "
                "The third draws the shell from 15 to 30 um instead. The fourth is one region with the disk "
                "and the shell side by side, cells with too few pairs as empty rings with a slash. The fifth "
                "is the plain figure for print: the two keys in the empty corner under the row names instead "
                "of at the right (a warning says so when they do not fit there, and they stay at the right), "
                "exactly 110 mm wide with no blank border. Further "
                "options (--by-roi, --summary median, --mark ci, --style heatmap with --lower, --layout full) "
                "are in the help above. For the hard-label figure run both lines with --hard; to give it the "
                "order of the first, add --rows @OUT.neighbours.tsv:a (the table the first figure wrote). "
                + DS_NOTE},
    "de region": {
        "lines": ["cartoagent de region -d DS -r A.geojson -r B.geojson -o OUT",
                  "cartoagent plot de OUT.A_vs_B.tidy.tsv -d DS --style both -o OUT"],
        "note": DS_NOTE},
    "de samples": {
        "lines": ["cartoagent de samples -d DS --samples SAMPLE_A,SAMPLE_B -o OUT",
                  "cartoagent plot de OUT.SAMPLE_A_vs_SAMPLE_B.tidy.tsv -d DS --style both -o OUT"],
        "note": None},
    "da samples": {
        "lines": ["cartoagent da samples DS -l MODEL --group-by FIELD --order A,B -o OUT",
                  "cartoagent plot da OUT.da.tsv -o OUT"],
        "note": None},
    "profile axis": {
        "lines": ["cartoagent profile axis -d DS --axis-file AXIS.geojson --band 150 -o OUT",
                  "cartoagent plot profile OUT.profile.tsv -d DS --smooth 3 -o OUT"],
        "note": DS_NOTE},
    "profile edge": {
        "lines": ["cartoagent roi from-cells -d DS --boundaries NUCLEI.parquet --cell-model CELL_MODEL -r ROIS.geojson "
                  "--margin 20 --one-file -o OUT",
                  "cartoagent profile edge -d DS --structure-file OUT.rois.geojson -l MODEL -r ROIS.geojson "
                  "--bins=-3:16:1 --zones in=-3:0,rim=1:4 --compare in/rim -o OUT",
                  "cartoagent profile edge -d DS --structure-labels CELL_MODEL-cell:4 --params RULE.yaml -l MODEL "
                  "--units hexagons --bins=-150:400:25 --zones core=-150:-50,edge=-50:50 --compare edge/core "
                  "--exclude-labels MODEL:4,21 -o OUT",
                  "cartoagent profile edge -d DS --structure-file OUT.edge.structure.geojson --grid 6.25 -l MODEL "
                  "--units hexagons --bins=-150:400:25 --zones core=-150:-50,edge=-50:50 --compare edge/core "
                  "--exclude-labels MODEL:4,21 -o OUT2",
                  "cartoagent plot profile OUT.edge.tsv -d DS -k MODEL:9,16 --median -o OUT"],
        "note": "The first line turns the platform's nucleus outlines into structures: give the same regions to it "
                "and to the second line. The third makes the structure from the cells of one cluster: the four values "
                "of its rule (--structure-sigma, --structure-min-fraction, --tissue-min-density, "
                "--structure-min-area) have no default, so give them or a Parameter file and look at the map "
                "OUT.edge.map.png. The fourth gives the outlines of the third back, after a correction by hand; give "
                "--grid the value that the third printed. The numbers in --bins and --zones are examples too. "
                "Absolute shares (of all labels) are always written; --exclude-labels or --within adds the relative "
                "ones beside them. "
                + DS_NOTE},
    "explained": {
        "lines": ["cartoagent explained --layer 'programs=OUT.{sample}.{region}.pseudobulk.tsv' --samples S1,S2,S3 "
                  "--contrast A,B --min-molecules 10 -o OUT",
                  "cartoagent explained --layer 'programs=OUT.{sample}.pseudobulk.tsv' --sample-sheet SHEET.tsv "
                  "--group-by condition --contrast control,disease --min-molecules 10 -o OUT",
                  "cartoagent plot table scatter OUT.explained.genes.tsv --x log2fc --y log2fc_predicted "
                  "--size molecules --label gene --max-labels 6 --where layer=programs --where contrast=A_vs_B "
                  "--diagonal -o OUT"],
        "note": "The first line compares regions in several Samples, the second groups of Samples; `cartoagent "
                "pseudobulk --samples` writes the tables. 10 is an example: --min-molecules has no default. Read "
                "the log2 change left first: explained is squared, so half of a change left reads 75 %."},
    "draw factors": {
        "lines": ["cartoagent draw factors -d DS -r ROI.geojson --pad 40 --outline -l LAYER_A,LAYER_B -o OUT",
                  "cartoagent draw factors -d DS -l LAYER --bbox X0 Y0 X1 Y1 --mask-roi ROI.geojson "
                  "--pixel-mode majority -o OUT"],
        "note": "One map per layer, each with its legend. The second line draws only what lies inside the "
                "polygon, in the frame X0 Y0 X1 Y1, each pixel in the colour of its most frequent label. "
                + DS_NOTE},
    "draw genes": {
        "lines": ["cartoagent draw genes -d DS -r ROI.geojson --pad 40 -g GENE1,GENE2 --density-background -o OUT"],
        "note": DS_NOTE},
    "draw cells": {
        "lines": ["cartoagent draw cells -d DS -r ROI.geojson --pad 40 --cell-model CELL_MODEL -o OUT"],
        "note": DS_NOTE},
    "draw hex": {
        "lines": ["cartoagent draw hex -d DS -m MODEL --scale 5 -o OUT",
                  "cartoagent draw hex -d DS -m MODEL --heat 12 -o OUT"],
        "note": "The first line draws the whole Sample at 5 µm per pixel; the second draws factor 12 alone as "
                "a heat map. " + DS_NOTE},
    "draw raster": {
        "lines": ["cartoagent draw raster -d DS -r ROI.geojson --pad 40 --raster dapi -o OUT"],
        "note": "`cartoagent raster show` lists the stain images a Sample has. " + DS_NOTE},
    "draw overlay": {
        "lines": ["cartoagent draw overlay -d DS -r ROI.geojson --layer dapi --layer factors:MODEL -o OUT",
                  "cartoagent draw overlay -d DS --bbox X0 Y0 X1 Y1 --layer dapi --layer cells "
                  "--layer genes:GENE1+GENE2 -o OUT",
                  "cartoagent draw overlay --from SETTINGS.bookmark.yaml -o OUT"],
        "note": "Layers are listed bottom to top. The first line draws DAPI under the factors of MODEL, the second "
                "DAPI, cell boundaries and two genes, the third what a Bookmark settings file or Bookmark file "
                "shows in CartoScope. Read OUT.overlay.caption.md with the figure. " + DS_NOTE},
    "draw molecules": {
        "lines": ["cartoagent draw molecules -d DS -r ROI.geojson -l LAYER -o OUT",
                  "cartoagent draw molecules -d DS --density --scale 5 -o OUT"],
        "note": "The first line colours each molecule by its label; the second draws how dense the molecules "
                "are over the whole Sample. " + DS_NOTE},
    "roi show": {
        "lines": ["cartoagent roi show -d DS -r ROIS.geojson -o OUT",
                  "cartoagent roi show -d DS -r ROIS.geojson -k 12,31 --zoom -o OUT"],
        "note": "The second line shows only the area around the ROIs and highlights factors 12 and 31. "
                + DS_NOTE},
    "plot composition": {
        "lines": ["cartoagent composition -d DS -r ROIS.geojson -l LAYER_A,LAYER_B -o OUT",
                  "cartoagent plot composition OUT.composition.tsv -d DS --missing --label-mode name -o OUT",
                  "cartoagent plot composition OUT.crosstab.tsv -d DS -o OUT.crosstab",
                  "cartoagent plot composition OUT.composition.tsv -d DS --relative -o OUT.relative"],
        "note": "A crosstab table gives one bar per label of its first layer. --relative draws the shares that "
                "`cartoagent composition --exclude-labels` or `--within` wrote; the axis says what they are shares "
                "of."},
    "plot crosstab": {
        "lines": ["cartoagent crosstab -d DS -r ROIS.geojson -a LAYER_A -b LAYER_B -o OUT",
                  "cartoagent plot crosstab OUT.crosstab.tsv -d DS -o OUT",
                  "cartoagent plot crosstab OUT.crosstab.tsv -d DS --style dot --bars top --coverage "
                  "--titles 'NAME_A,NAME_B' -o OUT.dot"],
        "note": "The second line draws the heatmap, the third the dot plot with share bars on top. --titles "
                "gives the two layers plain names for the axes and the title, in place of their ids. For a "
                "figure of a set printed width: --print-width-mm 89 (the cell width follows). A list chosen by "
                "an earlier step can be read from its file: --cols @LISTS.tsv:NAME. A layer against itself (a "
                "square table): --same-order --order cluster --cluster-on log2oe; when a few shares dwarf the "
                "rest: --size-scale log1p (say so in the caption). For a narrower dot plot, with the keys in the "
                "empty corner under the row names: --legend-pos lower-left. For a figure with no blank border, to be "
                "placed on a page by `cartoagent figures compose`: add --trim (with --print-width-mm 89 the "
                "figure is still 89 mm wide), and --title '' for no title."},
    "plot markers": {
        "lines": ["cartoagent markers -d DS -l LAYER -r ROI.geojson -o OUT",
                  "cartoagent plot markers OUT.markers.tsv --pseudobulk OUT.pseudobulk.tsv -d DS --top 5 -o OUT"],
        "note": "This figure shows the top genes of ONE layer, picked by rank. For genes you choose, or for "
                "several layers or models in one figure, use `cartoagent plot dotplot`."},
    "plot de": {
        "lines": ["cartoagent de region -d DS -r A.geojson -r B.geojson -o OUT",
                  "cartoagent plot de OUT.A_vs_B.tidy.tsv -d DS --style both -o OUT"],
        "note": "--style both writes the volcano and the dot plot."},
    "plot similarity": {
        "lines": ["cartoagent compare-models -d DS --models MODEL_A,MODEL_B -o OUT",
                  "cartoagent plot similarity OUT.compare-models.tsv -o OUT"],
        "note": None},
    "figures compose": {
        "lines": ["cartoagent figures compose --row A.png,B.png+C.png --row D.png --letters --width-mm 180 "
                  "--max-height-mm 240 --dpi 600 --format png,tiff -o OUT",
                  "cartoagent figures compose --panel-size own --letter-place corner --tag 'TAG TEXT' "
                  "--row '2:A.png|letter=A,B.png|letter=B' --row 'C.png|letter=C' --format png,pdf --pdf vector "
                  "-o OUT",
                  "cartoagent figures compose --row A.png,B.png --tag 'First line\\nsecond line' "
                  "--tag-style 'place=bottom-left,fill=none,border=black,weight=normal' -o OUT"],
        "note": "Each --row is a row of the page; B.png+C.png is one cell with B above C. The page of the first line "
                "is as large as its panels, because a width is given; without --width-mm and --max-height-mm it is US "
                "letter, unless --page-size names another one (the second line, with a tag at the top right and "
                "every panel at its printed size). --tag-style moves the tag to another corner and sets its box, "
                "border, font and colours (the third line). A page style shared by many figures goes in a figure "
                "spec under `figures compose:`. The images are finished panels of other commands: "
                "they are resized only, never redrawn. So that --gap-mm alone sets every gap, draw the panels with "
                "--trim (`cartoagent plot ... --trim`, `cartoagent sankey --trim`); for images made elsewhere, add "
                "--trim here: each one is first cut to the box of what it shows. With pdf in --format, the PDF is "
                "the PNG page stored without loss; add --pdf vector for a PDF put together from the PDFs saved "
                "beside the images (A.pdf beside A.png), in which text stays text."},
    "plot panel": {
        "lines": ["cartoagent plot panel A.png B.png DAPI.png --titles 'Programs,Cells,DAPI' --scale-bar 50 -o OUT"],
        "note": "The images come from `cartoagent draw`, whose files beside each image give its scale. An "
                "image drawn with `cartoagent draw --scalebar` keeps its own scale bar and gets no second one "
                "here. For a title that holds a comma, give --titles once per image. For a map at its printed "
                "size, made as an item of its own: --panel-mm 35.8 --strip-mm 7.53 --letter A --title 'One\\ntwo' "
                "--legend-inside LAYER:K,K --legend-shares COMPOSITION.tsv:ROI --scale-bar 200 --scale-bar-where "
                "black-space (also --inset IMAGE.png, --roi-style solid, --overview-connectors sides; "
                "--title-gap-mm 2.2 for more space between the letter and the title). A row of "
                "tiles that is one panel: W1.png W2.png W3.png --strip-mm 7.53 --letter C --title 'Panel title' "
                "--titles 'i,ii,iii' --one-letter. A print overview that names the regions: WHOLE.png "
                "--panel-mm 44 --strip-mm 7.53 -r ROIS.geojson --roi-style solid --roi-labels --roi-label-pt 6 "
                "--roi-highlight NAME. Legend at the same place on every image: --legend-inside-where "
                "lower-right (or top-row), with --legend-inside-box, --legend-inside-chip number. Marks over "
                "the images (lines, circles, arrows with text): --overlay MARKS.yaml."},
    "plot dotplot": {"lines": DOTPLOT_LINES, "note": DOTPLOT_NOTE,
                     "title": "example (two layers in one region; run the first two lines once per layer; the "
                              "last line draws the figure again with wider cells):"},
    "plot marker-shares": {
        "lines": ["cartoagent composition -d DS -r ROIS.geojson -l LAYER_A,LAYER_B --gene-sets SETS.tsv -o OUT",
                  "cartoagent plot marker-shares OUT.marker-shares.tsv -o OUT"],
        "note": None},
    "plot ceiling": {
        "lines": ["cartoagent marker-ceiling DS -r ROIS.geojson --gene-sets SETS.tsv --layer LAYER -o OUT",
                  "cartoagent plot ceiling OUT.ceiling.tsv -o OUT"],
        "note": None},
    "plot da": {
        "lines": ["cartoagent da samples DS -l MODEL --group-by FIELD --order A,B -o OUT",
                  "cartoagent plot da OUT.da.tsv -o OUT"],
        "note": None},
    "plot profile": {
        "lines": ["cartoagent profile axis -d DS --axis-file AXIS.geojson --band 150 -o OUT",
                  "cartoagent plot profile OUT.profile.tsv -d DS -k LAYER:12,31 --smooth 3 -o OUT",
                  "cartoagent plot profile OUT.edge.tsv -d DS -k LAYER:12,31 --value frac-rel --median -o OUT"],
        "note": "The last line draws a table of `cartoagent profile edge`: one small panel per label with a line "
                "per region, here the relative shares, and the median of the regions."},
    "plot table": {
        "lines": ["cartoagent plot table points OUT.tsv --label K --value share --layer LAYER "
                  "--names LAYER:NAMES.tsv --show-n -o OUT",
                  "cartoagent plot table forest OUT.tsv --label K --estimate log2_ratio --low low --high high "
                  "--layer LAYER --sort down -o OUT",
                  "cartoagent plot table volcano OUT.tsv --effect log2fc --p p --label gene --group class -o OUT"],
        "note": "The options name the columns of the table, which must already hold the statistics. --where COL=V,V "
                "keeps rows. --layer says that the labels are label numbers of that layer: they get its names and "
                "colours. One chart per run: join several with `cartoagent figures compose`; --xlim and --ylim give "
                "them the same axes. The --help of each kind has its own example. A forest plot draws the interval "
                "of a row only when both of its ends are there; `cartoagent profile edge` writes intervals only with "
                "--blocks."},
    "plot table scatter": {
        "lines": ["cartoagent plot table scatter OUT.explained.genes.tsv --x log2fc --y log2fc_predicted "
                  "--size molecules --label gene --genes GENE1,GENE2 --where layer=LAYER --diagonal "
                  "--print-width-mm 60 -o OUT"],
        "note": "Reads the genes table of `cartoagent explained`; --diagonal draws the line where the predicted "
                "change equals the observed one."},
    "spec keys": {
        "lines": ["cartoagent spec keys \"plot coloc\" --grep title",
                  "cartoagent spec check SPEC.yaml --for \"plot coloc\"",
                  "cartoagent plot coloc OUT.calls.tsv --spec SPEC.yaml --set font-size=7 "
                  "--text 'OLD TEXT=NEW TEXT' -o OUT"],
        "note": "The first line lists the options of `plot coloc` whose name or help holds 'title'; each name is "
                "a key of a figure spec. The second checks a spec as that command would read it. The third draws "
                "with the spec, sets one more option and rewords one text of the figure."},
}

GROUP_EPILOG = (
    "Which command makes which figure or table, by the words of the request: `cartoagent agents figures`. "
    "The --help of each subcommand ends with an example; put your own names in place of DS and OUT.")


class ExampleHelp(argparse.HelpFormatter):
    """The usual help layout, except that a paragraph holding indented lines (an example) is printed as written.
    Paragraphs are separated by an empty line; the others are wrapped to the terminal as usual."""

    def _fill_text(self, text, width, indent):
        out = []
        for block in re.split(r"\n[ \t]*\n", text.strip("\n")):
            lines = block.splitlines()
            if any(line.startswith("  ") for line in lines):
                out.append("\n".join(indent + line for line in lines))
            else:
                out.append(super()._fill_text(block, width, indent))
        return "\n\n".join(out)


def epilog(command, note=None):
    """The end of a command's --help: its example lines as written, then the example's own note and `note` (the
    command's other closing words), each as a paragraph."""
    ex = EXAMPLES[command]
    parts = [ex.get("title", "example:") + "\n" + "\n".join("  " + line for line in ex["lines"])]
    parts += [t for t in (ex.get("note"), note) if t]
    return "\n\n".join(parts)


def help_example(command, note=None):
    """Keyword arguments for `add_parser`: the epilog of `command` and the formatter that keeps its layout."""
    return {"epilog": epilog(command, note), "formatter_class": ExampleHelp}


def group_epilog(parser):
    """End the --help of a command group (`cartoagent plot`, `cartoagent draw`) with the pointer to the list."""
    parser.epilog = GROUP_EPILOG
    return parser


# ---------------------------------------------------------------- the list, in three forms

def _alternatives(step):
    return list(step) if isinstance(step, (tuple, list)) else [step]


def command_of(step):
    """'plot crosstab --style dot' -> 'plot crosstab' (the words before the first option)."""
    words = []
    for w in step.split():
        if w.startswith("-"):
            break
        words.append(w)
    return " ".join(words)


def options_of(step):
    return [w for w in step.split() if w.startswith("-")]


def commands(row):
    """Every command a row names, in order, each once."""
    out = []
    for step in row["steps"]:
        for alt in _alternatives(step):
            c = command_of(alt)
            if c not in out:
                out.append(c)
    return out


def all_commands():
    out = []
    for row in ROWS:
        out += [c for c in commands(row) if c not in out]
    return out


def chain(row, code=False):
    """'pseudobulk --hard --pool -> markers --pseudobulk -> plot dotplot'; code: each command in a code span."""
    q = "`" if code else ""
    return (", then " if code else " -> ").join(
        " or ".join(f"{q}{alt}{q}" for alt in _alternatives(step)) for step in row["steps"])


def rows():
    """The list as plain data (the `--json` result)."""
    return [{"id": r["id"], "ask": r["ask"], "commands": commands(r), "chain": chain(r), "skill": r["skill"],
             "example": r["example"], **({"redraw": r["redraw"]} if r.get("redraw") else {})} for r in ROWS]


def text():
    out = [HEADING + " (the request in plain words, then what to run)", ""]
    for r in ROWS:
        out += [r["ask"], f"  commands: {chain(r)}", f"  recipe:   skill {r['skill']}",
                f"  example:  {r['example']}"]
        if r.get("redraw"):
            out += [f"  redraw:   {r['redraw']}",
                    "            (another prefix than the first run: at the same prefix the redraw replaces the "
                    "Record that names the gene counts and markers tables)"]
        out.append("")
    out += [RULE, HELP_HINT.replace("`", ""),
            "A skill is the file skills/NAME/SKILL.md of the checkout: `cartoagent agents skills` gives the paths."]
    return "\n".join(out)


def markdown():
    """The Markdown table: what is asked for, the commands in order, the skill with the recipe."""
    out = ["| Asked for | Commands, in order | Recipe in skill |", "|---|---|---|"]
    out += [f"| {r['ask']} | {chain(r, code=True)} | `{r['skill']}` |" for r in ROWS]
    return "\n".join(out)


def markdown_block():
    """What the core skill holds: BEGIN, the table, the rule, END."""
    return "\n".join([BEGIN, markdown(), "", f"{RULE} {HELP_HINT} `cartoagent agents figures` prints this list "
                      "with one example for each row.", END])


def block_in(skill_text):
    """The block between BEGIN and END of a skill file's text (both lines included), or None when the markers are
    not there."""
    i, j = skill_text.find(BEGIN), skill_text.find(END)
    if i < 0 or j < 0 or j < i:
        return None
    return skill_text[i:j + len(END)]
