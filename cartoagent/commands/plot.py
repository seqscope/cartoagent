"""`cartoagent plot composition|crosstab|markers|de|similarity|panel`: figures (vector PDF + 300 dpi PNG)
from the tables and images of the other commands.

Inputs are the TSVs of the table contract (read by header name; extra columns are allowed): composition,
crosstab, markers, the tidy DE table, compare-models, and PNG images from the drawing commands. Each
figure is written as <out>.<kind>.{pdf,png} plus <out>.<kind>.plot.provenance.json (the `.plot` keeps it
apart from the provenance of the analysis that wrote <out>.<kind>.tsv); <out> defaults to the input path
without `.<kind>.tsv`. Plotting only draws: every statistic shown (log10p, fdr, beta, fold change) comes
from the input table, i.e. from punkst.

Label colours come from, in order: --colors LAYER:TSV, the table's own colour column (composition,
grouped crosstabs), the Dataset's colour table (-d), else a generated palette (logged).

Label groups: `plot composition|crosstab --groups FILE` aggregates a label-level table to the groups of a
groups file (cartoagent/groups.py; matched on the table's layer, K and name). Grouped tables (from
`--groups` here or in `cartoagent composition/crosstab`, recognised by their `groups` column) are drawn
with group colours, all groups kept in group order (no lumping), and names as labels. A crosstab
aggregated here has log10p NA; `cartoagent crosstab --groups` gives punkst p-values on groups.

Several Samples: composition/crosstab tables carry `sample` (and `dataset`) columns. When the inputs hold
more than one Sample, ROIs are shown as `sample/roi` (`dataset/sample/roi` when Sample ids repeat across
Datasets), so whole-Sample rows (roi 'all') of different Samples stay apart. Tables without these columns
that repeat an ROI across input files get the file stem as prefix instead. --rois / --roi accept either
the full label or the bare ROI name.

Dot plots (markers, de): colour = log2 enrichment (or DE beta), diverging and centred at 0; dot area =
share of the gene's molecules in the label (markers) or -log10 p (de), never scaled across methods.
`plot crosstab --style dot` (the manuscript crosstab style): dot area = frac_of_a (radius ~ sqrt), colour =
log2oe clipped at +-4, rows by mass with their share of the joint mass, columns beside their best row partner,
optional stacked share bars, an 'All other' row/column (--others) and 'Labelled in both'.

Panels (`plot panel`): images at one mm per µm from their `cartoagent draw` sidecars (--same-scale: required for
every image, one scale bar per row). --overview IMG adds a locator row above the panels: a whole-section image
drawn by `cartoagent draw raster|molecules --density` (sidecar with µm bounds), a white box around the panels'
field placed through the overview's µm -> pixel map, dashed lines from the box to the panel row, and its own
scale bar. Print size (ported from carto-ops-custom figure_composite.py): --print-width-mm lays the figure out at
exactly that width (one mm per µm kept, the widest row fills it), --text-pt sizes every text in points at that width,
Print additions (cartoagent/panel_print.py): --strip-mm (a letter-and-title strip of fixed height, the figure at exactly
its size), --legend-inside / --legend-shares (a legend in the map's empty space), --scale-bar-where (a 0.5 mm bar in
print units), --inset (a closer draw over a corner and its box on the map), --roi-style, --connectors sides,
--roi-labels (each ROI's name beside its outline, in free space; --roi-colors, --roi-highlight).
--letters top puts A, B ... AA above the panels, --absent-note turns a missing image into a grey cell; the PDF keeps
text editable (TrueType) and the bytes repeat run to run (cartoagent/figures.py); the font is recorded in provenance.

Label text: --label-mode K | name | K:name | members:name | 'name (members)' (label groups: '10, 37
Macrophage'), --max-members N ('+n' for the rest), --name-genes N (gene lists in parentheses cut to N genes).
--names LAYER:TSV relabels a layer's labels by K from a Names table (cartoagent.names; approved rows, draft
rows with --draft-names, which the figure provenance records as 'draft names').
"""

import json
import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import groups as G, lite as _lite, panel_print as PP, plotting as P, tools
from cartoagent import figure_commands as FC
from cartoagent import legend_corner as LC
from cartoagent import trim as T
from cartoagent.cli import add_dataset_args, add_group, echo
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.orient import Orient, Placement
from cartoagent.plugins import register_subcommands
from cartoagent.tsv import read_header, read_tsv

log = logging.getLogger("cartoagent")

COLUMNS = {
    "composition": ["roi", "layer", "K", "name", "color", "mass", "n_molecules", "fraction", "coverage"],
    "crosstab": ["roi", "layer_a", "K_a", "name_a", "layer_b", "K_b", "name_b", "joint", "expected",
                 "log2oe", "frac_of_a", "frac_of_b", "log10p"],
    "markers": ["layer", "K", "name", "rank", "gene", "fold_change", "log10p", "chi2", "count", "gene_total"],
    "de": ["contrast", "K", "name", "gene", "beta", "log10p", "fdr", "direction"],
}
SIMILARITY_COLUMNS = ["K_a", "name_a", "K_b", "name_b", "similarity"]
K_LIST_FILE_HELP = ("@FILE reads the list from a file (tab-separated): one K per line; @FILE:COLUMN, a column of a "
                    "table with a header, one K per row (without :COLUMN its K column); @FILE:NAME, the list on the "
                    "line 'NAME<TAB>K,K,K' of a table of named lists. The file (with its checksum) is kept in the "
                    "Record, e.g. --rows @results/lists.tsv:chosen")

# crosstab --style dot: the manuscript dot-plot convention (display only: colour limit and size-legend steps)
DOT_VLIM = 4.0                       # log2oe colour clipped at +-4
DOT_SIZE_REF = (1, 5, 20, 50)        # size legend, % of the row label
OTHER_K = -2                         # the lumped 'All other <layer> labels' row / column (--others)
DOT_PSEUDO = 0.5                     # log2oe pseudocount of lumped cells (as summaries.PSEUDO)
COL_WRAP_MM = 32.0                   # crosstab: column names longer than this are wrapped (layout only)
ROW_WRAP_MM = 60.0                   # crosstab: row names longer than this are wrapped (layout only)
COMPOSITION_ORDERS = ("given", "share")             # composition --segment-order
COMPOSITION_LEGEND_POS = ("right", "below", "none")  # composition --legend-pos


# ---------------------------------------------------------------- argument plumbing

def _dataset_args(p):
    """Optional -d/-s/--runbook (cli.add_dataset_args without --model/--roi; the Dataset is optional here:
    it only supplies label names and colours)."""
    g = add_dataset_args(p, model=False, roi=False, required=False)
    for a in g._group_actions:     # reword the help for the optional use
        if a.dest == "dataset":
            a.help = ("Dataset whose Catalog supplies label names and colours (optional): an Alias of the "
                      "active Runbook, a CartoStore Dataset or Multi-sample dataset id, a local catalog.yaml "
                      "/ multi-catalog.yaml (or its directory), or an s3:// / https:// Catalog URL")
        elif a.dest == "sample":
            a.help = ("Sample of a Multi-sample dataset for -d. Optional: names and colours are shared by "
                      "the Samples of one fit, so without it the table's single `sample`, else the first "
                      "Sample, is used (logged)")
        elif a.dest == "names":
            a.help = ("Names table (K name status ...; `cartoagent names`) for a layer, e.g. "
                      "t12-f48:names/kid.t12-f48.tsv: relabels that layer's labels by K, over the names in the "
                      "input table, the -d Dataset and --colors tables. Approved rows apply; draft rows only with "
                      "--draft-names; rejected rows never. Not applied to grouped tables (group names). Repeatable")
        elif a.dest == "draft_names":
            a.help = ("also apply the DRAFT rows of the --names tables (and of the Runbook's Names tables, via "
                      "-d); the figure provenance then says 'draft names', and so must its caption")
    return g


def _common(p, kind, inputs=True, in_help=None, out_help=None):
    if inputs:
        p.add_argument("inputs", nargs="+", metavar=f"{kind.upper()}.tsv",
                       help=in_help or f"<out>.{kind}.tsv file(s) from `cartoagent {kind}` (several are "
                                       "concatenated)")
    p.add_argument("--out", "-o", help=out_help or f"output prefix (local); writes <out>.{kind}.pdf/.png and "
                                                   f"<out>.{kind}.plot.provenance.json (default: the first "
                                                   f"input path without .{kind}.tsv). Parent dirs are created.")
    _dataset_args(p)
    p.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV",
                   help="colour table for a layer: any TSV with K and hex (or color) columns and an optional "
                        "layer column (`cartoagent draw` legends qualify), a cartloader -rgb.tsv, or an "
                        "`R G B Color_hex Name` cmap. Repeatable; a repeated LAYER merges in order (later "
                        "rows win)")
    p.add_argument("--label-mode", choices=P.LABEL_MODES, default="K:name",
                   help="how labels are shown: K, name, K:name, or with label groups members:name ('10, 37 "
                        "Macrophage') / name (members) ('Macrophage (10, 37)'), listing the K each group holds "
                        "(a label that is not a group lists its own K; background groups show the name alone). "
                        "Default K:name; grouped tables: name")
    p.add_argument("--max-members", type=int, metavar="N",
                   help="members label modes: show at most N member K, then '+n' for the rest (default: all)")
    p.add_argument("--name-genes", type=int, metavar="N",
                   help="shorten gene lists in parentheses of label names to their first N genes, with no "
                        "ellipsis ('Podocyte (NPHS1, NPHS2, PODXL)' -> 'Podocyte (NPHS1, NPHS2)' for N 2); lists "
                        "of non-gene words are kept (default: names as they are)")
    p.add_argument("--title", help="figure title (default: from the table). A blank title (--title '' or "
                                   "--title ' ') draws no title and keeps no empty line for it")
    p.add_argument("--width", type=float, help="width of the main plot area in mm (default: set per figure, e.g. 60 for "
                                                    "composition)")
    p.add_argument("--font-size", type=float, default=P.FONT_SIZE,
                   help=f"base font size in pt (default {P.FONT_SIZE})")
    p.add_argument("--dpi", type=int, default=300, help="PNG resolution (default 300)")
    T.add_options(p)


def register(subparsers):
    sub = add_group(subparsers, "plot",
                    help="figures from cartoagent tables and images: composition bars, crosstab and "
                         "similarity heatmaps, marker and DE dot plots, volcanoes, image panels",
                    description="Draw publication-style figures (vector PDF + 300 dpi PNG, sizes in mm) from "
                                "the TSV tables of the analysis commands and the PNG images of the drawing "
                                "commands. Plotting never computes statistics: p-values, FDR and fold changes "
                                "are read from the tables (from punkst). Each figure gets a "
                                "<out>.<kind>.plot.provenance.json.")
    FC.group_epilog(subparsers.choices["plot"])

    p = sub.add_parser("composition", help="stacked bars of label composition per ROI x layer",
                       description="Horizontal stacked bars of <out>.composition.tsv: one bar per ROI x layer, "
                                   "segments = label shares of the labeled mass (or of all molecules with "
                                   "--missing), coverage printed at the right. Labels beyond --top or below "
                                   "--min-fraction are lumped into a grey 'other' segment.",
                       **FC.help_example("plot composition"))
    _common(p, "composition", in_help="<out>.composition.tsv file(s) from `cartoagent composition` (several are "
                                      "concatenated), or `cartoagent crosstab` tables: one bar per label of layer A")
    p.add_argument("--relative", action="store_true",
                   help="draw the relative shares of the table (its column fraction_rel, made by `cartoagent composition` "
                        "--exclude-labels or --within) in place of the shares of all labelled mass; the x-axis title says "
                        "what they are shares of, and the coverage column the share of all molecules a bar stands for")
    p.add_argument("--rois", help="comma list of ROIs to show, in order (full `sample/roi` label or bare ROI "
                                  "name; default: all)")
    p.add_argument("--layers", "-l", help="comma list of layers to show, in order (default: all)")
    p.add_argument("--top", type=int, default=None, help="labels shown per layer; the rest are lumped "
                                                         "into 'other' (default 10; grouped tables: all)")
    p.add_argument("--min-fraction", type=float, default=None,
                   help="lump labels below this fraction in every bar (default 0.01; grouped tables: 0)")
    p.add_argument("--keep", "-k", action="append", default=[], metavar="[LAYER:]K,K",
                   help="always show these labels (never lumped into 'other'), on top of --top; "
                        "K,K applies to every layer, LAYER:K,K to one. Repeatable")
    p.add_argument("--missing", action="store_true",
                   help="scale bars to all molecules and show the unlabeled share as a light grey 'missing' "
                        "segment")
    p.add_argument("--group-by", choices=("roi", "layer"), default="roi", help="bar grouping (default roi)")
    p.add_argument("--segment-labels", choices=("K", "name", "none"), default=None,
                   help="text inside wide segments (default K; grouped tables: name)")
    p.add_argument("--segment-order", choices=COMPOSITION_ORDERS, default=None,
                   help="order of the segments in each bar and of the lines of the key: given (the order of the "
                        "labels in the input table) or share (largest share over all bars first; with label "
                        "groups the background groups, e.g. 'Other', go last). The lumped 'other labels' segment "
                        "is always last. Default: labels by share, label groups in the order of the groups file")
    p.add_argument("--legend-pos", choices=COMPOSITION_LEGEND_POS, default=None,
                   help="where the key goes: right (default), below (under the x-axis title, its lines in as "
                        "many columns as fit the width of the bars) or none (no key)")
    p.add_argument("--legend-title", action="append", default=None, metavar="TEXT",
                   help="heading of the key (default: the layer id, e.g. t12-f48); a blank TEXT ('') draws no "
                        "heading. Repeatable: one per layer, in the order of the layers")
    p.add_argument("--no-coverage", action="store_true",
                   help="leave out the coverage column at the right of the bars (and its heading)")
    p.add_argument("--xlabel", metavar="TEXT",
                   help="x-axis title (default '%% of labeled mass', with --missing '%% of molecules'); a blank "
                        "TEXT ('') draws none")
    p.add_argument("--bar-labels", metavar="COLUMN[:sum]",
                   help="print a value beside each bar, from a column of the input table, headed by the column "
                        "name: COLUMN takes the bar's one value (the same on every row of that ROI and layer, e.g. a "
                        "cell count you added to the table); COLUMN:sum adds the column up over the bar's labels "
                        "(e.g. n_molecules:sum, the labeled molecules). Whole numbers are printed with thousands "
                        "separators (12,034). E.g. --bar-labels n_molecules:sum")
    _groups_arg(p)
    p.set_defaults(func=run_composition, label_mode=None)

    p = sub.add_parser("crosstab", help="heatmap or dot plot of layer A x layer B (frac_of_a, frac_of_b, log2oe)",
                       description="Heatmap (default) or dot plot (--style dot) of <out>.crosstab.tsv, one figure "
                                   "per (ROI, layer A, layer B) unless --roi/--layer-a/--layer-b pick one. Rows = "
                                   "layer A labels, columns = layer B labels, with colour marks; light rows/columns "
                                   "are dropped (--min-share) and the dropped mass is logged. Dot style: dot area = "
                                   "share (--size), dot colour = log2(obs/exp) clipped at --vlim (--color), rows by "
                                   "mass with their share of the joint mass, columns next to their best row partner; "
                                   "optional stacked share bars (--bars), an 'All other' row and column (--others) "
                                   "and the share labelled in both layers (--coverage). Values come from the table "
                                   "(punkst); only the lumped 'All other' cells are re-derived from summed joints.",
                       **FC.help_example("plot crosstab"))
    _common(p, "crosstab")
    p.add_argument("--style", choices=("heatmap", "dot"), default="heatmap",
                   help="heatmap (default; --value) or dot (--size, --color, --vlim, --size-ref, --bars, --others, "
                        "--coverage and the print options of the 'dot style' group below)")
    p.add_argument("--roi", help="ROI to plot (default: each ROI in its own figure)")
    p.add_argument("--layer-a", help="row layer (default: each pair in its own figure)")
    p.add_argument("--layer-b", help="column layer")
    p.add_argument("--value", choices=("frac_of_a", "frac_of_b", "log2oe"), default="frac_of_a",
                   help="cell value (default frac_of_a: share of the row label's mass in each column label; "
                        "log2oe: log2 observed/expected, diverging)")
    p.add_argument("--order", choices=("diagonal", "cluster", "mass", "K"), default=None,
                   help="row/column ordering (default diagonal: clustered rows, columns by peak row; "
                        "grouped tables: K = group order; dot style: rows by mass, each column after its best "
                        "row partner, by its share there)")
    p.add_argument("--min-share", type=float, default=0.005,
                   help="drop rows/columns with less than this share of the joint mass (default 0.005)")
    p.add_argument("--rows", metavar="K,K|@FILE[:NAME]",
                   help="comma list of row labels (K_a) to show, in this order (replaces --min-share/--top-rows "
                        "for rows; absent labels are skipped). " + K_LIST_FILE_HELP)
    p.add_argument("--cols", metavar="K,K|@FILE[:NAME]",
                   help="comma list of column labels (K_b) to show, in this order (same for columns), e.g. one "
                        "fixed list for every crosstab of a figure; @FILE as for --rows")
    p.add_argument("--row-share", nargs="?", const="joint", type=row_share_spec, metavar="none|joint|composition:FILE",
                   help="the share written after each row name, e.g. 'POD (33%%)': joint = the row label's share of "
                        "the ROI's joint mass (what --row-share alone gives); composition:FILE = the row layer's "
                        "fraction in that `cartoagent composition` table, same ROI (e.g. the label's share of all "
                        "the region's molecules); none = no share. Default: none for the heatmap, joint for the "
                        "dot style. Use none when the table is not an overlap of two labellings (e.g. a "
                        "neighbour table reshaped as a crosstab), where the joint share means little")
    p.add_argument("--no-row-share", dest="row_share", action="store_const", const="none",
                   help="the same as --row-share none")
    p.add_argument("--cluster-on", choices=P.CLUSTER_ON, default="share",
                   help="what --order cluster (and the rows of --order diagonal) cluster on: share = each row's "
                        "share of its mass in each column (default); log2oe = each row's log2(obs/exp), clipped "
                        "at the colour limit (--vlim, or the heatmap's --vmax), so that labels with the same "
                        "enrichments group together even when an abundant partner dominates their mass")
    p.add_argument("--cluster-metric", choices=P.CLUSTER_METRICS, default="euclidean",
                   help="distance between rows for clustering: euclidean (default) or correlation (rows with the "
                        "same pattern group together whatever their level)")
    p.add_argument("--same-order", action="store_true",
                   help="one order for the rows and the columns, for a square table whose rows and columns are "
                        "the same labels (e.g. a layer against itself): the rows' order (of --order, or of --rows "
                        "/ --cols when one is given) is used for the columns too. Exit 4 when the rows and the "
                        "columns shown are not the same labels")
    p.add_argument("--top-rows", type=int, help="keep only the N heaviest rows")
    p.add_argument("--top-cols", type=int, help="keep only the N heaviest columns")
    p.add_argument("--min-cell", type=float, default=5.0,
                   help="log2oe: mask cells whose joint and expected mass are both below this (default 5)")
    p.add_argument("--vmax", type=float, help="colour scale limit (log2oe: symmetric; default 98th percentile; "
                                              "fractions: 1)")
    p.add_argument("--annot", choices=("auto", "yes", "no"), default="auto",
                   help="print values in cells (auto: up to 200 cells)")
    p.add_argument("--cell-mm", type=float, default=None,
                   help="heatmap cell / dot grid size in mm (default 3.2). Long row and column names are wrapped "
                        "onto several lines, and the rows or columns are then spaced further apart to hold them. "
                        "Not with --print-width-mm, which sets the column width itself (exit 4 with both)")
    p.add_argument("--print-width-mm", type=float, metavar="MM",
                   help="make the whole saved figure exactly MM wide (PDF and PNG), e.g. 89 for one column or 120: "
                        "the column width (the cell) is found so that names, cells, bars and legends fill MM, and "
                        "the result gives it as cell_mm. Rows are as tall as a column is wide, unless --row-mm "
                        "gives their height (dot style); --dot-max-mm still sets the largest dot. Text stays at "
                        "--font-size; exit 4 when the names and legends alone are wider than MM")
    p.add_argument("--titles", metavar="A,B",
                   help="plain names of the two layers, rows then columns, e.g. 'Pixel programs,Cells' (as "
                        "`cartoagent sankey --titles`): used as the axis names, in 'All other ... labels' and in the "
                        "default title 'ROI: A x B', which ends with '(draft names)' when draft names are shown "
                        "(default: the layer ids, and the ROI name as the title). A blank name leaves that axis "
                        "without a name, e.g. --titles ' ,Cells' or ' , ' (the layer id is then used in 'All other "
                        "... labels' and in the default title)")
    g = p.add_argument_group("dot style (--style dot)")
    g.add_argument("--size", choices=("frac_of_a", "frac_of_b"), default="frac_of_a",
                   help="dot size value: frac_of_a = share of the row label's mass in the column label (default), "
                        "frac_of_b = share of the column label's mass (area scale: --size-scale)")
    g.add_argument("--size-scale", choices=P.DOT_SIZE_SCALES, default="sqrt",
                   help="dot area ~ sqrt(value) (default, the manuscript convention), ~ value (linear), or ~ "
                        "log(1 + value / s0) (log1p, s0 = --size-s0): a log scale for tables where a few shares "
                        "are far larger than the rest (e.g. a label next to itself), so the small ones stay "
                        "readable. A log scale hides how much larger a big share is: the size legend is drawn in "
                        "the same scale, its title says 'log scale', and the caption must say so")
    g.add_argument("--size-s0", type=float, default=1.0, metavar="PCT",
                   help="--size-scale log1p: the share, in %%, at which the log scale bends (default 1): shares "
                        "well below it grow almost in proportion, shares well above it only with their log")
    g.add_argument("--color", choices=("log2oe", "frac_of_a", "frac_of_b"), default="log2oe",
                   help="dot colour: log2oe = log2(observed/expected), diverging RdBu_r clipped at --vlim "
                        "(default); frac_of_a / frac_of_b: sequential 0-100%%")
    g.add_argument("--vlim", type=float, default=DOT_VLIM,
                   help=f"log2oe colour limit: values beyond +-vlim get the end colours (default {DOT_VLIM:g}, the "
                        "manuscript dot-plot convention)")
    g.add_argument("--size-ref", default=None, metavar="P,P,..",
                   help="dot sizes shown in the size legend, in %% (default "
                        + ",".join(f"{v:g}" for v in DOT_SIZE_REF) + "; with --size-scale log1p: round values "
                        "such as 1, 5, 20, 50 that span the shares drawn)")
    g.add_argument("--bars", default=None, metavar="top[,right]",
                   help="stacked share bars: top = each column label's mass by row label (frac_of_b, in row "
                        "colours), right = each row label's mass by column label (frac_of_a, in column colours); "
                        "mass in labels not shown is grey (default: no bars)")
    g.add_argument("--others", action="store_true",
                   help="lump the rows and columns not shown (not in --rows/--cols, or below --min-share/--top-*) "
                        "into one 'All other <layer> labels' row and column: their joint mass is summed, and "
                        "expected, log2oe and the shares of those cells are re-derived from the sums (pseudocount "
                        "0.5, as `cartoagent crosstab`); log10p is NA there")
    g.add_argument("--coverage", action="store_true",
                   help="print 'Labelled in both: x%%', the share of molecules labelled in both layers (the "
                        "table's both_coverage column)")
    g.add_argument("--bar-labels", metavar="top:share", choices=("top:share",), default=None,
                   help="top:share prints each column label's share of the region, in %%, above its top bar "
                        "(needs --bars top): its share of the crosstab's joint mass, or its fraction in a "
                        "--composition table. Shares of 10%% or more are printed with no decimal ('23'), smaller "
                        "ones with one ('4.5'); the labels turn upright when they are wider than a column")
    g.add_argument("--composition", metavar="COMPOSITION.tsv",
                   help="--bar-labels top:share: take the shares from this `cartoagent composition` table (the "
                        "column layer's `fraction` in the same ROI) instead of the crosstab's column mass")
    g.add_argument("--col-rotation", type=float, default=90.0, metavar="DEG",
                   help="angle of the column names in degrees, 0 to 90 (default 90, upright); e.g. 45 slants "
                        "them so that each one ends at its colour chip; 0 sets them level, centred under the chips")
    g.add_argument("--row-mm", type=float, metavar="MM",
                   help="row height in mm, apart from the column width --cell-mm (default: --cell-mm), e.g. "
                        "--cell-mm 5.1 --row-mm 2.9 for wide, flat cells")
    g.add_argument("--dot-max-mm", type=float, metavar="MM",
                   help="diameter in mm of the largest dot (a share of 100%%) (default: 0.95 x the smaller of "
                        "the column width and the row height); the size legend follows it")
    g.add_argument("--bar-titles", metavar="'TOP;RIGHT'",
                   help="wording of the two share-bar titles, top bar then right bar, separated by ';'; write \\n "
                        "for a line break, e.g. \"Program's molecules\\nby cluster (%%);Cluster's molecules\\nby "
                        "program (%%)\". A blank part keeps that bar's default title")
    g.add_argument("--size-title", metavar="TEXT",
                   help="title of the dot-size legend (default 'share of row label' or 'share of column label')")
    g.add_argument("--color-title", metavar="TEXT",
                   help="title of the colour bar (default 'log2 enrichment (obs/exp)' or '%% of ... label'). "
                        "Subscript and superscript digits are drawn as such in the figure's font (\"log₂FC\"), "
                        "text between $ signs is drawn as a math formula ('$\\log_2$ FC'), and the colour bar's "
                        "tick labels then use a true minus sign (−4)")
    g.add_argument("--legend-below", action="store_true",
                   help="put the size legend, the colour bar and 'Labelled in both' under the right share bars "
                        "(beside the column names) instead of to the right of the figure; the same as "
                        "--legend-pos below")
    LC.add_options(g)
    g.add_argument("--grid", choices=("both", "rows", "columns", "none"), default="both",
                   help="light grid lines through the dots: both (default: one line through each row and each "
                        "column), rows, columns or none")
    g.add_argument("--right-bar-mm", type=float, default=18.0, metavar="MM",
                   help="width of the right share bars in mm (default 18)")
    _groups_arg(p)
    p.set_defaults(func=run_crosstab, label_mode=None)

    p = sub.add_parser("markers", help="top marker genes of ONE layer (dot plot or heatmap)",
                       description="Genes x factors of <out>.markers.tsv (`cartoagent markers`, punkst de-chisq): "
                                   "the --top genes of each factor by rank. Dot colour = log2 fold change "
                                   "(enrichment in the factor), dot area = share of the gene's molecules in "
                                   "the factor (or count). Tables from `markers --compare/--rest` are drawn as "
                                   "log2 FC between the two sides.",
                       **FC.help_example("plot markers"))
    _common(p, "markers")
    p.add_argument("--layer", "-l", help="layer to plot when the table has several (exit 3 without it)")
    p.add_argument("--factors", "-k", help="comma list of K to show, in order (default: all)")
    p.add_argument("--top", "-n", type=int, default=5, help="genes per factor (by rank, default 5)")
    p.add_argument("--style", choices=("dot", "heatmap"), default="dot",
                   help="dot (default) or heatmap. A table without per-factor counts (the Catalog's published "
                        "DE, the `markers` default) has no dot sizes: it is drawn as a heatmap (warned) unless "
                        "--pseudobulk supplies the counts")
    p.add_argument("--size", choices=("share", "count"), default="share",
                   help="dot size: share = count/gene_total (fraction of the gene's molecules in K), "
                        "or count (default share)")
    p.add_argument("--size-scale", choices=P.SIZE_SCALES, default="sqrt",
                   help="dot area ~ sqrt(size) (default, the manuscript convention) or ~ size (linear)")
    p.add_argument("--pseudobulk", help="1-vs-rest tables only: a gene x factor <out>.pseudobulk.tsv to fill "
                                        "values that are not in the markers table (otherwise they are blank) "
                                        "and missing counts; filled fold changes are the same pseudocounted "
                                        "odds ratio punkst de-chisq reports. Refused for compare tables")
    p.add_argument("--vmax", type=float, help="|log2 fold change| colour limit (default: 98th percentile)")
    p.add_argument("--orient", choices=("auto", "factors-rows", "genes-rows"), default="auto",
                   help="auto (default): factors as rows when their labels are long (names shown, longest "
                        f"> {MARKERS_LONG_LABEL} characters) and there are <= {MARKERS_MAX_GENE_COLS} genes, "
                        "else genes as rows")
    p.add_argument("--transpose", dest="orient", action="store_const", const="factors-rows",
                   help="same as --orient factors-rows (factors as rows, genes as columns)")
    p.add_argument("--no-transpose", dest="orient", action="store_const", const="genes-rows",
                   help="same as --orient genes-rows (genes as rows, factors as columns)")
    p.add_argument("--cell-mm", type=float, default=3.0, help="grid spacing in mm (default 3.0)")
    p.add_argument("--keep-low-n", action="store_true",
                   help="compare tables (`cartoagent markers --compare/--rest`): keep low_n rows and labels "
                        "absent on one side (dropped by default)")
    p.set_defaults(func=run_markers)

    p = sub.add_parser("de", help="volcano and/or dot plot of a `cartoagent de` tidy table",
                       description="Volcano (beta vs -log10 p, one facet per factor) and/or dot plot "
                                   "(genes x factors, colour = beta, size = -log10 p) of <out>.<A>_vs_<B>"
                                   ".tidy.tsv. Highlighted: fdr < --fdr and not low_n. beta > 0 = higher "
                                   "in B (the second label of the contrast). p-values and fdr are punkst's "
                                   "(conditional DE corrects for inflation); nothing is recomputed here.",
                       **FC.help_example("plot de"))
    _common(p, "de", in_help="<out>.<A>_vs_<B>.tidy.tsv file(s) from `cartoagent de` (several are concatenated)",
            out_help="output prefix (local); writes <out>.volcano.pdf/.png and/or <out>.de-dot.pdf/.png "
                     "(default: input path without .tidy.tsv)")
    p.add_argument("--style", choices=("volcano", "dot", "both"), default="volcano",
                   help="volcano (default), dot, or both (writes <out>.volcano.* and <out>.de-dot.*)")
    p.add_argument("--contrast", help="contrast to plot when the table has several (exit 3 without it)")
    p.add_argument("--factors", "-k", help="comma list of K, in order (default: factors with significant "
                                           "genes, most first, up to --max-factors)")
    p.add_argument("--max-factors", type=int, default=12,
                   help="facets / columns when -k is not given (default 12; dropped factors are logged)")
    p.add_argument("--fdr", type=float, default=0.05, help="significance: fdr below this (default 0.05)")
    p.add_argument("--keep-low-n", action="store_true",
                   help="allow low_n rows to be highlighted / selected (default: never)")
    p.add_argument("--label-top", "--top", "-n", dest="label_top", type=int, default=5,
                   help="volcano: genes labeled per direction per factor; dot: genes per direction per "
                        "factor (default 5)")
    p.add_argument("--genes", "-g", help="comma list of genes to always label (volcano) / include (dot)")
    p.add_argument("--layer", "-l", help="layer for factor colours/names with -d or --colors (default: the "
                                         "table's layer, from its `layer` column or the <out>.de.provenance.json "
                                         "`cartoagent de` wrote, else the Dataset's model; exit 3 when it has "
                                         "several)")
    p.add_argument("--ncol", type=int, help="volcano facets per row (default min(4, n))")
    p.add_argument("--panel-mm", type=float, default=38.0, help="volcano facet width in mm (default 38)")
    p.add_argument("--ymax", type=float, help="cap -log10 p (default: 99th percentile of significant rows "
                                             "x 1.1); capped and infinite points are drawn as triangles")
    p.add_argument("--vmax", type=float, help="dot: |beta| colour limit (default 98th percentile)")
    p.add_argument("--cell-mm", type=float, default=3.0, help="dot: grid spacing in mm (default 3.0)")
    p.set_defaults(func=run_de)

    p = sub.add_parser("similarity", help="heatmap of a `cartoagent compare-models` table (model A x model B)",
                       description="Factor x factor heatmap of <out>.compare-models.tsv. Rows = model A, "
                                   "columns = model B, ordered so the Hungarian matches lie on the diagonal; "
                                   "matched cells are boxed. Descriptive (no p-values).",
                       **FC.help_example("plot similarity"))
    _common(p, "similarity", in_help="<out>.compare-models.tsv from `cartoagent compare-models`",
            out_help="output prefix (local); writes <out>.similarity.pdf/.png (default: input path without "
                     ".compare-models.tsv)")
    add_similarity_args(p)
    p.set_defaults(func=run_similarity)

    p = sub.add_parser("panel", help="compose PNG images into a labeled multi-panel figure",
                       description="Place PNG images (maps, DAPI crops) side by side at one common µm scale "
                                   "(read from each image's sidecar or provenance JSON, or --um-per-px), with "
                                   "titles, one scale bar, optional ROI outlines and colour legends. An image "
                                   "that already carries a scale bar (drawn with `cartoagent draw --scalebar`, "
                                   "which notes it in the image's sidecar JSON) gets no second bar here. The PDF "
                                   "keeps every image pixel; the PNG preview is at --dpi.",
                       **FC.help_example("plot panel"))
    p.add_argument("images", nargs="+", metavar="PNG", help="images, in panel order")
    _common(p, "panel", inputs=False, out_help="output prefix (local); writes <out>.panel.pdf/.png (default: "
                                               "the first image path without its last suffix part)")
    p.add_argument("--titles", action="append", default=None, metavar="TITLES",
                   help="comma list of panel titles (default: from file names). For titles that hold a comma, "
                        "repeat the option, once per image: --titles 'A, first' --titles 'B, second'. With "
                        "--one-letter: the titles of the tiles, in a line under the strip")
    p.add_argument("--ncol", type=int, help="panels per row (default: all in one row)")
    p.add_argument("--panel-mm", type=float, default=40.0,
                   help="width in mm of the widest image (default 40); every image is drawn at that image's mm "
                        "per µm, so a row of several images is about their number x MM wide, plus 2 mm between "
                        "two images. To set the width of the whole row instead, give --print-width-mm")
    p.add_argument("--um-per-px", help="micrometres per pixel: one value, or a comma list per image "
                                       "(default: read from sidecar/provenance JSON next to each image)")
    p.add_argument("--scale-bar", type=float,
                   help="scale bar length in µm (default: auto); 0 = none. Never drawn on an image that already "
                        "carries one from `cartoagent draw --scalebar` (said in the log)")
    p.add_argument("--scale-bar-color", default="white", help="scale bar colour (default white)")
    p.add_argument("--scale-bar-where", choices=PP.BAR_PLACES, default=None,
                   help="draw the scale bar in the print style: a bar 0.5 mm thick with its label beside it, in "
                        "readable units ('200 µm', '2 mm'). black-space puts it in the lowest empty (background) "
                        "place of the map; lower-left, lower-right, upper-left and upper-right in that corner, "
                        "1.2 mm from its two edges, so the same place on every image of one size (for a row of "
                        "items that must look alike, give every item the same corner). Default: the print style "
                        "at lower-right when --scale-bar-pt or --scale-bar-label is given, else a thin bar with "
                        "its label above it. When --legend-inside-where puts the legend in the bar's corner, the "
                        "bar goes to the nearest free corner (said in the log)")
    p.add_argument("--scale-bar-pt", type=float, metavar="PT",
                   help="size of the scale bar label in points, e.g. 7 (the same as --text-pt scalebar=PT)")
    p.add_argument("--scale-bar-label", metavar="TEXT",
                   help="text beside the scale bar instead of the length, e.g. '200 µm' ('' for a bar alone)")
    p.add_argument("--legend", action="append", default=[], metavar="LAYER[:TSV[:K,K..]]",
                   help="add a legend for a layer's colour table (TSV, or from -d); optional K list. Repeatable")
    p.add_argument("--legend-title", action="append", default=[],
                   help="titles for the legends, in order (default: the layer's name). An empty title "
                        "(--legend-title \"\") draws that legend with no heading line")
    p.add_argument("--legend-no-title", action="store_true",
                   help="draw the --legend legends with no heading line at all: the first row of entries starts "
                        "at the top of the legend")
    p.add_argument("--legend-gap-mm", type=float, metavar="MM",
                   help="the space in mm between the bottom of the images and the top of the --legend legends "
                        "below them (default 1.5; 0 puts the legend directly under the images). With "
                        "--strip-mm the figure's height still holds the legend exactly")
    p.add_argument("--legend-pad-mm", type=float, metavar="MM",
                   help="the space in mm between the rows of entries of the --legend legends (default: a quarter "
                        "of the legend's text size)")
    p.add_argument("--legend-inside", action="append", default=[], metavar="LAYER:[COLORS.tsv:]K,K",
                   help="a legend drawn inside the map, in its empty (background) space: one line per label K, a "
                        "1.6 mm colour square and 'K name' in 5 pt bold (size: --text-pt inside=PT; text by "
                        "--label-mode). It goes to the first place where under 0.3 %% of its box is drawn; when "
                        "there is none, under 3 %%, then 5 %% (said in the log); the top-most place, on the left "
                        "half when two are level. Colours and names: COLORS.tsv (a `cartoagent "
                        "draw` legend.tsv), --colors LAYER:TSV or -d. Give it once for every image, or once per "
                        "image in order ('-' for an image without one)")
    p.add_argument("--legend-inside-where", choices=PP.INSIDE_PLACES, default=None,
                   help="where the --legend-inside legend goes. auto (the default): the first empty place, as "
                        "described there, so it can differ from image to image. upper-left, upper-right, "
                        "lower-left, lower-right: that corner on every image, also over the map (then in a box, "
                        "see --legend-inside-box). top-row, bottom-row: all entries in one row along the top or "
                        "bottom edge, starting at the left, on a second row only when wider than the map. A scale "
                        "bar in the same corner goes to another corner (said in the log)")
    p.add_argument("--legend-inside-ncol", type=int, metavar="N",
                   help="columns of the --legend-inside legend (default 1; with top-row or bottom-row as many as "
                        "the entries, so one row)")
    p.add_argument("--legend-inside-box", nargs="?", const="on", default=None, metavar="on|off|KEY=VALUE,..",
                   help="a box behind the --legend-inside legend so that it reads over the map: on, off, or its "
                        "look as a comma list of fill=HEX (default: the --background colour), alpha=0..1 (0.6), "
                        "edge=HEX or none (default: the text colour), edge-pt=PT (0.3) and pad-mm=MM (0.5), e.g. "
                        "fill=#000000,alpha=0.6,edge=#ffffff,edge-pt=0.3,pad-mm=0.5. Default: no box where the "
                        "legend lies in empty space; a box when a corner or row of --legend-inside-where has "
                        "over 0.3 %% drawn under it, and when auto finds no place under 5 %% drawn (said in the "
                        "log)")
    p.add_argument("--legend-inside-chip", choices=PP.INSIDE_CHIPS, default=None,
                   help="the colour mark of each --legend-inside line: square (the default: a 1.6 mm colour "
                        "square, then 'K name') or number (the label number K written inside a larger colour "
                        "square, in white or black whichever reads on that colour, then the name)")
    p.add_argument("--legend-inside-weight", choices=PP.INSIDE_WEIGHTS, default=None,
                   help="weight of the --legend-inside text (default bold)")
    p.add_argument("--legend-inside-offset-mm", metavar="DX,DY",
                   help="with a corner or row of --legend-inside-where: the space in mm between the legend (its "
                        "box) and the side edge, then the top or bottom edge of the image (default 1.2,1.2, as "
                        "the scale bar)")
    p.add_argument("--legend-shares", metavar="COMPOSITION.tsv[:ROI]",
                   help="with --legend-inside: add each label's share to its line ('K name 77.7%%'), 100 x the "
                        "`fraction` column of a `cartoagent composition` table, to one decimal; name the ROI when "
                        "the table holds several")
    p.add_argument("--legend-merge", action="store_true",
                   help="merge all --legend tables into one compact legend (unique entries, ordered by K: with "
                        "`cartoagent draw --groups` legends, the groups-file order); --legend-title gives its "
                        "title")
    p.add_argument("--legend-ncol", type=int,
                   help="legend columns (default: per legend up to 12 rows each; merged: as many as fit the width)")
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="the groups file of `cartoagent draw --groups` legends: with --label-mode members:name or "
                        "'name (members)', each group's entry lists the layer's K it holds (label names from -d; "
                        "without -d only rules that name a K are used). A legend TSV with a `members` column needs "
                        "no groups file")
    p.add_argument("--roi", "-r", action="append", default=[], help="ROI GeoJSON outline to overlay (needs "
                                                                    "image bounds in µm). Repeatable")
    p.add_argument("--roi-style", choices=("dashed", "solid"), default="dashed",
                   help="line of the --roi outlines (default dashed)")
    p.add_argument("--overlay", action="append", default=[], metavar="FILE.yaml",
                   help="marks drawn over every image that has µm bounds, from a YAML file with one list "
                        "`overlays:`; each entry is a layer, drawn in the order given, in the image's µm frame "
                        "and orientation (as --roi). Kinds: lines (file: GeoJSON lines; feature, style "
                        "solid|dashed|dotted, width_pt, color), polygons (file: GeoJSON; feature, edge colour or "
                        "none, fill colour or \"@PROPERTY\" for one colour per value, colors, alpha, style, "
                        "width_pt), circles (file: TSV; x, y column names, r_um, style, width_pt, color), markers "
                        "(file: TSV; x, y, text column names, shape arrowhead|dot, size_mm, text_pt, color, r_um = "
                        "the tip stops this far from the point, direction auto|N|NE|E|SE|S|SW|W|NW = the side of "
                        "the point the mark and its text stand on; auto: the free side nearest the image centre, "
                        "inside the map, clear of other marker texts, the legend inside the map and the scale "
                        "bar). Any layer: `key: TEXT` adds a line to the --legend-inside legend. Paths are read "
                        "relative to the file. Writes OUT.overlays.tsv, one row per drawn mark. Repeatable")
    p.add_argument("--roi-labels", nargs="?", const="name", choices=("name", "none"), default=None,
                   help="write each ROI's name (the name CartoScope shows) beside its outline, in bold with a "
                        "thin halo, at --roi-label-pt at print: outside the outline, on the side with the most "
                        "empty (background) space; with a short leader line when no place touches the outline; "
                        "off every outline, outside every region, and never on another name, the legend inside "
                        "the map, the scale bar, the inset or the box that marks the inset's field. A name with "
                        "no such place is written inside its own region when it fits there (a region that fills "
                        "the map or has no room around it), else where it covers the least of the outlines, or "
                        "left out when even that would cover another name; the log names each such name. "
                        "'none' (the default): no names. The result lists where each name went ('roi' -> "
                        "'labels', status beside, leader, inside, forced, left out or outside = not on this "
                        "image)")
    p.add_argument("--roi-label-pt", type=float, metavar="PT",
                   help="size of the ROI names in points at print (default 6)")
    p.add_argument("--roi-label-color", metavar="HEX",
                   help="colour of the ROI names (default: each name in the colour of its outline, which is "
                        "white unless --roi-colors or --roi-highlight changes it); the halo is black, or white "
                        "behind a dark colour")
    p.add_argument("--roi-colors", metavar="HEX,HEX..",
                   help="outline colours, one per ROI in the order of the -r files (default: all white)")
    p.add_argument("--roi-highlight", action="append", default=[], metavar="NAME[:HEX]",
                   help="draw the outline of this ROI in a second colour (default #ffd92f, yellow) so that it "
                        "stands out, e.g. --roi-highlight R1 or --roi-highlight R1:#ff5050. Repeatable")
    p.add_argument("--letters", nargs="?", const="left", choices=("left", "top"), default=None,
                   help="add bold panel letters, continuing past z / Z (aa, ab ...): 'left' (the default when given "
                        "alone) puts a, b, c ... left of each title; 'top' puts A, B, C ... above each panel, left edge "
                        "on the panel's left edge, with the title beside the letter (the print style)")
    p.add_argument("--first-letter", "--letter", metavar="L",
                   help="first panel letter, e.g. P to continue a figure from another page; its case sets the case "
                        "(default a with --letters left, A with --letters top). With --strip-mm: the letter of "
                        "the image (--letter E), and of the following images when there are several (with "
                        "--one-letter: the one letter of the whole row)")
    p.add_argument("--background", default="black",
                   help="colour behind transparent image pixels (default black, as in punkst draw images)")
    p.add_argument("--orient", default=None, metavar="SPEC",
                   help="orient raw images here (as `cartoagent draw --orient`: yup, rot90, yup+rot90 ...). "
                        "Images drawn with `--orient` are read as oriented from their provenance without it")
    p.add_argument("--rotate-deg", type=float, metavar="A", help="extra clockwise angle with --orient (as "
                                                                 "`cartoagent draw`)")
    p.add_argument("--same-scale", action="store_true",
                   help="every image must carry its µm/px (sidecar JSON of `cartoagent draw`, or --um-per-px; exit 4 "
                        "naming the images without one); all are laid out at one mm per µm (the widest gets "
                        "--panel-mm) and every row gets its own scale bar. Use it for grids of whole Samples or "
                        "fields at one magnification")
    g = p.add_argument_group("an inset (a closer view over a corner of one image)")
    g.add_argument("--inset", metavar="IMAGE.png",
                   help="a second `cartoagent draw` image of a small box, shown over a corner of the image whose "
                        "µm bounds hold it, with a white 0.8 pt border; the box it shows is marked on that image "
                        "with a solid white 0.6 pt line. Both images need their `cartoagent draw` sidecar")
    g.add_argument("--inset-pos", choices=PP.CORNERS, default="lower-left", help="corner of the inset (default "
                                                                                 "lower-left)")
    g.add_argument("--inset-frac", type=float, default=0.5, metavar="F",
                   help="width of the inset as a fraction of its panel's width (default 0.5)")
    g.add_argument("--inset-scale-bar", type=float, metavar="UM",
                   help="scale bar of the inset in µm, at its lower right (default: none)")
    g = p.add_argument_group("letter-and-title strip (items made one by one that must line up on a page)")
    g.add_argument("--strip-mm", type=float, metavar="MM",
                   help="keep a strip exactly MM high above the image for its letter and title, with or without "
                        "a title, and write the figure at exactly its laid-out size (no margin). Items made one "
                        "by one with the same --strip-mm and --panel-mm then line up in `cartoagent figures "
                        "compose`. The letter (--letter A) is bold at the strip's top left; the title (--title, "
                        "or --titles for several images; type \\n for a line break) is bold, its bottom just "
                        "above the image, starting 1.2 mm right of the letter (--title-gap-mm). 7.53 holds a 14 pt letter and two "
                        "7 pt title lines. Text sizes then default to label 7, letter 14, scalebar 7, legend 7 pt")
    g.add_argument("--title-gap-mm", type=float, metavar="MM",
                   help="with --strip-mm: the space in mm between the right edge of the letter and the start of "
                        "the title (default 1.2); with --one-letter, the same for the row's title. A strip "
                        "without a letter is not changed. E.g. --title-gap-mm 2.2")
    g.add_argument("--one-letter", action="store_true",
                   help="with --strip-mm and several images in one row: the row is ONE panel. The strip, still "
                        "exactly --strip-mm high and as wide as the row, gets one letter (--letter C) and one "
                        "panel title (--title); --titles become the titles of the tiles, 7 pt (--text-pt tile=PT), "
                        "in a line of their own under the strip, each above its tile (the item is then that "
                        "line higher: 'tile_titles' in the result gives its height). Scale bars, --legend-inside "
                        "and outlines still go on single tiles. E.g. --strip-mm 7.53 --letter C --title 'Panel "
                        "title' --titles 'i,ii,iii,iv' --one-letter")
    g = p.add_argument_group("overview row (a whole-section locator above the panels)")
    g.add_argument("--overview", metavar="OVERVIEW.png",
                   help="put this image in a row above the panels, with a white box around the panels' field and "
                        "dashed lines from the box down to the panel row. It needs a `cartoagent draw` sidecar with "
                        "µm bounds: draw it with `cartoagent draw raster --raster dapi` (or hne) or `cartoagent draw "
                        "molecules --density` over the whole Sample at a coarse --scale (e.g. 5); it may be drawn "
                        "with --orient (the box follows its µm -> pixel map)")
    g.add_argument("--overview-box", metavar="ROI|XMIN,YMIN,XMAX,YMAX",
                   help="field marked on the overview: a GeoJSON file (the bounding box of its ROIs) or a µm box "
                        "(default: the union of the panels' µm bounds from their sidecars)")
    g.add_argument("--overview-mm", type=float, metavar="MM",
                   help="overview width in mm (default: the width of the panel rows; e.g. 183 for a full page)")
    g.add_argument("--connectors", "--overview-connectors", choices=("dashed", "none", "sides"), default="dashed",
                   help="lines from the box's lower corners to the outer top corners of the panel row (default "
                        "dashed). sides: dashed lines (black under white) from the box's left corners to the "
                        "image's left edge, at the heights of its top and bottom, and the same on the right, so "
                        "that on a page they meet the panels placed left and right of it. For a locator that is "
                        "an item of its own, give the whole-section image as the only image with --overview-box "
                        "and --connectors sides (no --overview): the box and the lines are drawn on it")
    g.add_argument("--overview-scale-bar", type=float, metavar="UM",
                   help="overview scale bar in µm (default: auto, about a fifth of its width; 0 = none)")
    g = p.add_argument_group("print size (a figure placed at 100 %)")
    g.add_argument("--print-width-mm", type=float, metavar="MM",
                   help="lay the figure out at exactly this printed width (e.g. 180 for a full page, 89 for one "
                        "column): the panels widen or shrink together, keeping one mm per µm, until the widest row "
                        "fills it (--panel-mm is then only the starting size); every --text-pt size is in points at "
                        "this width. The PDF and PNG are exactly MM wide, text stays editable (TrueType in the PDF, "
                        "text in the SVG), and images keep every pixel in the PDF. Images under 300 dpi at that size "
                        "are warned about (`cartoagent figures check` fails them)")
    g.add_argument("--text-pt", metavar="KEY=PT,..",
                   help="text sizes in points at print, e.g. label=7,letter=13. Keys: label (panel titles), letter "
                        "(panel letters), legend, scalebar, note (--absent-note and expansion notes), inside "
                        "(--legend-inside, default 5), tile (the tile titles of --one-letter, default 7). "
                        "Defaults with --print-width-mm: label 7, letter 13, legend 6, scalebar 6, note 6; without it the figure "
                        "style (--font-size)")
    g.add_argument("--absent-note", metavar="TEXT",
                   help="an image path that does not exist (or '-') becomes a grey cell with this note, as large as "
                        "the other panels of its row, e.g. 'not on this panel' (without it a missing image exits 4)")
    g.add_argument("--svg", action="store_true",
                   help="also write <out>.panel.svg with editable text (for vector-heavy panels; a raster map in an "
                        "SVG only wraps the image)")
    for a in p._actions:           # --title is the one image's title here, not a figure title
        if a.dest == "title":
            a.help = ("title of the image when there is one image (commas kept; with --strip-mm type \\n for a "
                      "line break). For several images use --titles; with --one-letter, the title of the whole row")
    p.set_defaults(func=run_panel)

    register_subcommands(sub, "cartoagent.commands._plot")   # dotplot, marker-shares, ceiling, da, profile, ...


def _groups_arg(p):
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="aggregate the labels to label groups first (a groups file; see `cartoagent groups draft`)")


def _apply_groups(df, args, kind):
    """(table, grouped?) after an optional --groups aggregation; resolves the grouped defaults."""
    if getattr(args, "groups", None):
        groups = G.load_groups(args.groups)
        df = (G.aggregate_composition if kind == "composition" else G.aggregate_crosstab)(df, groups)
        log.info("aggregated the %s table to %d groups of %s", kind, len(groups.names), args.groups)
    grouped = "groups" in df.columns and df["groups"].notna().any()
    if args.label_mode is None:
        args.label_mode = "name" if grouped else "K:name"
    return df, grouped


def _csv(s, cast=str):
    return [cast(x.strip()) for x in str(s).split(",") if x.strip()] if s else []


def _read(inputs, kind):
    frames = []
    for i, path in enumerate(inputs):
        if not Path(path).exists():
            raise UserFixableError(f"input not found: {path}")
        df = read_tsv(path)
        if kind == "crosstab":     # a table written before 2026-12-03 calls log2fc log2or (the same number)
            df = _lite.load("crosstab", needs=("old_columns",)).old_columns(df)
        missing = [c for c in COLUMNS[kind] if c not in df.columns]
        if missing:
            raise UserFixableError(f"{path}: not a {kind} table, missing columns {missing} "
                                   f"(expected {' '.join(COLUMNS[kind])})")
        df["_file"] = i
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    df.attrs["files"] = [str(p) for p in inputs]
    return df


def _file_label(path):
    n = Path(path).name
    for suf in (".gz", ".tsv", ".composition", ".crosstab"):
        n = n.removesuffix(suf)
    return n


def unit_rois(df, keys):
    """Make `roi` unique per sample: `sample/roi` when the table holds several samples (`dataset/
    sample/roi` if a sample id repeats across datasets); for tables without a `sample` column, the
    file stem prefixes ROIs whose `keys` rows repeat across input files. Keeps the bare name in
    `roi_name`. Returns the identity used ('single', 'sample', 'dataset/sample' or 'file')."""
    df["roi"] = df["roi"].astype(str)
    df["roi_name"] = df["roi"]
    how = "single"
    if "sample" in df.columns and df["sample"].notna().any():
        smp = df["sample"].fillna("").astype(str)
        dset = df["dataset"].fillna("").astype(str) if "dataset" in df.columns else pd.Series("", index=df.index)
        ids = set(zip(dset, smp))
        if len(ids) > 1:
            if len({s for _, s in ids}) == len(ids):
                df["roi"] = smp + "/" + df["roi_name"]
                how = "sample"
            else:
                df["roi"] = dset + "/" + smp + "/" + df["roi_name"]
                how = "dataset/sample"
    elif "_file" in df.columns and df["_file"].nunique() > 1:
        dup = df.duplicated(keys, keep=False) & (df.groupby(keys)["_file"].transform("nunique") > 1)
        if dup.any():
            files = df.attrs.get("files") or []
            labs = {i: _file_label(f) for i, f in enumerate(files)}
            if len(set(labs.values())) < len(labs):
                labs = {i: f"{v}#{i + 1}" for i, v in labs.items()}
            df["roi"] = df["_file"].map(labs) + "/" + df["roi_name"]
            how = "file"
            log.warning("ROI names repeat across input files and the tables have no `sample` column: "
                        "showing them as <file>/<roi>")
    if how in ("sample", "dataset/sample"):
        log.info("table holds %d samples: ROIs shown as %s/roi", df.groupby(
            [c for c in ("dataset", "sample") if c in df.columns]).ngroups, how)
    return how


def select_rois(df, want):
    """Unit ROI labels in order for --rois/--roi entries (full label or bare ROI name)."""
    have = list(dict.fromkeys(df["roi"]))
    if not want:
        return have
    out, bad = [], []
    for w in want:
        hit = [r for r in have if r == w] or list(dict.fromkeys(df.loc[df["roi_name"] == w, "roi"]))
        if not hit:
            bad.append(w)
        out += [h for h in hit if h not in out]
    if bad:
        raise UserFixableError(f"ROI(s) {bad} not in the table (have {have})")
    return out


def parse_keep(specs):
    """--keep values ('K,K' or 'LAYER:K,K', repeatable) -> {layer or '*': [K]}."""
    out = {}
    for spec in specs or []:
        layer, sep, ks = spec.rpartition(":") if ":" in spec else ("*", "", spec)
        try:
            vals = _csv(ks, int)
        except ValueError:
            raise UserFixableError(f"--keep needs K,K or LAYER:K,K with integer K, got '{spec}'")
        out.setdefault(layer or "*", [])
        out[layer or "*"] += [k for k in vals if k not in out[layer or "*"]]
    return out


def _out_prefix(args, kind, first_input):
    if args.out:
        out = str(args.out)
        return out if out.endswith(f".{kind}") else f"{out}.{kind}"
    s = re.sub(r"\.tsv(\.gz)?$", "", str(first_input))
    return s if s.endswith(f".{kind}") else f"{s}.{kind}"


class Palette:
    """Per-layer color/name lookup with the documented priority; remembers what it used."""

    def __init__(self, args):
        from cartoagent import names as nmod
        self.args, self.tables, self.sources, self._ds = args, {}, {}, None
        # --names LAYER:TSV: {model id: Names table}; applied by K over every other name source (name_override)
        self.name_tables = nmod.parse_overrides(getattr(args, "names", None) or [])
        self.draft_names = bool(getattr(args, "draft_names", False))
        self.names_used = {}
        args._names_used = self.names_used
        for spec in getattr(args, "colors", None) or []:
            layer, _, path = spec.partition(":")
            if not path:
                raise UserFixableError(f"--colors needs LAYER:TSV, got '{spec}'")
            t = P.read_colors(path, layer=layer)
            if layer in self.tables:   # repeated: later tables override earlier ones per K
                t, _ = P.colmod.override(self.tables[layer], t)
                path = f"{self.sources[layer]} + {path}"
            self.tables[layer] = t
            self.sources[layer] = path

    def dataset(self):
        """The -d Dataset, for names and colours only. On a Multi-sample dataset without -s, the Sample is
        taken from the tables' `sample` column when it holds exactly one, else the first Sample: the model
        (names, colours) is shared by all Samples of a Multi-sample dataset, so the choice does not change
        the plot (logged)."""
        if self._ds is None and getattr(self.args, "dataset", None):
            from cartoagent.dataset import open_dataset
            # without -o the output goes next to the first input, so that path locates the Runbook
            # (and its Aliases) just as an --out path would
            out = getattr(self.args, "out", None) or next(iter(getattr(self.args, "inputs", None) or []), None)
            kw = {"runbook": getattr(self.args, "runbook", None), "out": out}
            sample = getattr(self.args, "sample", None)
            try:
                self._ds = open_dataset(self.args.dataset, sample=sample, **kw)
            except AmbiguousError as e:
                if sample or not e.choices or not getattr(e, "needs_sample", False):
                    raise
                pick = self._table_sample(e.choices) or e.choices[0]
                log.info("%s has several Samples (%s) and no -s: using '%s' for names and colours "
                         "(shared by the Samples of one fit)", self.args.dataset, ", ".join(e.choices), pick)
                self._ds = open_dataset(self.args.dataset, sample=pick, **kw)
        return self._ds

    def _table_sample(self, choices):
        seen = set()
        for path in getattr(self.args, "inputs", None) or []:
            try:
                head = pd.read_csv(path, sep="\t", nrows=5000, usecols=lambda c: c == "sample")
            except (ValueError, OSError):
                continue
            if "sample" in head:
                seen |= set(head["sample"].dropna().astype(str))
        seen &= set(map(str, choices))
        return next(iter(seen)) if len(seen) == 1 else None

    def name_override(self, layer, single_fallback=False):
        """{K: name} from the --names table of `layer` (its model id; '<cm>-cell' and '<cm>' share one table):
        approved rows, plus draft rows with --draft-names. single_fallback: the table's layer is not known (a DE
        table without a layer): no table matches it, so the one --names table applies when exactly one is given.
        Records what it applied in self.names_used (provenance)."""
        from cartoagent import names as nmod
        mid = None
        if layer is not None:
            try:
                mid = nmod._model_of(layer)
            except Exception:   # noqa: BLE001 - an odd layer id: no table applies
                mid = None
        path = self.name_tables.get(mid)
        if path is None and single_fallback and len(self.name_tables) == 1:
            (mid, path), = self.name_tables.items()
            log.info("--names %s applied to the table's labels (the table names no layer)", path)
        if path is None and layer is not None:
            # the active Runbook's Names table (runbook.yaml `names:`), which wins over the names an input table
            # carries (those were written when the table was computed, possibly before the Names table changed)
            ds = self.dataset()
            if ds is not None:
                try:
                    path = nmod.runbook_table(ds, layer)
                except Exception:   # noqa: BLE001 - no Runbook names for this layer
                    path = None
        if path is None:
            return {}
        rows = nmod.applied_rows(path, draft=self.draft_names)
        key = str(layer if layer is not None else mid)
        if key not in self.names_used:
            draft = sorted(k for k, (_, st) in rows.items() if st == "draft")
            self.names_used[key] = {"table": str(path), "applied_k": sorted(rows), "draft_k": draft,
                                    "draft_names": self.draft_names}
            if draft:
                log.warning("%s: draft names applied for K %s (--draft-names): the figure and its caption must say "
                            "'draft names'", key, nmod._ranges(draft))
        return {int(k): name for k, (name, _) in rows.items()}

    def table(self, layer, ks=(), names=None, hexes=None, relabel=True, single_fallback=False):
        """Color table (K name hex) for a layer covering `ks`; names/hexes: K -> value from the
        input table, which fill in when no explicit table is given. relabel: apply the layer's --names table
        last (False for grouped tables, whose K are groups)."""
        names = dict(names or {})
        if layer not in self.tables:
            if hexes:
                ks_all = sorted(set(hexes))
                t = P.colmod.make_table(ks_all, [hexes[k] for k in ks_all])
                src = "input table"
            elif self.dataset() is not None:
                from cartoagent import layers as L
                lay = L.resolve(self.dataset(), layer)
                t = lay.colors.copy()
                names = {**{int(k): v for k, v in lay.names.items()}, **names}
                src = f"dataset {self.dataset().name}"
            else:
                t = P.generated_colors(ks)
                src = "generated"
                log.warning("no colors for layer '%s': using a generated palette (give --colors or -d)", layer)
            self.tables[layer], self.sources[layer] = t, src
        t = self.tables[layer].copy()
        have = set(t["K"].astype(int))
        extra = [int(k) for k in ks if int(k) not in have and int(k) >= 0]
        if extra:
            log.warning("layer '%s': %d label(s) without a color -> grey", layer, len(extra))
            t = pd.concat([t, P.colmod.make_table(extra, [P.colmod.MISSING_HEX] * len(extra))])
        if names:
            t["name"] = [names.get(int(k), n) for k, n in zip(t["K"], t["name"])]
        if relabel:
            ov = self.name_override(layer, single_fallback=single_fallback)
            if ov:
                t["name"] = [ov.get(int(k), n) for k, n in zip(t["K"], t["name"])]
        return t.sort_values("K").reset_index(drop=True)


def _finish(fig, prefix, args, inputs, params, notes=None, native_pdf_images=False, saver=None):
    """Save <prefix>.{pdf,png} and <prefix>.plot.provenance.json; print the paths. Returns the figure paths
    (empty under --dry-run) and records them in args._written (the command's result) when present.
    saver: callable(fig, prefix) -> [pdf, png, ...] in place of plotting.save_figure."""
    if tools.is_dry_run():
        import matplotlib.pyplot as plt
        plt.close(fig)
        log.info("dry-run: would write %s.{pdf,png,plot.provenance.json}", prefix)
        return []
    trim = T.from_args(args)             # --trim: also a saver's files are cut to what is drawn (cartoagent.trim)
    with T.trimming(trim):
        paths = saver(fig, prefix) if saver else P.save_figure(fig, prefix, dpi=args.dpi,
                                                                native_pdf_images=native_pdf_images)
    if trim:                             # recorded only with --trim: the Record of other calls is as before
        params = dict(params or {}, trim=dict(trim.report))
        if isinstance(params.get("size_mm"), list):      # a size the command recorded: the size written
            params["size_mm"] = list(trim.report["size_mm"])
        log.info("%s: trimmed to %g x %g mm", Path(str(prefix)).name, *trim.report["size_mm"])
    params, notes = _names_provenance(args, params, notes)
    # <prefix>.plot.provenance.json: `cartoagent markers -o X` then `cartoagent plot markers -o X` (or the
    # default -o, the input minus .tsv) share <X>.markers; a plain <prefix>.provenance.json would overwrite
    # the analysis provenance (argv, notes) with the plot's.
    prov = tools.write_provenance(prefix, kind="plot", inputs=inputs, outputs=paths, params=params, notes=notes)
    for p in paths + ([str(prov)] if prov else []):
        echo(p)
    written = getattr(args, "_written", None)
    if isinstance(written, list):
        entry = {"prefix": str(prefix), "pdf": paths[0], "png": paths[1], "provenance": str(prov) if prov else None}
        if len(paths) > 2 and str(paths[2]).endswith(".svg"):      # the .svg of `plot panel --svg`
            entry["svg"] = paths[2]
        tables = [q for q in paths[2:] if str(q).endswith(".tsv")]   # e.g. OUT.overlays.tsv of --overlay
        if tables:
            entry["tables"] = tables
        if trim:
            entry["trim"] = dict(trim.report)
            entry["size_mm"] = trim.report["size_mm"]
        written.append(entry)
    return paths


def _names_provenance(args, params, notes):
    """params/notes with the --names tables a figure used: params `names` {layer: table}, `draft_names`, and
    `names_note` 'draft names' when a draft row was applied (the caption must then say so); notes `names` with
    the K each table relabelled."""
    used = getattr(args, "_names_used", None)
    if not used:
        return params, notes
    params = dict(params or {})
    params["names"] = {k: v["table"] for k, v in used.items()}
    params["draft_names"] = bool(getattr(args, "draft_names", False))
    if any(v["draft_k"] for v in used.values()):
        params["names_note"] = "draft names"
    notes = dict(notes or {})
    notes["names"] = used
    return params, notes


def _names_note(args):
    used = getattr(args, "_names_used", None) or {}
    return "draft names" if any(v["draft_k"] for v in used.values()) else None


def _start(args):
    """Begin a plot command: style, and an empty list of written figures (see _finish/_result)."""
    P.style(args.font_size)
    args._written = []
    blank_title(args)


def blank_title(args):
    """True when --title was given blank ('' or spaces): the figure has no title and keeps no line for it.
    args.title then becomes '' and args._no_title True, so `if args.title:` draws nothing; a command whose title
    has a default takes it through title_of."""
    t = getattr(args, "title", None)
    blank = isinstance(t, str) and not t.strip()
    if blank:
        args.title = ""
    args._no_title = blank
    return blank


def title_of(args, default):
    """The figure title: --title, else `default`; '' when --title was given blank (no title, no empty line)."""
    if getattr(args, "_no_title", False):
        return ""
    return getattr(args, "title", None) or default


def _result(args, kind, **extra):
    """The command's result dict: kind, figures [{prefix, pdf, png, provenance}], outputs (flat) + extra
    (+ names_note 'draft names' when --draft-names applied a draft row)."""
    figs = list(getattr(args, "_written", None) or [])
    out = {"kind": kind, "figures": figs,
           "outputs": [p for f in figs for p in (f["pdf"], f["png"], f.get("svg"), f["provenance"]) if p],
           "dry_run": tools.is_dry_run()}
    if getattr(args, "_names_used", None):
        out["names"] = {k: v["table"] for k, v in args._names_used.items()}
        out["names_note"] = _names_note(args)
    out.update(extra)
    return out


def _lab(args, k, name, members=None):
    """plotting.label_text with the command's --label-mode, --max-members and --name-genes."""
    return P.label_text(k, name, args.label_mode, members=members, max_members=getattr(args, "max_members", None),
                        name_genes=getattr(args, "name_genes", None))


def _entries(args, table, ks, members=None, mode=None):
    """plotting.table_entries with the command's label options."""
    return P.table_entries(table, ks, mode or args.label_mode, members=members,
                           max_members=getattr(args, "max_members", None), name_genes=getattr(args, "name_genes", None))


def table_members(df, layer_col="layer", k_col="K", members_col="members", background_col="background"):
    """{layer: {K: [member K]}} of a grouped table's members column ('K,K'); background rows get [] (a legend
    shows 'All other' without members). {} when the table has no such column."""
    if members_col not in df.columns:
        return {}
    out = {}
    bg = df[background_col] if background_col in df.columns else pd.Series(False, index=df.index)
    for lay, k, m, b in zip(df[layer_col], df[k_col], df[members_col], bg):
        if pd.isna(k):
            continue
        is_bg = str(b).strip().lower() in G.TRUE if not isinstance(b, (bool, np.bool_)) else bool(b)
        if is_bg or m is None or (isinstance(m, float) and np.isnan(m)):
            vals = []
        elif isinstance(m, (int, float, np.number)):          # one member, read as a number
            vals = [str(int(m))]
        else:
            vals = [x.strip() for x in str(m).split(",") if x.strip()]
        out.setdefault(lay, {})[int(k)] = vals
    return out


def _kv(d):
    return {int(k): v for k, v in d.items()}


# ---------------------------------------------------------------- composition

def composition_bars(df, layers, rois, top, min_fraction, missing, keep=None, sort_k=False, order=None,
                     last=None):
    """Segments per bar. Returns (bars, kept, lumped): bars = [(roi, layer, coverage, [(K|'other'|
    'missing', width)])], kept = {layer: [K by total fraction]}, lumped = {layer: {K: max fraction}}.
    keep = {layer or '*': [K]}: labels always kept (added to the --top / --min-fraction selection).
    order (--segment-order): None = by total fraction (by K with sort_k); 'given' = the order of the labels in
    `df`; 'share' = by total fraction with the K of last = {layer: {K}} (background groups) at the end.
    The choice is cartoagent-lite's (composition.bars), which its own bar figure uses too."""
    from cartoagent import lite as _lite
    return _lite.load("composition", needs=("bars",)).bars(df, layers, rois, top, min_fraction, missing, keep,
                                                           sort_k=sort_k, order=order, last=last, note=log.warning)


def _read_composition(args):
    """The tables of `plot composition`: composition tables, or crosstab tables read as one bar per label of layer A
    (cartoagent-lite's crosstab.as_composition). A crosstab has no coverage to print, and --missing nothing to show."""
    from cartoagent import lite as _lite
    heads = [set(read_header(p)) if Path(p).exists() else set() for p in args.inputs]
    cross = [set(COLUMNS["crosstab"]) <= h for h in heads]
    if not any(cross):
        return _read(args.inputs, "composition")
    if not all(cross):
        raise UserFixableError("give composition tables or crosstab tables, not both")
    if args.missing:
        raise UserFixableError("--missing needs a composition table: a crosstab holds only molecules labelled in both "
                               "layers")
    ct = _read(args.inputs, "crosstab")
    log.info("each bar is a row label of %s: shares of its molecules that are labelled in both layers",
             ", ".join(dict.fromkeys(ct["layer_a"].astype(str))))
    args.no_coverage = True
    df = _lite.load("crosstab", needs=("as_composition",)).as_composition(ct)
    df.attrs["files"] = ct.attrs["files"]
    return df


def _relative_shares(args, df):
    """--relative: (the table with fraction_rel as its fraction, the axis title). The labels left out have no row, and
    coverage becomes the share of all molecules the bar stands for. Without the option (df, None)."""
    if not getattr(args, "relative", False):
        return df, None
    if args.missing:
        raise UserFixableError("--relative cannot be combined with --missing: its bars leave labels out")
    if "fraction_rel" not in df.columns:
        raise UserFixableError("--relative draws the column fraction_rel: make the table with `cartoagent composition` "
                               "--exclude-labels LAYER:K,K or --within LAYER:K,K")
    df = df[df["layer"].isin(_csv(args.layers) or set(df["layer"]))]
    lacking = [lay for lay, g in df.groupby("layer", sort=False) if g["fraction_rel"].isna().all()]
    if lacking:
        raise UserFixableError(f"--relative: the table has no relative share of {', '.join(lacking)}; name the layers "
                               "that have one with --layers")
    keys = [c for c in ("_file", "dataset", "sample", "roi", "layer") if c in df.columns]
    df = df[df["fraction_rel"].notna()].copy()
    df["coverage"] *= df.groupby(keys, dropna=False)["fraction"].transform("sum")
    df["fraction"] = df["fraction_rel"]
    texts = list(dict.fromkeys(df["fraction_rel_of"].astype(str)))
    for text in texts:
        log.info("relative shares: of the %s", text)
    return df, f"% of {texts[0]}" if len(texts) == 1 else "% of the labelled mass that stays"


def run_composition(args):
    _start(args)
    df, relative = _relative_shares(args, _read_composition(args))
    bar_values = _bar_label_values(args, df)      # --bar-labels: from the table as read (before --groups)
    df, grouped = _apply_groups(df, args, "composition")
    if args.top is None:
        args.top = 0 if grouped else 10
    if args.min_fraction is None:
        args.min_fraction = 0.0 if grouped else 0.01
    if args.segment_labels is None:
        args.segment_labels = "name" if grouped else "K"
    df["K"] = df["K"].astype(int)
    df = df[df.K >= 0].copy()
    identity = unit_rois(df, ["roi", "layer", "K"])
    rois = select_rois(df, _csv(args.rois))
    layers = _csv(args.layers) or list(dict.fromkeys(df.layer))
    bad = [x for x in layers if x not in set(df.layer)]
    if bad:
        raise UserFixableError(f"layer(s) {bad} not in the table (have {sorted(set(df.layer))})")
    df = df[df.roi.isin(rois) & df.layer.isin(layers)]
    dup = df.duplicated(["roi", "layer", "K"])
    if dup.any():
        raise UserFixableError(f"{int(dup.sum())} repeated (roi, layer, K) rows: the inputs overlap "
                               "(same ROI and sample twice?)")
    keep = parse_keep(args.keep)
    if grouped:   # all groups with mass, in group order
        df = df[df.groupby(["layer", "K"])["fraction"].transform("max") > 0]
    seg_order = getattr(args, "segment_order", None)
    last = {}
    if seg_order == "share" and grouped and "background" in df.columns:     # background groups ('Other') go last
        bg = df["background"].map(lambda b: bool(b) if isinstance(b, (bool, np.bool_))
                                  else str(b).strip().lower() in G.TRUE)
        last = {lay: set(df.loc[bg & (df.layer == lay), "K"].astype(int)) for lay in layers}
    bars, kept, lumped = composition_bars(df, layers, rois, args.top, args.min_fraction, args.missing, keep,
                                          sort_k=grouped, order=seg_order, last=last)
    for lay, lm in lumped.items():
        if lm:
            log.info("%s: lumped %d label(s) into 'other' (max fraction %.3f): %s", lay, len(lm),
                     max(lm.values()), ",".join(map(str, sorted(lm))))
    pal = Palette(args)
    _warn_grouped_names(pal, grouped)
    tables = {}
    for lay in layers:
        d = df[df.layer == lay]
        tables[lay] = pal.table(lay, kept[lay], names=_kv(dict(zip(d.K, d.name))),
                                hexes=_kv(dict(zip(d.K, d.color))) if d.color.notna().all() else None,
                                relabel=not grouped)
    members = table_members(df) if grouped else {}

    # y positions: groups (ROI or layer) separated by a gap
    order = sorted(range(len(bars)), key=lambda i: (
        (rois.index(bars[i][0]), layers.index(bars[i][1])) if args.group_by == "roi"
        else (layers.index(bars[i][1]), rois.index(bars[i][0]))))
    bars = [bars[i] for i in order]
    gkey = (lambda b: b[0]) if args.group_by == "roi" else (lambda b: b[1])
    tick = (lambda b: b[1]) if args.group_by == "roi" else (lambda b: b[0])
    groups = list(dict.fromkeys(gkey(b) for b in bars))
    multi = len(groups) > 1 and len({tick(b) for b in bars}) > 1
    bar_h, step, ggap = 3.2, 4.4, 4.0 if multi else 0.0
    ys, y, prev = [], 0.0, None
    for b in bars:
        if prev is not None and gkey(b) != prev:
            y += ggap
        ys.append(y)
        y += step
        prev = gkey(b)
    # tick = the within-group key, unless every group has a single bar (then the group key)
    ticks = [gkey(b) if (len(groups) > 1 and not multi) else tick(b) for b in bars]

    plot_w = args.width or 60.0
    plot_h = y - step + bar_h
    top_pad = 8.0 if (args.title or len(groups) == 1 or multi) else 3.0
    fig = P.figure(plot_w + 120, plot_h + top_pad + 9)
    ax = P.add_axes_mm(fig, 26, 8, plot_w, plot_h)
    yscale = 1.0 / step  # data units: one step per bar
    for b, yy in zip(bars, ys):
        roi, lay, cov, segs = b
        left = 0.0
        cmap = P.color_map(tables[lay])
        for k, w in segs:
            c = {"other": P.OTHER_COLOR, "missing": P.MISSING_COLOR}.get(k) if isinstance(k, str) else \
                cmap.get(k, P.colmod.MISSING_HEX)
            ax.barh(yy * yscale, w, left=left, height=bar_h * yscale, color=c, edgecolor="white", lw=0.4)
            if args.segment_labels != "none" and not isinstance(k, str) and w * plot_w >= 3.5:
                if args.segment_labels == "K" and grouped:     # the label numbers the group holds, not its position
                    txt = _group_k_text(args, k, P.name_map(tables[lay]).get(k, str(k)), members.get(lay))
                else:
                    txt = str(k) if args.segment_labels == "K" else P.shorten_genes(
                        P.name_map(tables[lay]).get(k, str(k)), getattr(args, "name_genes", None))
                if (args.segment_labels == "K" and not grouped) or len(txt) * 1.2 < w * plot_w:
                    ax.text(left + w / 2, yy * yscale, txt, ha="center", va="center",
                            fontsize=plt_small(), color=P.text_color(c))
            left += w
        if not args.no_coverage:
            ax.text(1.02, yy * yscale, f"{cov:.0%}", ha="left", va="center", transform=ax.get_yaxis_transform(),
                    fontsize=plt_small(), color=P.MUTED)
    if not args.no_coverage:
        ax.text(1.02, -0.6 * step * yscale, "coverage", ha="left", va="bottom",
                transform=ax.get_yaxis_transform(), fontsize=plt_small(), color=P.MUTED)
    # the columns at the right of the bars, in mm from the bars' left edge: where the key may start
    right_mm = plot_w + (0.02 * plot_w + _width_mm(["coverage"] + [f"{b[2]:.0%}" for b in bars], plt_small())
                         if not args.no_coverage else 0.0)
    shown_values = {}
    if bar_values is not None:
        heading, values = bar_values
        x_mm = right_mm + (2.5 if not args.no_coverage else 0.02 * plot_w)
        for b, yy in zip(bars, ys):
            txt = values.get((b[0], b[1]), "")
            shown_values[f"{b[0]}|{b[1]}"] = txt
            ax.text(x_mm / plot_w, yy * yscale, txt, ha="left", va="center",
                    transform=ax.get_yaxis_transform(), fontsize=plt_small(), color=P.MUTED)
        ax.text(x_mm / plot_w, -0.6 * step * yscale, heading, ha="left", va="bottom",
                transform=ax.get_yaxis_transform(), fontsize=plt_small(), color=P.MUTED)
        right_mm = x_mm + _width_mm([heading] + list(shown_values.values()), plt_small())
    ax.set_yticks([yy * yscale for yy in ys], ticks)
    ax.set_ylim(max(ys) * yscale + 0.5 * bar_h * yscale + 0.02, -0.5 * bar_h * yscale - 0.02)
    ax.set_xlim(0, 1)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0", "25", "50", "75", "100"])
    xlabel = getattr(args, "xlabel", None)
    if xlabel is None:
        xlabel = relative or ("% of molecules" if args.missing else "% of labeled mass")
    if xlabel.strip():
        ax.set_xlabel(xlabel)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    if multi:
        for g in groups:
            first = next(yy for b, yy in zip(bars, ys) if gkey(b) == g)
            ax.text(-0.02, (first - 0.5 * bar_h - 0.6) * yscale, g, transform=ax.get_yaxis_transform(),
                    ha="right", va="bottom", fontweight="bold")
    title = title_of(args, groups[0] if len(groups) == 1 else
                     " / ".join({tick(b) for b in bars}) if not multi else None)
    if title:   # wrapped to the bars' width: a long title would run over the 'coverage' heading at the right
        title = wrap_mm(title, plot_w, P.plt.rcParams["axes.titlesize"], P.plt.rcParams["axes.titleweight"])
        ax.set_title(title, loc="left", pad=6 if multi else 3)
    title_extra = title.count("\n") * _line_mm(P.plt.rcParams["axes.titlesize"]) if title else 0.0

    specs = []
    for lay in layers:
        if not kept[lay] and not lumped[lay]:
            continue
        extra = [(f"other labels ({len(lumped[lay])})", P.OTHER_COLOR)] if lumped[lay] else []
        if args.missing:
            extra.append(("missing", P.MISSING_COLOR))
        if grouped and args.label_mode == "K":       # the label numbers each group holds, not its position
            cmap, nmap = P.color_map(tables[lay]), P.name_map(tables[lay])
            entries = [(_group_k_text(args, k, nmap.get(k, str(k)), members.get(lay)),
                        cmap.get(k, P.colmod.MISSING_HEX)) for k in kept[lay]] + extra
        else:
            entries = _entries(args, tables[lay], kept[lay], members.get(lay)) + extra
        specs.append({"title": lay, "entries": entries})
    titles = getattr(args, "legend_title", None)
    if titles is not None:
        if len(titles) > len(specs):
            raise UserFixableError(f"{len(titles)} --legend-title given for {len(specs)} key(s) (one per layer "
                                   f"shown: {', '.join(s['title'] for s in specs)}): give at most {len(specs)}")
        for s, t in zip(specs, titles):
            s["title"] = t if t.strip() else None
    pos = getattr(args, "legend_pos", None) or "right"
    new_look = args.no_coverage or bar_values is not None
    if pos == "right":
        P.place_legends(fig, specs, 26 + (right_mm + 3.5 if new_look else plot_w + 14),
                        8 + plot_h + (3 if title else 0) + title_extra)
    elif pos == "below" and specs:
        _legends_below(fig, ax, specs, 26 + right_mm)
    prefix = _out_prefix(args, "composition", args.inputs[0])
    params = {"rois": rois, "layers": layers, "top": args.top, "min_fraction": args.min_fraction,
              "keep": keep, "missing": args.missing, "label_mode": args.label_mode, "roi_identity": identity,
              "groups": getattr(args, "groups", None), "grouped": grouped}
    # the looks added later: recorded only when given, so that the Record of a call without them is as before
    for key, val in (("segment_order", seg_order), ("legend_pos", getattr(args, "legend_pos", None)),
                     ("legend_title", titles), ("coverage", False if args.no_coverage else None),
                     ("xlabel", getattr(args, "xlabel", None)), ("bar_labels", getattr(args, "bar_labels", None)),
                     ("relative", relative)):
        if val is not None:
            params[key] = val
    _finish(fig, prefix, args, {"tables": args.inputs}, params,
            {"lumped": {k: v for k, v in lumped.items() if v}, "color_sources": pal.sources})
    extra = {"bar_labels": shown_values} if bar_values is not None else {}
    return _result(args, "composition", rois=rois, layers=layers, roi_identity=identity, grouped=grouped,
                   shown={lay: ks for lay, ks in kept.items()},
                   lumped={lay: sorted(lm) for lay, lm in lumped.items() if lm},
                   coverage={f"{b[0]}|{b[1]}": round(b[2], 4) for b in bars},
                   color_sources=dict(pal.sources), **extra)


def _group_k_text(args, k, name, members):
    """--label-mode K (or --segment-labels K) on a grouped table: the label numbers the group holds ('10, 37'),
    from the table's members column; a background group, or a table without members, shows its name."""
    mem = (members or {}).get(int(k))
    return P.members_text(mem, getattr(args, "max_members", None)) if mem else str(name)


def _width_mm(texts, size):
    """Width in mm of the widest of `texts` at `size` pt."""
    return max((_text_width_pt(str(t), size) for t in texts), default=0.0) * 25.4 / 72


def _legends_below(fig, ax, specs, right_mm, gap=2.0):
    """composition --legend-pos below: the keys under the x-axis title, from the left edge of the row names, each
    in as many columns as fit the width up to `right_mm` (the right end of the bars and their columns)."""
    r = P.renderer(fig)
    s = 25.4 / fig.dpi
    bb = ax.get_tightbbox(r)
    x, y = bb.x0 * s, bb.y0 * s - gap
    width = right_mm - x
    for spec in specs:
        for nc in range(max(1, len(spec["entries"])), 0, -1):
            legs, _, right = P.place_legends(fig, [dict(spec, ncol=nc)], x, y)
            legs[0].remove()
            if right - x <= width:
                break
        spec["ncol"] = nc
    return P.place_legends(fig, specs, x, y, max_width=width)


def _bar_label_values(args, df):
    """--bar-labels COLUMN[:sum]: (heading, {(roi as shown, layer): text}) from the composition table as read,
    or None without the option. COLUMN: the bar's one value; COLUMN:sum: the column added up over its labels."""
    spec = getattr(args, "bar_labels", None)
    if spec is None:
        return None
    col, _, how = str(spec).partition(":")
    col, how = col.strip(), how.strip()
    if how not in ("", "sum"):
        raise UserFixableError(f"--bar-labels {spec}: write COLUMN (the bar's one value) or COLUMN:sum (added up "
                               f"over the bar's labels), e.g. n_molecules:sum")
    usable = [c for c in df.columns if not c.startswith("_")]
    if col not in usable:
        raise UserFixableError(f"--bar-labels: no column '{col}' in the table; its columns are {', '.join(usable)}")
    d = df.copy()
    d["K"] = pd.to_numeric(d["K"], errors="coerce")
    d = d[d["K"] >= 0]
    level = log.level
    log.setLevel(logging.ERROR)        # the ROI labels are logged once, by the figure itself
    try:
        unit_rois(d, ["roi", "layer", "K"])
    finally:
        log.setLevel(level)
    out = {}
    for (roi, lay), g in d.groupby(["roi", "layer"], sort=False):
        vals = g[col]
        if how == "sum":
            num = pd.to_numeric(vals, errors="coerce")
            if num.isna().any():
                raise UserFixableError(f"--bar-labels {col}:sum: the column '{col}' holds values that are not "
                                       f"numbers (ROI {roi}, layer {lay}); give a column of numbers")
            v = float(num.sum())
        else:
            seen = vals.dropna().unique()
            if len(seen) > 1:
                raise UserFixableError(f"--bar-labels {col}: the column has {len(seen)} different values in the bar "
                                       f"of ROI {roi}, layer {lay}; give {col}:sum to add them up, or a column "
                                       f"with one value per ROI and layer")
            v = seen[0] if len(seen) else ""
        out[(roi, lay)] = _value_text(v)
    return col, out


def _value_text(v):
    """A --bar-labels value as printed: whole numbers with thousands separators, other numbers to 3 digits."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not np.isfinite(f):
        return ""
    return f"{int(round(f)):,}" if float(f).is_integer() else f"{f:.3g}"


def plt_small():
    return P.plt.rcParams["xtick.labelsize"]


def _warn_grouped_names(pal, grouped):
    if grouped and pal.name_tables:
        log.warning("--names relabels a layer's own labels; this table is grouped (its labels are groups), so "
                    "--names is not applied")


# ---------------------------------------------------------------- crosstab

def crosstab_select(d, min_share=0.005, top_rows=None, top_cols=None, rows_k=None, cols_k=None):
    """Rows (K_a) and columns (K_b) of one (roi, layer_a, layer_b) block to show. Returns (joint K_a x K_b
    DataFrame, rows Series K -> mass, cols Series, dropped {rows, cols, row_mass_share, col_mass_share}): rows and
    columns with at least `min_share` of the joint mass, heaviest first, capped by top_rows / top_cols; rows_k /
    cols_k (explicit lists, in this order; absent labels skipped) replace that rule on their axis.
    cartoagent-lite's crosstab.select (docs/adr/0022-cartoagent-lite-is-the-base.md)."""
    from cartoagent import lite as _lite
    return _lite.load("crosstab", needs=("select",)).select(d, min_share, top_rows, top_cols, rows_k, cols_k)


def crosstab_matrix(d, value, min_share=0.005, top_rows=None, top_cols=None, min_cell=5.0,
                    rows_k=None, cols_k=None):
    """Pivot one (roi, layer_a, layer_b) block. Returns (values, joint, dropped) with rows K_a and
    columns K_b, after dropping light rows/columns; log2oe cells below min_cell are NaN.
    rows_k / cols_k: explicit label lists (in this order; labels absent from the block are skipped)
    that replace the --min-share/--top selection on that axis. cartoagent-lite's crosstab.matrix."""
    from cartoagent import lite as _lite
    return _lite.load("crosstab", needs=("matrix",)).matrix(d, value, min_share, top_rows, top_cols, min_cell,
                                                            rows_k, cols_k)


def crosstab_drop_messages(d, dropped, rows_k=None, cols_k=None, warn_share=0.05):
    """Log lines [(message, level)] for the rows/columns crosstab_matrix dropped, naming the rule that
    dropped them (an explicit --rows/--cols list, or --min-share/--top). A label left out of an
    explicit list that holds >= warn_share of the joint mass is a warning (e.g. one --cols list
    reused for an ROI with a different composition)."""
    out = []
    total = float(d["joint"].sum()) or 1.0
    for axis, key, explicit, opt in (("rows", "K_a", rows_k, "--rows"), ("columns", "K_b", cols_k, "--cols")):
        ks = dropped["rows" if axis == "rows" else "cols"]
        if not ks:
            continue
        share = dropped["row_mass_share" if axis == "rows" else "col_mass_share"]
        if explicit:
            mass = d.groupby(key)["joint"].sum() / total
            big = [int(k) for k in ks if mass.get(k, 0.0) >= warn_share]
            out.append((f"{len(ks)} {axis} not in {opt} ({100 * share:.1f}% of mass)", 20))
            if big:
                out.append((f"{opt} leaves out {axis} holding >= {100 * warn_share:.0f}% of the mass each: "
                            + ", ".join(f"{k} ({100 * mass[k]:.1f}%)" for k in big), 30))
        else:
            out.append((f"dropped {len(ks)} {axis} ({100 * share:.1f}% of mass) below --min-share/--top", 20))
    return out


def matrix_order(val, joint, how, **kw):
    """(row_index, col_index) orders for a heatmap: plotting.matrix_order on the joint mass of val's labels (kw:
    log2oe, cluster_on, metric, same_order, vlim)."""
    return P.matrix_order(joint.reindex(index=val.index, columns=val.columns).fillna(0.0), how, **kw)


def _matrix_axes(fig_w_extra, n_rows, n_cols, cell, row_labels, col_labels, title=None, side_w=26.0, col_w=None,
                 row_h=None):
    """Figure with heatmap axes, a row strip (left) and a column strip (top), sized in mm.
    Returns fig, ax, row_strip_ax, col_strip_ax, (x_side, y_top) mm of the side area. col_w / row_h: column
    width and row height in mm when they differ from `cell` (labels wrapped onto several lines)."""
    char = 0.5 * P.plt.rcParams["ytick.labelsize"] * 0.3528 * 1.05
    longest = lambda labels: max([len(ln) for s in labels for ln in str(s).split("\n")] + [4])   # noqa: E731
    lab_w = longest(row_labels) * char + 2
    lab_h = longest(col_labels) * char + 2
    strip = 1.6
    mw, mh = n_cols * (col_w or cell), n_rows * (row_h or cell)
    W = lab_w + strip + 0.6 + mw + 4 + side_w + fig_w_extra
    H = 3 + mh + 0.6 + strip + lab_h + (6 if title else 2)
    fig = P.figure(W, max(H, 32))
    x0, y0 = lab_w + strip + 0.6, 3 + max(0, 32 - H)
    ax = P.add_axes_mm(fig, x0, y0, mw, mh)
    rs = P.add_axes_mm(fig, x0 - strip - 0.6, y0, strip, mh)
    cs = P.add_axes_mm(fig, x0, y0 + mh + 0.6, mw, strip)
    return fig, ax, rs, cs, (x0 + mw + 4, y0 + mh + 0.6 + strip)


def _label_axes(ax, rs, cs, row_labels, col_labels, row_hex, col_hex):
    P.color_strip(rs, row_hex, "vertical")
    P.color_strip(cs, col_hex, "horizontal")
    rs.set_yticks(np.arange(len(row_labels)) + 0.5, row_labels)
    rs.tick_params(axis="y", length=0, pad=1.5)
    cs.set_xticks(np.arange(len(col_labels)) + 0.5, col_labels, rotation=90)
    cs.xaxis.tick_top()
    cs.tick_params(axis="x", length=0, pad=1.5)
    for t in cs.get_xticklabels():      # wrapped names: every line starts at the strip
        t.set_multialignment("left")
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)


def _colorbar(fig, im, x, y_top, label, h=16.0):
    cax = P.add_axes_mm(fig, x, y_top - h, 1.8, h)
    cb = fig.colorbar(im, cax=cax)
    cb.outline.set_linewidth(0.4)
    cb.ax.tick_params(width=0.4, length=1.5)
    cax.set_title(label, loc="left", fontsize=plt_small(), fontweight="normal", pad=3)
    return cb


CROSSTAB_CELL_MM = 3.2               # plot crosstab --cell-mm default
PRINT_PAD_MM = 0.02 * 25.4           # the margin a saved figure keeps around its content (as save_figure)
PRINT_BIG_DOT_MM = 5.0               # --print-width-mm, dot style: warn when the largest dot comes out wider
PRINT_MIN_CELL_MM = 0.8              # the narrowest column --print-width-mm may derive


def _print_params(printing, cell):
    """Record params of --print-width-mm: the width and the column width it gave (nothing without it)."""
    return {"print_width_mm": printing, "cell_mm": round(cell, 3)} if printing else {}


def _figure_width_mm(fig):
    """Width in mm of what the figure draws (its tight box), as save_figure would keep it without the margin."""
    from cartoagent import figspec
    figspec.apply(fig)          # a figure spec's rewordings: measured with the texts the figure is saved with
    fig.canvas.draw()
    return fig.get_tightbbox(fig.canvas.get_renderer()).width * 25.4


def fit_print_width(make, width_mm, n_cols, what="", trim=None, dpi=300):
    """(fig, info, cell) for `--print-width-mm`: make(cell) -> (fig, info) draws the figure with columns `cell`
    mm wide; the cell is searched (secant steps, then halving) until the drawn content, with its margin, is
    width_mm wide (within 0.02 mm, never wider). Exit 4 when even PRINT_MIN_CELL_MM columns are too wide.
    trim (--trim, a cartoagent.trim.Trim): the width measured is that of what is drawn, to the pixel at `dpi`,
    and the margin is the trim margin; the columns are widened until the drawing fills the page (trim.fit_width)."""
    import matplotlib.pyplot as plt
    if trim:
        fig, _ = make(PRINT_MIN_CELL_MM)
        w_min, target = T.ink_width_mm(fig, dpi), width_mm - 2 * trim.margin_mm
        plt.close(fig)
        if w_min > target + T.WIDTH_TOLERANCE_MM:
            raise UserFixableError(
                f"--print-width-mm {width_mm:g}{' (' + what + ')' if what else ''}: the names, bars and legends "
                f"alone take {w_min + 2 * trim.margin_mm:.0f} mm with {PRINT_MIN_CELL_MM:g} mm columns; make the "
                "figure wider, show fewer columns (--cols, --top-cols) or use a smaller --font-size")
        (fig, info), c = T.fit_width(make, width_mm, trim, dpi=dpi, gain=max(n_cols, 1),
                                     start=PRINT_MIN_CELL_MM + max(target - w_min, 0.0) / max(n_cols, 1))
        return fig, info, c
    target = width_mm - 2 * PRINT_PAD_MM
    tried = {}

    def width(c):
        fig, info = make(c)
        w = _figure_width_mm(fig)
        tried[c] = w
        plt.close(fig)
        return w
    lo, w_lo = PRINT_MIN_CELL_MM, width(PRINT_MIN_CELL_MM)
    if w_lo > target + 0.02:
        raise UserFixableError(
            f"--print-width-mm {width_mm:g}{' (' + what + ')' if what else ''}: the names, bars and legends alone "
            f"take {w_lo + 2 * PRINT_PAD_MM:.0f} mm with {lo:g} mm columns; make the figure wider, show fewer "
            "columns (--cols, --top-cols) or use a smaller --font-size")
    # the content grows by about n_cols mm per mm of column width: step up until it is too wide
    hi = lo + max(target - w_lo, 0.0) / max(n_cols, 1) + 0.05
    for _ in range(20):
        w_hi = width(hi)
        if w_hi >= target:
            break
        lo, w_lo, hi = hi, w_hi, hi + (target - w_hi) / max(n_cols, 1) + 0.05
    # then secant steps inside [lo, hi], halving when a step lands near an end
    for _ in range(30):
        if w_lo >= target - 0.02:
            break
        c = lo + (target - w_lo) * (hi - lo) / (w_hi - w_lo) if w_hi > w_lo else (lo + hi) / 2
        if not lo + 0.05 * (hi - lo) < c < hi - 0.05 * (hi - lo):
            c = (lo + hi) / 2
        w = width(c)
        if w <= target + 0.02:
            lo, w_lo = c, w
        else:
            hi, w_hi = c, w
        if hi - lo < 1e-4:
            break
    c = max(k for k, v in tried.items() if v <= target + 0.02)   # the widest columns that keep inside the page
    fig, info = make(c)
    return fig, info, c


def _print_saver(args, width_mm):
    """Saver for _finish: the figure's content with a 0.02 in margin, in a box exactly width_mm wide (the
    content starts at the left margin; what fit_print_width leaves over is white at the right)."""
    from matplotlib.transforms import Bbox
    from cartoagent import figures as F

    def save(fig, prefix):
        fig.canvas.draw()
        tb = fig.get_tightbbox(fig.canvas.get_renderer())
        pad = PRINT_PAD_MM / 25.4
        over = tb.width * 25.4 + 2 * PRINT_PAD_MM - width_mm
        if over > 0.05 and not T.active():      # --trim measures what is drawn itself (trim.box)
            log.warning("the figure is %.1f mm wider than --print-width-mm %g and is cut at the right", over,
                        width_mm)
        box = Bbox([[tb.x0 - pad, tb.y0 - pad], [tb.x0 - pad + width_mm / 25.4, tb.y1 + pad]])
        return F.save_exact(fig, prefix, dpi=args.dpi, formats=("pdf", "png"), bbox_inches=box)
    return save


def k_list(spec, option):
    """--rows / --cols of a plot: a comma list of label numbers (K), or '@FILE[:COLUMN_OR_KEY]' to read them
    from a file. Returns ([K] in order, duplicates dropped; {file, key, option} for the Record or None).

    The file forms (tab-separated; blank lines and lines starting with # are skipped):
    - a list, one K per line (a first line that is not a number is a header);
    - a table with a header: the K of the column named COLUMN, one per row (a cell may hold a comma list);
      without COLUMN, its `K` column;
    - a table of named lists, 'NAME<TAB>K,K,K' per line: the list on the line whose first cell is KEY.
    A missing file, column or key, or a value that is not a whole number, is an error (exit 4) that says so."""
    if spec is None or not str(spec).strip():
        return [], None
    spec = str(spec).strip()
    if not spec.startswith("@"):
        return _k_values(_csv(spec), f"{option} '{spec}'"), None
    path, key = spec[1:], None
    if not Path(path).is_file() and ":" in path:
        path, key = path.rsplit(":", 1)
        key = key.strip() or None
    if not Path(path).is_file():
        raise UserFixableError(f"{option} {spec}: no such file: {path}")
    lines = [ln.rstrip("\r\n").split("\t") for ln in Path(path).read_text(encoding="utf-8-sig").splitlines()]
    lines = [[c.strip() for c in ln] for ln in lines if ln and "".join(ln).strip() and not ln[0].startswith("#")]
    if not lines:
        raise UserFixableError(f"{option} {spec}: {path} is empty")
    # the first line is a header unless it already holds data: a K list, or a name followed by K lists
    first = lines[0]
    head = first if not all(_is_k_list(c) for c in (first if len(first) == 1 else first[1:])) else []
    if key is None:
        if all(len(ln) == 1 for ln in lines):            # a list, one K per line, maybe under a header
            cells, where = [ln[0] for ln in lines[1 if head else 0:]], path
        elif "K" in head:
            i = head.index("K")
            cells, where = _k_column(lines, i, path, spec, option), f"{path}, column K"
        else:
            name = head[0] if head else first[0]
            raise UserFixableError(f"{option} {spec}: {path} has several columns and none is named K: name one "
                                   f"or the list to read, as {option} @{path}:{name}")
    elif key in head:                                     # a column of the table
        i = head.index(key)
        cells, where = _k_column(lines, i, path, spec, option), f"{path}, column {key}"
    else:                                                 # a named list: 'NAME<TAB>K,K,K'
        body = lines[1 if head else 0:]
        hits = [ln for ln in body if ln[0] == key]
        if not hits:
            keys = list(dict.fromkeys(ln[0] for ln in body if len(ln) > 1))
            found = ([f"columns: {', '.join(head)}"] if head else []) + \
                ([f"lists: {', '.join(keys[:12])}" + (" ..." if len(keys) > 12 else "")] if keys else [])
            raise UserFixableError(f"{option} {spec}: {path} has no column and no list named '{key}'"
                                   + (f" ({'; '.join(found)})" if found else ""))
        if len(hits) > 1:
            raise UserFixableError(f"{option} {spec}: {path} has {len(hits)} lines named '{key}'; keep one")
        if len(hits[0]) < 2 or not hits[0][1]:
            raise UserFixableError(f"{option} {spec}: the line '{key}' of {path} holds no list after its name")
        cells, where = [hits[0][1]], f"{path}, list {key}"
    ks = _k_values([t for c in cells for t in _csv(c)], f"{option} {spec} ({where})")
    if not ks:
        raise UserFixableError(f"{option} {spec}: no label numbers in {where}")
    return ks, {"file": path, "key": key, "option": option}


def _k_column(lines, i, path, spec, option):
    """The cells of column i of a table with a header. A column whose rows each hold a comma list is a table of
    several named lists (one per line): reading them all as one list is refused, the message names the lists."""
    cells = [ln[i] for ln in lines[1:] if len(ln) > i]
    if i and sum("," in c for c in cells) > 1:
        names = [ln[0] for ln in lines[1:]]
        raise UserFixableError(f"{option} {spec}: {path} holds several lists ({', '.join(names[:12])}"
                               f"{' ...' if len(names) > 12 else ''}): name one, as {option} "
                               f"@{path}:{names[0]}")
    return cells


def _is_k(tok):
    try:
        v = float(tok)
    except ValueError:
        return False
    return bool(np.isfinite(v)) and v == int(v)


def _is_k_list(cell):
    """True for a cell that holds label numbers only ('3', '3,7, 12'); False for a name or an empty cell."""
    toks = _csv(cell)
    return bool(toks) and all(_is_k(t) for t in toks)


def _k_values(tokens, where):
    """Whole numbers from text tokens, in order, duplicates dropped; a token that is not one is an error."""
    out = []
    for t in tokens:
        if not _is_k(t):
            raise UserFixableError(f"{where}: '{t}' is not a label number (K)")
        k = int(float(t))
        if k not in out:
            out.append(k)
    return out


def run_crosstab(args):
    _start(args)
    printing = getattr(args, "print_width_mm", None)
    if printing is not None:
        if printing <= 0:
            raise UserFixableError("--print-width-mm must be above 0")
        if args.cell_mm is not None:
            raise UserFixableError("--cell-mm and --print-width-mm both set the width of a column: give one of them. "
                                   "With --print-width-mm the column width follows from the page width (--row-mm "
                                   "still sets the row height of the dot style)")
    elif args.cell_mm is None:
        args.cell_mm = CROSSTAB_CELL_MM
    rows_k, rows_src = k_list(args.rows, "--rows")
    cols_k, cols_src = k_list(args.cols, "--cols")
    rows_k, cols_k = rows_k or None, cols_k or None
    args._list_inputs = {k: v for k, v in (("rows_file", rows_src), ("cols_file", cols_src)) if v}
    if str(args.row_share or "").startswith("composition:"):
        args._list_inputs["row_share_file"] = {"file": args.row_share.split(":", 1)[1], "option": "--row-share"}
    if args.same_order and args.order == "diagonal":
        log.info("--same-order: --order diagonal gives the clustered order to rows and columns alike")
    if (args.cluster_on != "share" or args.cluster_metric != "euclidean") and (
            args.order in ("mass", "K") or (args.order is None and args.style == "dot")):
        log.warning("--cluster-on / --cluster-metric are used by --order cluster or diagonal only; not with the "
                    "order %s", args.order or "of the dot style (rows by mass, columns by partner)")
    df = _read(args.inputs, "crosstab")
    df, grouped = _apply_groups(df, args, "crosstab")
    explicit_order = args.order
    if args.order is None:
        args.order = "K" if grouped else "diagonal"
    for c in ("K_a", "K_b"):
        df[c] = df[c].astype(int)
    df = df[(df.K_a >= 0) & (df.K_b >= 0)].copy()
    unit_rois(df, ["roi", "layer_a", "K_a", "layer_b", "K_b"])
    if args.roi:
        df = df[df.roi.isin(select_rois(df, [args.roi]))]
    if args.layer_a:
        df = df[df.layer_a == args.layer_a]
    if args.layer_b:
        df = df[df.layer_b == args.layer_b]
    if df.empty:
        raise UserFixableError("no crosstab rows match --roi/--layer-a/--layer-b")
    combos = list(dict.fromkeys(zip(df.roi, df.layer_a, df.layer_b)))
    args._pair_titles = pair_titles(args, df)
    base = _out_prefix(args, "crosstab", args.inputs[0])
    pal, outputs, blocks = Palette(args), [], []
    _warn_grouped_names(pal, grouped)
    hexes = crosstab_hexes(df)
    mem_a = table_members(df, "layer_a", "K_a", "members_a", "background_a") if grouped else {}
    mem_b = table_members(df, "layer_b", "K_b", "members_b", "background_b") if grouped else {}
    if args.style == "dot":
        if explicit_order is None and not grouped:   # grouped tables keep the group order (K)
            args.order = None
        if args.size_s0 != 1.0 and args.size_scale != "log1p":
            log.warning("--size-s0 sets the bend of --size-scale log1p; not used with --size-scale %s", args.size_scale)
        LC.position(args)        # checked (and its warning given) once, before any figure is drawn
        for roi, la, lb in combos:
            d = df[(df.roi == roi) & (df.layer_a == la) & (df.layer_b == lb)]
            blk = _crosstab_dot_block(d, roi, la, lb, args, pal, hexes, mem_a, mem_b, rows_k, cols_k, grouped,
                                      base if len(combos) == 1 else f"{base}.{_safe(roi)}.{_safe(la)}-x-{_safe(lb)}")
            if blk is not None:
                blocks.append(blk)
        if not blocks:
            raise UserFixableError("nothing left to plot in any crosstab block (lower --min-share or check "
                                   "--rows/--cols)")
        return _result(args, "crosstab", style="dot", value=args.color, size=args.size, order=args.order or "partner",
                       grouped=grouped, blocks=blocks, color_sources=dict(pal.sources))
    dot_only = [opt for opt, v in (("--bar-labels", args.bar_labels), ("--composition", args.composition),
                                   ("--col-rotation", args.col_rotation != 90.0), ("--row-mm", args.row_mm),
                                   ("--dot-max-mm", args.dot_max_mm), ("--bar-titles", args.bar_titles),
                                   ("--size-title", args.size_title), ("--color-title", args.color_title),
                                   ("--legend-below", args.legend_below), ("--legend-pos", args.legend_pos),
                                   ("--legend-rotate", args.legend_rotate is not None), ("--grid", args.grid != "both"),
                                   ("--right-bar-mm", args.right_bar_mm != 18.0),
                                   ("--size-scale", args.size_scale != "sqrt"), ("--size-s0", args.size_s0 != 1.0),
                                   ("--size-ref", args.size_ref is not None)) if v]
    if dot_only:
        log.warning("%s: options of the dot style, not used by the heatmap (add --style dot)", ", ".join(dot_only))
    for roi, la, lb in combos:
        d = df[(df.roi == roi) & (df.layer_a == la) & (df.layer_b == lb)]
        val, joint, dropped = crosstab_matrix(d, args.value, args.min_share, args.top_rows, args.top_cols,
                                              args.min_cell, rows_k, cols_k)
        for msg, level in crosstab_drop_messages(d, dropped, rows_k, cols_k):
            log.log(level, "%s %s x %s: %s", roi, la, lb, msg)
        if val.empty:
            log.warning("%s %s x %s: nothing left to plot", roi, la, lb)
            continue
        where = f"{roi} {la} x {lb}"
        if args.same_order:
            check_same_labels(list(val.index), list(val.columns), where)
        l2, clip = None, DOT_VLIM
        if args.cluster_on == "log2oe":   # the log2oe rows as drawn (cells under --min-cell masked), clipped
            l2 = val if args.value == "log2oe" else crosstab_matrix(d, "log2oe", args.min_share, args.top_rows,
                                                                    args.top_cols, args.min_cell, rows_k, cols_k)[0]
            if args.value == "log2oe":    # the heatmap's colour limit
                lm = val.to_numpy(dtype=float)
                clip = args.vmax or max(1.0, float(np.nanpercentile(np.abs(lm), 98)) if np.isfinite(lm).any() else 1.0)
        ro, co = crosstab_order(args, joint, args.order, l2, clip)
        if rows_k:
            ro = list(val.index)
        if cols_k:
            co = list(val.columns)
        if args.same_order:
            ro, co = same_order_lists(ro, co, rows_k, cols_k, where)
        val = val.loc[ro, co]
        ta = pal.table(la, ro, names=_kv(dict(zip(d.K_a, d.name_a))), hexes=hexes.get(la), relabel=not grouped)
        tb = pal.table(lb, co, names=_kv(dict(zip(d.K_b, d.name_b))), hexes=hexes.get(lb), relabel=not grouped)
        na, nb = P.name_map(ta), P.name_map(tb)
        rl = [_lab(args, k, na.get(k), mem_a.get(la, {}).get(k)) for k in ro]
        cl = [_lab(args, k, nb.get(k), mem_b.get(lb, {}).get(k)) for k in co]
        rsh, rsh_source = row_label_shares(args, d, ro, roi, la, default="none")
        if rsh is not None:
            rl = [t if rsh.get(k) is None else f"{t} ({rsh[k]:.0f}%)" for t, k in zip(rl, ro)]
        ta_name, tb_name = args._pair_titles or (la, lb)
        title = title_of(args, _pair_title(args, roi, ta_name or la, tb_name or lb) if args._pair_titles else roi)
        fs = plt_small()
        rl = [wrap_mm(t, ROW_WRAP_MM, fs) for t in rl]
        cl = [wrap_mm(t, COL_WRAP_MM, fs) for t in cl]

        def draw(cell, ro=ro, co=co, rl=rl, cl=cl, val=val, ta=ta, tb=tb, title=title, ta_name=ta_name,
                 tb_name=tb_name, fs=fs):
            fig, ax, rs, cs, (xs, yt) = _matrix_axes(0, len(ro), len(co), cell, rl, cl, title,
                                                     col_w=_pitch(cl, cell, fs),
                                                     row_h=_pitch(rl, cell, fs))
            m = val.to_numpy(dtype=float)
            if args.value == "log2oe":
                vmax = args.vmax or max(1.0, float(np.nanpercentile(np.abs(m), 98)) if np.isfinite(m).any() else 1.0)
                cmap, vmin, label = P.cmap(P.DIV_CMAP), -vmax, "log2(obs/exp)"
            else:
                m = 100 * m
                vmax = 100 * args.vmax if args.vmax else 100.0
                cmap, vmin = P.cmap(P.SEQ_CMAP), 0.0
                label = "% of row\nlabel mass" if args.value == "frac_of_a" else "% of column\nlabel mass"
            im = ax.imshow(np.ma.masked_invalid(m), cmap=cmap, vmin=vmin, vmax=vmax, aspect="auto",
                           extent=(0, len(co), len(ro), 0), interpolation="none")
            for i in range(len(ro) + 1):
                ax.axhline(i, color="white", lw=0.3)
            for j in range(len(co) + 1):
                ax.axvline(j, color="white", lw=0.3)
            annot = args.annot == "yes" or (args.annot == "auto" and m.size <= 200 and
                                             (args.value != "log2oe" or cell >= 5))
            if annot:
                norm = im.norm
                for i in range(len(ro)):
                    for j in range(len(co)):
                        v = m[i, j]
                        if not np.isfinite(v):
                            continue
                        if args.value == "log2oe":
                            if abs(v) < 0.5:
                                continue
                            txt = f"{v:.1f}"
                        else:
                            if v < 1:
                                continue
                            txt = f"{v:.0f}"
                        rgba = cmap(norm(v))
                        dark = 0.2126 * rgba[0] + 0.7152 * rgba[1] + 0.0722 * rgba[2] < 0.5
                        ax.text(j + 0.5, i + 0.5, txt, ha="center", va="center", fontsize=plt_small() - 1,
                                color="white" if dark else P.INK)
            _label_axes(ax, rs, cs, rl, cl, P.colors_for(ta, ro), P.colors_for(tb, co))
            rs.set_ylabel(ta_name, labelpad=2)
            ax.set_xlabel(tb_name, labelpad=3)
            cb = _colorbar(fig, im, xs, yt - 2, label, h=min(16.0, max(8.0, len(ro) * cell * 0.6)))
            if args.value != "log2oe":
                cb.set_ticks([0, 50, 100] if vmax == 100 else cb.get_ticks())
            if title:
                P.fig_title(fig, title, [ax, rs, cs])
            return fig, (m, vmax)
        cell = args.cell_mm
        if printing:             # the column width at which the saved figure is --print-width-mm wide
            fig, (m, vmax), cell = fit_print_width(draw, printing, len(co), f"{roi} {la} x {lb}",
                                                   trim=T.from_args(args), dpi=args.dpi)
        else:
            fig, (m, vmax) = draw(cell)
        prefix = base if len(combos) == 1 else f"{base}.{_safe(roi)}.{_safe(la)}-x-{_safe(lb)}"
        notes = {"dropped": dropped, "color_sources": dict(pal.sources),
                 "masked_cells": int((~np.isfinite(m)).sum()) if args.value == "log2oe" else 0}
        outputs += _finish(fig, prefix, args, {"tables": args.inputs, **args._list_inputs},
                           {"roi": roi, "layer_a": la, "layer_b": lb, "titles": args._pair_titles,
                            "value": args.value, "order": args.order,
                            "min_share": args.min_share, "min_cell": args.min_cell, "vmax": vmax,
                            "rows": [int(k) for k in ro], "cols": [int(k) for k in co],
                            "groups": getattr(args, "groups", None), "grouped": grouped,
                            **_print_params(printing, cell), **order_options(args),
                            **({"row_share": args.row_share} if rsh_source != "none" else {})}, notes,
                           saver=_print_saver(args, printing) if printing else None)
        blocks.append({"roi": roi, "layer_a": la, "layer_b": lb, "prefix": prefix,
                       "rows": [int(k) for k in ro], "cols": [int(k) for k in co],
                       "dropped_row_mass_share": round(dropped["row_mass_share"], 4),
                       "dropped_col_mass_share": round(dropped["col_mass_share"], 4),
                       **({"cell_mm": round(cell, 3)} if printing else {})})
    if not blocks:
        raise UserFixableError("nothing left to plot in any crosstab block (lower --min-share or check "
                               "--rows/--cols)")
    return _result(args, "crosstab", value=args.value, order=args.order, grouped=grouped, blocks=blocks,
                   color_sources=dict(pal.sources))


def _crosstab_dot_block(d, roi, la, lb, args, pal, hexes, mem_a, mem_b, rows_k, cols_k, grouped, prefix):
    """One dot-style crosstab figure (crosstab --style dot). Returns the block's result dict, or None when
    nothing is left to plot."""
    if args.size not in d.columns or args.color not in d.columns:
        raise UserFixableError(f"the crosstab table has no {args.size} / {args.color} column")
    joint, rows, cols, dropped = crosstab_select(d, args.min_share, args.top_rows, args.top_cols, rows_k, cols_k)
    for msg, level in crosstab_drop_messages(d, dropped, rows_k, cols_k):
        log.log(level, "%s %s x %s: %s", roi, la, lb, msg)
    if rows.empty or cols.empty:
        log.warning("%s %s x %s: nothing left to plot", roi, la, lb)
        return None
    total = float(d["joint"].sum()) or 1.0
    ro, co = [int(k) for k in rows.index], [int(k) for k in cols.index]
    lumped = None
    blk = d.copy()
    if args.others and (dropped["rows"] or dropped["cols"]):
        blk, lumped = crosstab_lump_others(d, ro, co)
        if lumped["rows"]:
            ro.append(OTHER_K)
        if lumped["cols"]:
            co.append(OTHER_K)
        log.info("%s %s x %s: %d row(s) (%.1f%% of mass) and %d column(s) (%.1f%%) lumped into 'All other'",
                 roi, la, lb, len(lumped["rows"]), 100 * lumped["row_mass"] / total, len(lumped["cols"]),
                 100 * lumped["col_mass"] / total)
    else:
        blk = blk[blk.K_a.isin(ro) & blk.K_b.isin(co)]
    where = f"{roi} {la} x {lb}"
    same = bool(getattr(args, "same_order", False))
    if same:
        check_same_labels(ro, co, where)
    if args.order:       # an explicit --order (or the group order of grouped tables) on the shown labels
        body_r, body_c = [k for k in ro if k != OTHER_K], [k for k in co if k != OTHER_K]
        val = blk[blk.K_a.isin(body_r) & blk.K_b.isin(body_c)].pivot_table(
            index="K_a", columns="K_b", values="frac_of_a", aggfunc="sum").reindex(index=body_r, columns=body_c)
        l2 = (blk.pivot_table(index="K_a", columns="K_b", values="log2oe", aggfunc="sum")
              if getattr(args, "cluster_on", None) == "log2oe" else None)
        r2, c2 = crosstab_order(args, joint.reindex(index=body_r, columns=body_c).fillna(0.0), args.order, l2,
                                float(args.vlim))
        ro = (body_r if rows_k else [int(k) for k in r2]) + [k for k in ro if k == OTHER_K]
        co = (body_c if cols_k else [int(k) for k in c2]) + [k for k in co if k == OTHER_K]
    else:
        ro, co = dot_order(d, ro, co, rows_given=bool(rows_k), cols_given=bool(cols_k))
    if same:
        ro, co = same_order_lists(ro, co, rows_k, cols_k, where)
    body_r, body_c = [k for k in ro if k != OTHER_K], [k for k in co if k != OTHER_K]
    ta = pal.table(la, body_r, names=_kv(dict(zip(d.K_a, d.name_a))), hexes=hexes.get(la), relabel=not grouped)
    tb = pal.table(lb, body_c, names=_kv(dict(zip(d.K_b, d.name_b))), hexes=hexes.get(lb), relabel=not grouped)
    na, nb = P.name_map(ta), P.name_map(tb)
    ca, cb = P.color_map(ta), P.color_map(tb)
    rmass = d.groupby("K_a")["joint"].sum()           # a row label's whole mass (all columns), not just the shown
    if lumped:
        rmass.loc[OTHER_K] = lumped["row_mass"]
    ta_name, tb_name = getattr(args, "_pair_titles", None) or (la, lb)   # axis names; a --titles name may be blank
    rsh, rsh_source = row_label_shares(args, d, ro, roi, la, lumped, default="joint")
    rl = [(other_name(ta_name or la) if k == OTHER_K else _lab(args, k, na.get(k), mem_a.get(la, {}).get(k)))
          + ("" if rsh is None or rsh.get(k) is None else f" ({rsh[k]:.1f}%)") for k in ro]
    cl = [other_name(tb_name or lb) if k == OTHER_K else _lab(args, k, nb.get(k), mem_b.get(lb, {}).get(k))
          for k in co]
    rh = [P.OTHER_COLOR if k == OTHER_K else ca.get(k, P.colmod.MISSING_HEX) for k in ro]
    ch = [P.OTHER_COLOR if k == OTHER_K else cb.get(k, P.colmod.MISSING_HEX) for k in co]
    coverage = None
    if args.coverage:
        cov = d["both_coverage"].dropna() if "both_coverage" in d.columns else pd.Series(dtype=float)
        if len(cov):
            coverage = float(cov.iloc[0])
        else:
            log.warning("%s %s x %s: --coverage needs the table's both_coverage column (`cartoagent crosstab` "
                        "writes it); not printed", roi, la, lb)
    title = title_of(args, _pair_title(args, roi, ta_name or la, tb_name or lb)
                     if getattr(args, "_pair_titles", None) else roi)
    col_share = None
    if getattr(args, "bar_labels", None):
        col_share, share_source = column_shares(d, co, lumped, roi, lb, getattr(args, "composition", None))
        log.info("%s %s x %s: top bar labels = each column label's share of the region, from %s", roi, la, lb,
                 share_source)
    elif getattr(args, "composition", None):
        log.warning("--composition gives the shares printed by --bar-labels top:share; without that option it "
                    "is not used")
    printing = getattr(args, "print_width_mm", None)

    def draw(cell, pos=None, fallback=True):
        return crosstab_dot_figure(blk, ro, co, rl, cl, rh, ch, ta_name, tb_name, args, title=title,
                                   coverage=coverage, col_share=col_share, cell_mm=cell, legend_pos=pos,
                                   fallback=fallback)
    if printing:                 # the column width at which the saved figure is --print-width-mm wide
        fit = lambda make: fit_print_width(make, printing, len(co), f"{roi} {la} x {lb}",   # noqa: E731
                                           trim=T.from_args(args), dpi=args.dpi)
        if LC.position(args, warn=False) != "lower-left":
            fig, info, cell = fit(draw)
        else:
            # keys in the corner: the width is searched without a key column at every width tried (a fall-back
            # inside the search would switch layouts between two tries, and the width found would be wrong);
            # when the keys do not fit the figure of that width, the search is run again with the keys at the right
            rc_entry = P.plt.rcParams.copy()
            fig, info, cell = fit(lambda c: draw(c, fallback=False))
            if info.get("legend_unplaced"):
                P.plt.close(fig)
                P.plt.rcParams.update(rc_entry)
                why = info["legend_unplaced"]
                try:
                    fig, info, cell = fit(lambda c: draw(c, pos="right"))
                except UserFixableError as e:    # neither place for the keys gives a figure of this width
                    raise UserFixableError(f"{why}. With the keys at the right the figure is too wide: {e}") from e
                info["legend_fallback"] = why
        dot = 0.95 * min(cell, float(args.row_mm or cell))
        if not getattr(args, "dot_max_mm", None) and dot > PRINT_BIG_DOT_MM:
            log.warning("%s %s x %s: at --print-width-mm %g the columns are %.1f mm wide and the largest dot %.1f mm "
                        "across, so the dots of the size legend may overlap: give --dot-max-mm (e.g. 3), or show "
                        "more columns", roi, la, lb, printing, cell, dot)
    else:
        cell = args.cell_mm
        fig, info = draw(cell)
    if info.get("legend_fallback"):          # said once, for the figure kept (not for each width tried)
        log.warning("%s %s x %s: %s", roi, la, lb, info["legend_fallback"])
    params = {"roi": roi, "layer_a": la, "layer_b": lb, "titles": getattr(args, "_pair_titles", None),
              "style": "dot", "size": args.size, "color": args.color,
              "vlim": info["vlim"], "size_ref": info["size_ref"], "bars": info["bars"], "others": args.others,
              "order": args.order or "partner", "min_share": args.min_share,
              "rows": [int(k) for k in ro], "cols": [int(k) for k in co], "groups": getattr(args, "groups", None),
              "grouped": grouped, "label_mode": args.label_mode, "name_genes": getattr(args, "name_genes", None),
              "max_members": getattr(args, "max_members", None)}
    params.update(info["layout"])          # the print options given (none: the provenance is as before)
    params.update(_print_params(printing, cell))
    params.update(order_options(args))     # --cluster-on, --cluster-metric, --same-order when given
    if info["size_scale"] != "sqrt":
        params["size_scale"] = info["size_scale"]
    if info["size_s0"] is not None:
        params["size_s0"] = info["size_s0"]
    if rsh_source != "joint":
        params["row_share"] = getattr(args, "row_share", None)
    area = {"sqrt": f"proportional to the square root of {args.size}", "linear": f"proportional to {args.size}",
            "log1p": f"proportional to log(1 + {args.size} / {info['size_s0']}%), scaled so that 100% is the "
                     "largest dot"}[info["size_scale"]]
    notes = {"dropped": dropped, "color_sources": dict(pal.sources), "lumped": lumped, "coverage": coverage,
             "dot_area": f"{area} (a dot of 1 fills a {round(cell, 3):g} mm cell)",
             "lumped_cells": "joint summed; expected, log2oe (pseudocount 0.5) and shares re-derived; log10p NA"
             if lumped else None}
    if info["dot_max_mm"] is not None:
        notes["dot_area"] = f"{area} (a dot of 1 is {info['dot_max_mm']:g} mm across)"
    if info.get("legend_corner"):
        notes["legend_corner"] = info["legend_corner"]
    if info.get("legend_fallback"):
        notes["legend_fallback"] = info["legend_fallback"]
    if info["size_scale"] == "log1p":
        notes["size_scale"] = ("log scale (--size-scale log1p): a large share is drawn much less than proportionally "
                               "larger than a small one; the caption must say that dot area is on a log scale")
    if rsh_source not in ("joint", "none"):
        notes["row_share"] = {"source": rsh_source,
                              "pct": {int(k): (None if v is None else round(v, 4)) for k, v in rsh.items()}}
    if col_share is not None:
        notes["top_bar_labels"] = {"source": share_source, "share": {int(k): (None if v is None else round(v, 6))
                                                                     for k, v in col_share.items()}}
    _finish(fig, prefix, args, {"tables": args.inputs, **getattr(args, "_list_inputs", {})}, params, notes,
            saver=_print_saver(args, printing) if printing else None)
    out = {"roi": roi, "layer_a": la, "layer_b": lb, "prefix": prefix, "rows": [int(k) for k in ro],
           "cols": [int(k) for k in co], "dropped_row_mass_share": round(dropped["row_mass_share"], 4),
           "dropped_col_mass_share": round(dropped["col_mass_share"], 4), "coverage": coverage,
           "row_share": {int(k): round(float(rmass.get(k, 0.0) / total), 6) for k in ro}}
    if rsh_source != "joint":                 # what the row names show instead of the joint share
        out["row_share_shown"] = (None if rsh is None else
                                  {int(k): (None if v is None else round(v / 100, 6)) for k, v in rsh.items()})
        out["row_share_source"] = rsh_source
    if printing:
        out["cell_mm"] = round(cell, 3)
    if info.get("legend_corner") or info.get("legend_fallback"):
        out["legend_pos"] = "lower-left" if info.get("legend_corner") else "right"
        if info.get("legend_corner"):
            out["legend_rotate"] = info["legend_corner"]["rotate"]
    if lumped:
        out["others"] = {"rows": [int(k) for k in lumped["rows"]], "cols": [int(k) for k in lumped["cols"]],
                         "row_mass": round(lumped["row_mass"], 6), "col_mass": round(lumped["col_mass"], 6)}
    if col_share is not None:
        out["col_share"] = {int(k): (None if v is None else round(v, 6)) for k, v in col_share.items()}
        out["col_share_source"] = share_source
        out["top_bar_labels"] = info["top_bar_labels"]
    return out


def column_shares(d, cols, lumped, roi, layer_b, composition=None):
    """({K_b: share of the region, or None}, source) for `plot crosstab --bar-labels top:share`: each shown column
    label's share of the block's joint mass (the crosstab's column mass), or, with `composition`, its `fraction` in
    that composition table (rows of the same ROI, full `sample/roi` label or bare name, and layer). The 'All other'
    column (OTHER_K) gets the summed share of the labels it holds."""
    if not composition:
        total = float(d["joint"].sum()) or 1.0
        cm = d.groupby("K_b")["joint"].sum() / total
        out = {k: float(cm.get(k, 0.0)) for k in cols if k != OTHER_K}
        if OTHER_K in cols:
            out[OTHER_K] = float(lumped["col_mass"]) / total if lumped else 0.0
        return out, "the crosstab's column mass (share of the molecules labelled in both layers)"
    fr, source = composition_fractions(composition, d, roi, layer_b)
    out = {k: (float(fr[k]) if k in fr.index else None) for k in cols if k != OTHER_K}
    missing = [k for k, v in out.items() if v is None]
    if missing:
        log.warning("--composition %s: column label(s) %s not in ROI %s; no share printed above them", composition,
                    missing, roi)
    if OTHER_K in cols:
        held = set(int(k) for k in (lumped or {}).get("cols", []))
        out[OTHER_K] = float(fr[fr.index.isin(held)].sum())
    return out, source


def composition_fractions(composition, d, roi, layer, option="--composition"):
    """(Series K -> fraction, source text) of one layer in one ROI of a `cartoagent composition` table, for the
    crosstab block `d` of ROI `roi` (full `sample/roi` label, or the bare ROI name). `option` names the option in
    the messages (exit 4 when the table has no rows of that layer or ROI, or the ROI is in several Samples)."""
    c = _read([composition], "composition")
    c["K"] = c["K"].astype(int)
    unit_rois(c, ["roi", "layer", "K"])
    c = c[c["layer"].astype(str) == str(layer)]
    if c.empty:
        raise UserFixableError(f"{option} {composition}: no rows of layer {layer}")
    bare = str(d["roi_name"].iloc[0]) if "roi_name" in d.columns else str(roi)
    hit = c[c["roi"] == str(roi)]
    if hit.empty:
        hit = c[c["roi_name"] == bare]
    if hit.empty:
        raise UserFixableError(f"{option} {composition}: no rows of ROI {roi} for layer {layer} (it has "
                               + ", ".join(dict.fromkeys(c["roi"])) + ")")
    if hit["roi"].nunique() > 1:
        raise UserFixableError(f"{option} {composition}: ROI {bare} appears in several Samples ("
                               + ", ".join(dict.fromkeys(hit["roi"])) + "); give a composition table of the "
                               "crosstab's own Sample")
    return (hit.groupby("K")["fraction"].sum(),
            f"the fraction column of {composition} (ROI {hit['roi'].iloc[0]}, layer {layer})")


ROW_SHARE_HELP = ("none, joint or composition:FILE (a `cartoagent composition` table), e.g. --row-share "
                  "composition:OUT.composition.tsv; --row-share alone means joint")


def row_share_spec(text):
    """argparse type of `plot crosstab --row-share`: none | joint | composition:FILE."""
    import argparse
    s = str(text).strip()
    if s in ("none", "joint") or (s.startswith("composition:") and len(s) > len("composition:")):
        return s
    raise argparse.ArgumentTypeError(f"takes {ROW_SHARE_HELP}; got {text!r}")


def row_label_shares(args, d, rows, roi, layer_a, lumped=None, default="none"):
    """({K_a: percent or None}, source) appended to the row names of a crosstab, '(33%)' (`--row-share`, default
    `default`: none for the heatmap, joint for the dot style), or (None, 'none'). joint: the row label's share of
    the block's joint mass (the 'All other' row: the lumped rows' mass); composition:FILE: the row layer's
    `fraction` in that `cartoagent composition` table, same ROI (the 'All other' row: the lumped labels' sum; a
    label absent there gets no share, logged)."""
    spec = getattr(args, "row_share", None) or default
    if spec is True:                      # a bare namespace of the earlier flag
        spec = "joint"
    if spec == "none":
        return None, "none"
    if spec == "joint":
        total = float(d["joint"].sum()) or 1.0
        rmass = d.groupby("K_a")["joint"].sum()
        if lumped:
            rmass.loc[OTHER_K] = lumped["row_mass"]
        return {k: 100 * rmass.get(k, 0.0) / total for k in rows}, "joint"
    path = spec.split(":", 1)[1]
    fr, source = composition_fractions(path, d, roi, layer_a, "--row-share composition:")
    out = {k: (100 * float(fr[k]) if k in fr.index else None) for k in rows if k != OTHER_K}
    missing = [k for k, v in out.items() if v is None]
    if missing:
        log.warning("--row-share %s: row label(s) %s not in ROI %s; no share printed after them", spec, missing, roi)
    if OTHER_K in rows:
        held = set(int(k) for k in (lumped or {}).get("rows", []))
        out[OTHER_K] = 100 * float(fr[fr.index.isin(held)].sum())
    return out, source


def order_options(args):
    """The ordering options of `plot crosstab` given apart from their defaults ({} when none: the order and the
    provenance are as before): cluster_on, cluster_metric, same_order."""
    o = {"cluster_on": getattr(args, "cluster_on", None) or "share",
         "cluster_metric": getattr(args, "cluster_metric", None) or "euclidean",
         "same_order": bool(getattr(args, "same_order", False))}
    return {k: v for k, v in o.items() if v != {"cluster_on": "share", "cluster_metric": "euclidean",
                                                 "same_order": False}[k]}


def check_same_labels(rows, cols, where):
    """Exit 4 unless the rows and columns hold the same labels (`--same-order`)."""
    r, c = set(rows) - {OTHER_K}, set(cols) - {OTHER_K}
    if r != c:
        raise UserFixableError(
            f"{where}: --same-order gives the rows and the columns one order, so both must show the same labels; "
            f"only in the rows: {sorted(int(k) for k in r - c) or 'none'}, only in the columns: "
            f"{sorted(int(k) for k in c - r) or 'none'}. Give the same list to --rows and --cols (or lower "
            "--min-share), or leave out --same-order")


def same_order_lists(ro, co, rows_k, cols_k, where):
    """(rows, cols) with one order for both (`--same-order`): the order of an explicit --rows list, else of
    --cols, else the rows' order; 'All other' (OTHER_K) stays last. Both lists given: kept as they are, logged."""
    if rows_k and cols_k:
        if [k for k in ro if k != OTHER_K] != [k for k in co if k != OTHER_K]:
            log.warning("%s: --rows and --cols both give an order, so --same-order changes nothing", where)
        return ro, co
    lead = co if (cols_k and not rows_k) else ro
    body = [k for k in lead if k != OTHER_K]
    return (body + [k for k in ro if k == OTHER_K]), (body + [k for k in co if k == OTHER_K])


def crosstab_order(args, joint, how, log2oe=None, vlim=DOT_VLIM):
    """plotting.matrix_order with the `plot crosstab` options (--cluster-on, --cluster-metric, --same-order)."""
    return P.matrix_order(joint, how, log2oe=log2oe, cluster_on=getattr(args, "cluster_on", None) or "share",
                          metric=getattr(args, "cluster_metric", None) or "euclidean",
                          same_order=bool(getattr(args, "same_order", False)), vlim=vlim)


def share_text(share):
    """Text of a --bar-labels share: percent with no decimal from 10%, one decimal below ('23', '4.5')."""
    pct = 100.0 * share
    return f"{pct:.0f}" if pct >= 10 else f"{pct:.1f}"


def bar_titles(spec, top, right):
    """(top, right) bar titles from `--bar-titles 'TOP;RIGHT'` (a literal \\n is a line break; a blank part keeps
    the default)."""
    if not spec:
        return top, right
    parts = [s.replace("\\n", "\n").strip() for s in str(spec).split(";")]
    if len(parts) > 2:
        raise UserFixableError(f"--bar-titles takes two titles separated by ';' (top bar;right bar), got "
                               f"{len(parts)}: {spec!r}")
    parts += [""] * (2 - len(parts))
    return parts[0] or top, parts[1] or right


_SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎", "0123456789+−=()"))
_SUP = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾", "0123456789+−=()"))


def math_text(text):
    """A legend title as matplotlib draws it: subscript and superscript characters (log₂, µm²) become math
    sub/superscripts in the figure's own font, since common fonts (Arial) lack those glyphs; text that already
    holds $...$ is left as written (a math formula); a literal \\n is a line break."""
    s = str(text).replace("\\n", "\n")
    if "$" in s:
        return s
    out, i = [], 0
    while i < len(s):
        for table, mark in ((_SUB, "_"), (_SUP, "^")):
            if s[i] in table:
                j = i
                while j < len(s) and s[j] in table:
                    j += 1
                out.append("$" + mark + "{\\mathregular{" + "".join(table[ch] for ch in s[i:j]) + "}}$")
                i = j
                break
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def true_minus(text):
    """`text` with ASCII hyphen-minus signs replaced by the minus sign U+2212."""
    return str(text).replace("-", "−")


def crosstab_hexes(df):
    """{layer: {K: hex}} from the color_a/color_b columns of crosstab tables (empty when absent).
    Grouped tables need them (K = group number, so the dataset's colours would be wrong)."""
    out = {}
    for lc, kc, cc in (("layer_a", "K_a", "color_a"), ("layer_b", "K_b", "color_b")):
        if cc not in df.columns:
            continue
        d = df[df[cc].notna()]
        for (lay, k), c in zip(zip(d[lc], d[kc]), d[cc]):
            out.setdefault(lay, {})[int(k)] = str(c)
    return out


def _safe(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(s))


# ---------------------------------------------------------------- crosstab --style dot

def other_name(layer):
    return f"All other {layer} labels"


def crosstab_lump_others(d, rows, cols, pseudo=DOT_PSEUDO):
    """One (roi, layer_a, layer_b) block with the rows not in `rows` lumped into one row K_a = OTHER_K and the
    columns not in `cols` into one column K_b = OTHER_K ('All other <layer> labels'). Cells of a shown row and a
    shown column are kept as they are (punkst's values); a cell with a lumped side gets the summed joint, expected
    = row mass x column mass / total, log2oe = log2((joint + pseudo) / (expected + pseudo)) and the shares
    re-derived from the sums, log10p NA. The mass of a lumped row (column) is the sum of the removed rows
    (columns). Returns (block, info {rows, cols: the lumped K; row_mass, col_mass: their joint mass})."""
    rows, cols = set(int(k) for k in rows), set(int(k) for k in cols)
    ka, kb = d["K_a"].astype(int), d["K_b"].astype(int)
    in_a, in_b = ka.isin(rows), kb.isin(cols)
    info = {"rows": sorted(set(ka[~in_a])), "cols": sorted(set(kb[~in_b])),
            "row_mass": float(d.loc[~in_a, "joint"].sum()), "col_mass": float(d.loc[~in_b, "joint"].sum())}
    keep = d[in_a & in_b].copy()
    lump = d[~(in_a & in_b)]
    if lump.empty:
        return keep, info
    total = float(d["joint"].sum())
    rs = d.groupby(ka.where(in_a, OTHER_K))["joint"].sum()
    cs = d.groupby(kb.where(in_b, OTHER_K))["joint"].sum()
    j = lump.groupby([ka[lump.index].where(in_a[lump.index], OTHER_K).rename("K_a"),
                      kb[lump.index].where(in_b[lump.index], OTHER_K).rename("K_b")])["joint"].sum().reset_index()
    first = d.iloc[0]
    la, lb = first["layer_a"], first["layer_b"]
    names_a = dict(zip(ka, d["name_a"]))
    names_b = dict(zip(kb, d["name_b"]))
    new = pd.DataFrame({"K_a": j["K_a"].astype(int), "K_b": j["K_b"].astype(int), "joint": j["joint"]})
    new["expected"] = rs.reindex(new["K_a"]).to_numpy() * cs.reindex(new["K_b"]).to_numpy() / total if total else 0.0
    new["log2oe"] = np.log2((new["joint"] + pseudo) / (new["expected"] + pseudo))
    new["frac_of_a"] = new["joint"] / rs.reindex(new["K_a"]).replace(0, np.nan).to_numpy()
    new["frac_of_b"] = new["joint"] / cs.reindex(new["K_b"]).replace(0, np.nan).to_numpy()
    new["log10p"] = np.nan
    new["name_a"] = [other_name(la) if k == OTHER_K else names_a.get(k, str(k)) for k in new["K_a"]]
    new["name_b"] = [other_name(lb) if k == OTHER_K else names_b.get(k, str(k)) for k in new["K_b"]]
    for c in d.columns:   # roi, layers, sample, both_coverage ...: constant within the block
        if c not in new.columns:
            new[c] = first[c] if d[c].nunique(dropna=False) <= 1 else np.nan
    new["lumped"] = True
    keep["lumped"] = False
    return pd.concat([keep, new[keep.columns]], ignore_index=True), info


def dot_order(d, rows, cols, rows_given=False, cols_given=False):
    """(rows, cols) of a dot-style crosstab: rows by mass (heaviest first) unless given; each column placed after
    its best row partner (the row label holding most of its joint mass, over all rows of the block), by its share
    of that partner (frac_of_b); columns whose partner is not shown follow by mass. OTHER_K stays last."""
    rs = d.groupby("K_a")["joint"].sum()
    cs = d.groupby("K_b")["joint"].sum()
    body_r = [k for k in rows if k != OTHER_K]
    body_c = [k for k in cols if k != OTHER_K]
    if not rows_given:
        body_r = sorted(body_r, key=lambda k: -rs.get(k, 0.0))
    if not cols_given:
        dd = d[d["K_a"] != OTHER_K]
        best = dd.loc[dd.groupby("K_b")["joint"].idxmax(), ["K_b", "K_a"]].set_index("K_b")["K_a"].astype(int) \
            if len(dd) else pd.Series(dtype=int)
        fb = d.pivot_table(index="K_a", columns="K_b", values="frac_of_b", aggfunc="sum").fillna(0.0)
        out = []
        for r in body_r:
            grp = [c for c in body_c if best.get(c) == r]
            out += sorted(grp, key=lambda c: -float(fb.at[r, c]) if (r in fb.index and c in fb.columns) else 0.0)
        out += sorted([c for c in body_c if c not in out], key=lambda c: -cs.get(c, 0.0))
        body_c = out
    return body_r + ([OTHER_K] if OTHER_K in rows else []), body_c + ([OTHER_K] if OTHER_K in cols else [])


def parse_bars(spec):
    """--bars 'top[,right]' -> {'top', 'right'} subset."""
    parts = set(_csv(spec)) if spec else set()
    bad = parts - {"top", "right", "none"}
    if bad:
        raise UserFixableError(f"--bars takes top, right or top,right; got {spec!r}")
    return parts - {"none"}


def _text_mm(labels, size, weight="normal"):
    """Width in mm of the widest line of `labels` (a label may hold several lines)."""
    return max([_text_width_pt(ln, size, weight) for s in labels for ln in str(s).split("\n")] + [0.0]) * 25.4 / 72


def wrap_mm(text, width_mm, size, weight="normal"):
    """`text` broken at spaces into lines no wider than width_mm at `size` pt (a single word longer than that
    stays whole). Used for long label names and titles, so that they do not set the size of a figure."""
    lines, cur = [], ""
    for word in str(text).split():
        trial = f"{cur} {word}" if cur else word
        if cur and _text_width_pt(trial, size, weight) * 25.4 / 72 > width_mm:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return "\n".join(lines + ([cur] if cur else [])) or str(text)


def _line_mm(size):
    """Height in mm of one line of text at `size` pt."""
    return size * 25.4 / 72 * 1.2


def _pitch(labels, cell, size):
    """Cell size in mm along an axis whose labels may hold several lines: `cell`, or wider so that the lines of
    the longest label fit beside each other."""
    n = max([str(s).count("\n") + 1 for s in labels] + [1])
    return cell if n == 1 else max(cell, n * _line_mm(size) + 0.6)


def _pair_title(args, roi, a, b):
    """Default title of a crosstab drawn with --titles: 'ROI: A x B', plus '(draft names)' when draft names of a
    Names table are on the figure."""
    return f"{roi}: {a} x {b}" + (" (draft names)" if _names_note(args) else "")


def pair_titles(args, df):
    """(title of layer A, title of layer B) from `plot crosstab --titles A,B`, or None. The table must hold one
    pair of layers (after --layer-a / --layer-b)."""
    if not getattr(args, "titles", None):
        return None
    t = [x.strip() for x in str(args.titles).split(",")]
    if len(t) != 2:                  # 'A,B', ' ,B', 'A, ' and ' , ' (blank axis names) are taken as they are
        t = _csv(args.titles)
    if len(t) != 2:
        raise UserFixableError(f"--titles takes two names, one for each layer, separated by a comma (e.g. "
                               f"--titles 'Pixel programs,Cells'); got {len(t)}: {args.titles!r}")
    pairs = list(dict.fromkeys(zip(df.layer_a, df.layer_b)))
    if len(pairs) > 1:
        raise UserFixableError(f"--titles names one pair of layers, but the table holds {len(pairs)} pairs ("
                               + ", ".join(f"{a} x {b}" for a, b in pairs)
                               + "). Pick one pair with --layer-a and --layer-b")
    return t[0], t[1]


def _chips(ax, hexes, orientation, frac):
    """Square colour chips, one per row (vertical) or column (horizontal), in an axes as wide (tall) as one chip
    plus a margin; `frac` = that width / the cell size in mm, so a chip is 0.9 of the axes both ways."""
    from matplotlib.patches import Rectangle
    n = len(hexes)
    side = 0.9 * frac         # the chip's length along the rows (columns), in cells
    for i, c in enumerate(hexes):
        if orientation == "vertical":
            ax.add_patch(Rectangle((0.05, i + 0.5 - side / 2), 0.9, side, facecolor=c, edgecolor="#555555", lw=0.3))
        else:
            ax.add_patch(Rectangle((i + 0.5 - side / 2, 0.05), side, 0.9, facecolor=c, edgecolor="#555555", lw=0.3))
    if orientation == "vertical":
        ax.set_xlim(0, 1)
        ax.set_ylim(n, 0)
    else:
        ax.set_xlim(0, n)
        ax.set_ylim(1, 0)
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)


def _dot_print_options(args, bars):
    """The print options of `plot crosstab --style dot` (defaults: the figure as before), checked. Returns a dict;
    `layout` holds the options given, for the provenance."""
    g = lambda name, default=None: getattr(args, name, default)   # noqa: E731  (tests pass a bare namespace)
    o = {"bar_labels": g("bar_labels"), "col_rotation": 90.0 if g("col_rotation") is None else float(g("col_rotation")),
         "row_mm": g("row_mm"), "dot_max_mm": g("dot_max_mm"), "bar_titles": g("bar_titles"),
         "size_title": g("size_title"), "color_title": g("color_title"), "legend_pos": LC.position(args, warn=False),
         "legend_rotate": g("legend_rotate"), "grid": g("grid") or "both",
         "right_bar_mm": 18.0 if g("right_bar_mm") is None else float(g("right_bar_mm"))}
    o["legend_below"] = o["legend_pos"] == "below"     # --legend-below, or --legend-pos below
    if not 0.0 <= o["col_rotation"] <= 90.0:
        raise UserFixableError(f"--col-rotation takes an angle from 0 to 90 degrees, got {o['col_rotation']:g}")
    for opt, key in (("--row-mm", "row_mm"), ("--dot-max-mm", "dot_max_mm"), ("--right-bar-mm", "right_bar_mm")):
        if o[key] is not None and not float(o[key]) > 0:
            raise UserFixableError(f"{opt} takes a size in mm above 0, got {o[key]:g}")
    if o["bar_labels"] and o["bar_labels"] != "top:share":
        raise UserFixableError(f"--bar-labels takes top:share, got {o['bar_labels']!r}")
    if o["bar_labels"] and "top" not in bars:
        raise UserFixableError("--bar-labels top:share prints the shares above the top share bars: add --bars top "
                               "(or --bars top,right)")
    if o["grid"] not in ("both", "rows", "columns", "none"):
        raise UserFixableError(f"--grid takes both, rows, columns or none, got {o['grid']!r}")
    given = {"bar_labels": o["bar_labels"], "composition": g("composition") if o["bar_labels"] else None,
             "col_rotation": o["col_rotation"] if o["col_rotation"] != 90.0 else None, "row_mm": o["row_mm"],
             "dot_max_mm": o["dot_max_mm"], "bar_titles": o["bar_titles"], "size_title": o["size_title"],
             "color_title": o["color_title"], "legend_below": o["legend_below"] or None,
             "legend_pos": o["legend_pos"] if o["legend_pos"] == "lower-left" else None,
             "legend_rotate": o["legend_rotate"] if o["legend_pos"] == "lower-left" else None,
             "grid": o["grid"] if o["grid"] != "both" else None,
             "right_bar_mm": o["right_bar_mm"] if o["right_bar_mm"] != 18.0 else None}
    o["layout"] = {k: v for k, v in given.items() if v is not None}
    return o


def _rotated_extent(labels, size, angle):
    """[(across, down)] in mm of each (multi-line) label drawn at `angle` degrees, anchored at its top right:
    how far it reaches to the left of and below its anchor."""
    th = np.radians(angle)
    out = []
    for s in labels:
        w = _text_mm([s], size)
        h = (str(s).count("\n") + 1) * _line_mm(size)
        out.append((w * np.cos(th), w * np.sin(th) + h * np.cos(th)))
    return out


def crosstab_dot_figure(blk, rows, cols, row_labels, col_labels, row_hex, col_hex, la, lb, args, title=None,
                        coverage=None, col_share=None, cell_mm=None, legend_pos=None, fallback=True):
    """Draw the dot-style crosstab of one block (rows / cols: K in display order, OTHER_K allowed). Returns
    (fig, info). Dot area = args.size (share in [0, 1]), colour = args.color (log2oe clipped at +-args.vlim).
    la / lb: the axis names (the layer ids, or `--titles`; blank = no axis name). Row and column names longer than
    ROW_WRAP_MM / COL_WRAP_MM are wrapped; the rows (columns) are then spaced to hold the lines, the dots keep their
    size. Print options (`_dot_print_options`): column-name angle, row height apart from the column width, the
    largest dot's diameter, the wording of the bar and legend titles, legends under the right bars, grid lines,
    the right bars' width, and col_share {K_b: share} printed above the top bars (--bar-labels top:share).
    cell_mm: the column width in mm (default args.cell_mm; `--print-width-mm` passes the one it derived).
    Keys (--legend-pos): right (default), below (under the right bars) or lower-left (in the empty corner under the
    row names, legend_corner.place; when they do not fit there the figure is drawn again with the keys at the right
    and info['legend_fallback'] says why). legend_pos: the position to use instead of the options'. fallback=False:
    when the keys do not fit the corner the figure is returned without keys and info['legend_unplaced'] says why
    (its width is that of the figure with the keys in the corner, so a search for a width sees one layout)."""
    import matplotlib as mpl
    bars = parse_bars(args.bars)
    scale = getattr(args, "size_scale", None) or "sqrt"
    s0 = 1.0 if getattr(args, "size_s0", None) is None else float(args.size_s0)
    if scale == "log1p" and not s0 > 0:
        raise UserFixableError(f"--size-s0 takes a share in % above 0, got {s0:g}")
    ref_spec = getattr(args, "size_ref", None)
    refs = None if ref_spec is None else _csv(ref_spec, float)
    if refs is not None and (not refs or any(v <= 0 or v > 100 for v in refs)):
        raise UserFixableError(f"--size-ref takes percentages in (0, 100], got {args.size_ref!r}")
    opt = _dot_print_options(args, bars)
    pos = legend_pos or opt["legend_pos"]
    rc_entry = P.plt.rcParams.copy() if pos == "lower-left" else None   # (P.figure restyles; a redraw starts here)
    nr, nc = len(rows), len(cols)
    cell = float(args.cell_mm if cell_mm is None else cell_mm)
    row_cell = float(opt["row_mm"]) if opt["row_mm"] else cell
    fs = plt_small()
    piv = lambda v: blk.pivot_table(index="K_a", columns="K_b", values=v, aggfunc="sum")  # noqa: E731
    size = piv(args.size).reindex(index=rows, columns=cols).to_numpy(dtype=float)
    size = np.where(size > 0, size, np.nan)
    if refs is None:         # the legend steps: the house steps, or round steps spanning the shares (log1p)
        refs = (P.size_steps(100 * size) if scale == "log1p" else None) or [float(v) for v in DOT_SIZE_REF]
    colv = piv(args.color).reindex(index=rows, columns=cols).to_numpy(dtype=float)
    fa = piv("frac_of_a").reindex(index=rows, columns=cols).fillna(0.0)
    fb = piv("frac_of_b").reindex(index=rows, columns=cols).fillna(0.0)
    sw = min(2.0, 0.65 * min(cell, row_cell))
    chip_gap = 0.6
    row_labels = [wrap_mm(t, ROW_WRAP_MM, fs) for t in row_labels]
    col_labels = [wrap_mm(t, COL_WRAP_MM, fs) for t in col_labels]
    cell_w, cell_h = _pitch(col_labels, cell, fs), _pitch(row_labels, row_cell, fs)
    row_w = _text_mm(row_labels, fs)
    rot = opt["col_rotation"]
    if rot == 90.0:
        col_h = _text_mm(col_labels, fs)
    else:                    # slanted names reach down and to the left of their chip
        ext = _rotated_extent(col_labels, fs, rot)
        col_h = max([e[1] for e in ext] + [0.0])
    top_txt, right_txt = bar_titles(opt["bar_titles"], "% of column\nlabel by\nrow label",
                                    "% of row label\nby column label")
    lab_line = fs * 25.4 / 72 * 1.25
    left = 2.0 + lab_line + 1.0 + row_w + 1.5 + sw + chip_gap
    if "top" in bars:
        left = max(left, _text_mm(top_txt.split("\n"), fs) + 4.0)
    if rot != 90.0:
        reach = 0.5 if rot == 0.0 else 1.0     # level names are centred under their chip
        left = max([left] + [reach * a - (j + 0.5) * cell_w + 1.5 for j, (a, _) in enumerate(ext)])
    dots_w, dots_h = nc * cell_w, nr * cell_h
    top_h, top_gap = (9.0, 1.2) if "top" in bars else (0.0, 0.0)
    right_w, right_gap = (opt["right_bar_mm"], 1.5) if "right" in bars else (0.0, 0.0)
    bottom = 2.0 + lab_line + 1.0 + col_h + 1.5 + sw + chip_gap
    side_x = left + dots_w + right_gap + right_w + 5.0
    leg_need = 26.0
    n_right = max(2, right_txt.count("\n") + 1)
    above = top_gap + top_h + ((n_right + 1) * lab_line + 1.0 if "right" in bars else 0.0)
    share_txt, share_upright = None, False
    if opt["bar_labels"] and col_share is not None:
        share_txt = ["" if col_share.get(k) is None else share_text(col_share[k]) for k in cols]
        share_w = _text_mm(share_txt, fs)
        share_upright = share_w > cell_w - 0.4            # wider than a column: upright, as the column names
        above += (share_w if share_upright else _line_mm(fs)) + 0.8
    if pos == "below":       # legends under the right bars, beside the column names
        y0 = max(bottom, leg_need + 2.0)
        leg_x, leg_y = left + dots_w + (right_gap if "right" in bars else 3.0), y0 - 1.5
        W = max(left + dots_w + right_gap + right_w + 2.0, leg_x + 40.0)
    elif pos == "lower-left":    # no key column: the keys go into the corner under the row names, once drawn
        y0 = bottom
        leg_x = leg_y = None
        W = left + dots_w + 3.0
        if "right" in bars:      # the right bars and their title, which may reach beyond them
            W += right_gap + max(right_w, _text_mm(right_txt.split("\n"), fs))
    else:
        y0 = max(bottom, leg_need - dots_h - top_gap - top_h)
        leg_x, leg_y = side_x, None
        W = side_x + 34.0
    H = y0 + dots_h + above + (6.0 if title else 1.5)
    fig = P.figure(W, H)
    ax = P.add_axes_mm(fig, left, y0, dots_w, dots_h)
    if args.color == "log2oe":
        vmax, vmin, cmap_name = float(args.vlim), -float(args.vlim), P.DIV_CMAP
        clabel = "log2 enrichment (obs/exp)"
    else:
        vmax, vmin, cmap_name = 1.0, 0.0, P.SEQ_CMAP
        clabel = "% of row label" if args.color == "frac_of_a" else "% of column label"
    if opt["color_title"]:
        clabel = math_text(opt["color_title"])
    top_txt, right_txt = math_text(top_txt), math_text(right_txt)
    # a dot of 1 is 0.95 x dot_cell across (plotting.dot_matrix): the cell, the smaller side with --row-mm, or
    # --dot-max-mm
    dot_cell = (float(opt["dot_max_mm"]) / 0.95 if opt["dot_max_mm"] else min(cell, row_cell))
    sc, to_s, _ = P.dot_matrix(ax, colv, size, vmax=vmax, vmin=vmin, smax=1.0, cell_mm=dot_cell,
                               cmap_name=cmap_name, edge="#555555", edge_lw=0.25,
                               scale=scale, s0=s0 / 100.0, grid=opt["grid"] in ("both", "rows"))
    if opt["grid"] in ("both", "columns"):
        for j in range(nc):
            ax.axvline(j + 0.5, color="#eeeeee", lw=0.3, zorder=0)
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(True)
        s.set_linewidth(0.4)
        s.set_color("#888888")
    rs = P.add_axes_mm(fig, left - chip_gap - sw, y0, sw, dots_h)
    _chips(rs, row_hex, "vertical", sw / cell_h)
    rs.set_yticks(np.arange(nr) + 0.5, row_labels)
    rs.tick_params(axis="y", length=0, pad=1.5)
    rs.set_ylabel(la, labelpad=2)
    cs_ = P.add_axes_mm(fig, left, y0 - chip_gap - sw, dots_w, sw)
    _chips(cs_, col_hex, "horizontal", sw / cell_w)
    if rot == 90.0:
        cs_.set_xticks(np.arange(nc) + 0.5, col_labels, rotation=90)
    elif rot == 0.0:         # level: each name centred under its chip
        cs_.set_xticks(np.arange(nc) + 0.5, col_labels, rotation=0, ha="center", va="top")
        if _text_mm(col_labels, fs) > cell_w:
            log.warning("--col-rotation 0: the widest column name is %.1f mm, a column %.1f mm, so names run into "
                        "each other; slant them (--col-rotation 45) or widen the columns (--cell-mm)",
                        _text_mm(col_labels, fs), cell_w)
    else:                    # slanted: each name ends at its chip
        cs_.set_xticks(np.arange(nc) + 0.5, col_labels, rotation=rot, ha="right", va="top", rotation_mode="anchor")
    cs_.tick_params(axis="x", length=0, pad=1.5)
    for t in cs_.get_xticklabels():     # wrapped names: every line ends at the colour chip
        t.set_multialignment("center" if rot == 0.0 else "right")
    cs_.set_xlabel(lb, labelpad=3)
    axes = [ax, rs, cs_]
    rhex = dict(zip(rows, row_hex))
    chex = dict(zip(cols, col_hex))
    shown_top = shown_right = None
    if "top" in bars:        # each column label's mass by row label (frac_of_b), the rest grey
        axt = P.add_axes_mm(fig, left, y0 + dots_h + top_gap, dots_w, top_h)
        shown_top = []
        for j, kb in enumerate(cols):
            yb = 0.0
            for ka in rows:
                v = float(fb.at[ka, kb])
                if v > 0:
                    axt.bar(j + 0.5, v, bottom=yb, width=0.72, color=rhex[ka], edgecolor="#555555", linewidth=0.15)
                yb += v
            rest = max(0.0, 1.0 - yb)
            if rest > 1e-9:
                axt.bar(j + 0.5, rest, bottom=yb, width=0.72, color=P.OTHER_COLOR, edgecolor="#555555",
                        linewidth=0.15)
            shown_top.append(round(min(yb, 1.0), 4))
        if share_txt is not None:       # --bar-labels top:share: the column label's share of the region
            for j, t in enumerate(share_txt):
                if t:
                    axt.text(j + 0.5, 1.0 + 0.6 / top_h, t, ha="center", va="bottom", fontsize=fs,
                             rotation=90 if share_upright else 0, clip_on=False)
        axt.set_xlim(0, nc)
        axt.set_ylim(0, 1)
        axt.set_xticks([])
        axt.set_yticks([0, 1], ["0", "100"])
        axt.set_ylabel(top_txt, rotation=0, ha="right", va="center", labelpad=3, fontsize=fs)
        axt.tick_params(axis="y", length=2, pad=1.5)
        for s in ("top", "right"):
            axt.spines[s].set_visible(False)
        axes.append(axt)
    if "right" in bars:      # each row label's mass by column label (frac_of_a), the rest grey
        axr = P.add_axes_mm(fig, left + dots_w + right_gap, y0, right_w, dots_h)
        shown_right = []
        for i, ka in enumerate(rows):
            x = 0.0
            for kb in cols:
                v = float(fa.at[ka, kb])
                if v > 0:
                    axr.barh(i + 0.5, v, left=x, height=0.72, color=chex[kb], edgecolor="#555555", linewidth=0.15)
                x += v
            rest = max(0.0, 1.0 - x)
            if rest > 1e-9:
                axr.barh(i + 0.5, rest, left=x, height=0.72, color=P.OTHER_COLOR, edgecolor="#555555",
                         linewidth=0.15)
            shown_right.append(round(min(x, 1.0), 4))
        axr.set_ylim(nr, 0)
        axr.set_xlim(0, 1)
        axr.set_yticks([])
        axr.xaxis.tick_top()
        axr.set_xticks([0, 1], ["0", "100"])
        axr.tick_params(axis="x", length=2, pad=1.5)
        for s in ("bottom", "right", "left"):
            axr.spines[s].set_visible(False)
        axr.text(0.0, 1.0 + (lab_line + 1.5) / dots_h, right_txt, transform=axr.transAxes, ha="left",
                 va="bottom", fontsize=fs)
        axes.append(axr)
    # legends at the right (or under the right bars): dot size, colour bar, coverage
    ytop = y0 + dots_h + top_gap + top_h if leg_y is None else leg_y
    stitle = "share of row label" if args.size == "frac_of_a" else "share of column label"
    if scale == "log1p":     # a log scale hides how much larger a big share is: say so on the figure
        stitle += " (log scale)"
    if opt["size_title"]:
        stitle = math_text(opt["size_title"])
    handles = P.size_handles([v / 100 for v in refs], to_s, fmt="{:.0%}", face="#9e9e9e", edge="#555555", lw=0.25)
    for h, v in zip(handles, refs):
        h.set_label(f"{v:g}%")
    placed = unplaced = None
    if pos == "lower-left":  # the same keys, in the corner under the row names (measured on the drawn figure)
        if args.color == "log2oe":
            cticks, ctl = [vmin, 0, vmax], [f"≤{vmin:g}", "0", f"≥{vmax:g}"]
            ctl = [true_minus(t) for t in ctl] if opt["color_title"] else ctl
        else:
            cticks, ctl = [0, 0.5, 1], ["0", "50", "100"]
        keys = [LC.SizeKey(stitle, [v / 100 for v in refs], [f"{v:g}%" for v in refs], to_s),
                LC.ColorKey(clabel, P.cmap(cmap_name), vmin, vmax, cticks, ctl)]
        if coverage is not None:
            keys.append(LC.NoteKey(f"Labelled in both: {coverage:.1%}"))
        why = []
        placed = LC.place(fig, keys, corner_of=ax, rotate=opt["legend_rotate"], why=why)
        if placed is None:   # no room: the reason for the warning, with what may make room in this figure
            hints = ["shorter key titles (--size-title, --color-title)"]
            if coverage is not None:
                hints.append("no --coverage line")
            if 0.95 * dot_cell > PRINT_BIG_DOT_MM and not opt["dot_max_mm"]:
                hints.append("smaller dots (--dot-max-mm 3: the key dots are as large as the plot's)")
            if rot != 90.0:  # a slanted name reaches under the row names; an upright one leaves the whole corner
                hints.append("upright column names (--col-rotation 90)")
            no_room = (LC.NO_ROOM % "; ".join(why) + ". What may make room: " + ", ".join(hints)
                       + "; or put the keys under the right share bars (--legend-pos below)")
            if not fallback:     # the caller decides (--print-width-mm: one layout for every width it tries)
                unplaced = no_room
            else:                # the figure as with --legend-pos right
                P.plt.close(fig)
                P.plt.rcParams.update(rc_entry)
                fig, info = crosstab_dot_figure(blk, rows, cols, row_labels, col_labels, row_hex, col_hex, la, lb,
                                                args, title=title, coverage=coverage, col_share=col_share,
                                                cell_mm=cell_mm, legend_pos="right")
                info["legend_fallback"] = no_room
                return fig, info
    else:
        _, ybot, _ = P.place_legends(fig, [{"title": stitle, "handles": handles, "ncol": len(handles)}], leg_x,
                                     ytop)
        cbar_y = ybot - 6.5 - 1.6          # below the size legend, room for the colour bar title
        cax = P.add_axes_mm(fig, leg_x, cbar_y, 20.0, 1.6)
        norm = mpl.colors.Normalize(vmin, vmax)
        cb = fig.colorbar(mpl.cm.ScalarMappable(norm=norm, cmap=P.cmap(cmap_name)), cax=cax,
                          orientation="horizontal")
        if args.color == "log2oe":
            cb.set_ticks([vmin, 0, vmax])
            ticks = [f"≤{vmin:g}", "0", f"≥{vmax:g}"]
            cb.set_ticklabels([true_minus(t) for t in ticks] if opt["color_title"] else ticks)
        else:
            cb.set_ticks([0, 0.5, 1])
            cb.set_ticklabels(["0", "50", "100"])
        cb.outline.set_linewidth(0.4)
        cb.ax.tick_params(length=2, pad=1, width=0.4)
        cax.set_title(clabel, loc="left", fontsize=fs, fontweight="normal", pad=2)
        if coverage is not None:
            W_, H_ = (v / P.MM for v in fig.get_size_inches())
            fig.text(leg_x / W_, (cbar_y - 6.0) / H_, f"Labelled in both: {coverage:.1%}", ha="left",
                     va="top", fontsize=fs)
    if title:
        P.fig_title(fig, title, axes)
    info = {"vlim": float(args.vlim) if args.color == "log2oe" else None, "size": args.size, "color": args.color,
            "size_ref": refs, "size_scale": scale, "size_s0": s0 if scale == "log1p" else None,
            "bars": sorted(bars), "top_bar_shown_share": shown_top,
            "right_bar_shown_share": shown_right, "layout": opt["layout"],
            "dot_max_mm": round(0.95 * dot_cell, 4) if (opt["dot_max_mm"] or opt["row_mm"]) else None,
            "top_bar_labels": ({int(k): t for k, t in zip(cols, share_txt)} if share_txt is not None else None)}
    if placed is not None:
        info["legend_corner"] = LC.placed_info(placed)
    if unplaced:
        info["legend_unplaced"] = unplaced
    return fig, info


# ---------------------------------------------------------------- markers

def marker_matrix(df, factors, top, pseudobulk=None):
    """Genes (top `top` per factor, grouped by factor) x factors. Returns (genes, gene_factor,
    log2fc DataFrame, share DataFrame, count DataFrame); cells absent from the table are NaN
    unless filled from a 1-vs-rest pseudobulk table (gene x K counts), whose fold change is the same
    pseudocounted odds ratio punkst de-chisq reports."""
    d = df[df.K.isin(factors)]
    genes, owner = [], {}
    for k in factors:
        for g in d[(d.K == k)].sort_values("rank").head(top)["gene"]:
            if g not in owner:
                owner[g] = k
                genes.append(g)
    idx = pd.MultiIndex.from_frame(df[["gene", "K"]])
    fc = pd.Series(np.log2(df["fold_change"].astype(float).clip(lower=1e-9)).to_numpy(), index=idx)
    share = pd.Series((df["count"] / df["gene_total"].replace(0, np.nan)).to_numpy(), index=idx)
    cnt = pd.Series(df["count"].astype(float).to_numpy(), index=idx)
    fc, share, cnt = (s[~s.index.duplicated()].unstack("K").reindex(index=genes, columns=factors)
                      for s in (fc, share, cnt))
    if pseudobulk is not None:
        pb = pseudobulk.set_index(pseudobulk.columns[0])
        pb.columns = [int(c) for c in pb.columns]
        pb = pb.astype(float)
        gt, kt, tot = pb.sum(axis=1), pb.sum(axis=0), pb.to_numpy().sum()
        for k in factors:
            if k not in pb.columns:
                continue
            c = pb[k].reindex(genes).fillna(0.0)
            g = gt.reindex(genes).fillna(0.0)
            # the same statistic as the table's cells: punkst de-chisq 1-vs-rest FoldChange, i.e. the odds
            # ratio (a*d)/(b*c) of the 2x2 table gene/other genes x K/other labels, 0.5 added to each cell
            a, b = c + PSEUDOCOUNT, kt[k] - c + PSEUDOCOUNT
            cc, d = g - c + PSEUDOCOUNT, tot - kt[k] - (g - c) + PSEUDOCOUNT
            lfc = np.log2((a * d) / (b * cc))
            fc[k] = fc[k].fillna(lfc)
            share[k] = share[k].fillna(c / g.replace(0, np.nan))
            cnt[k] = cnt[k].fillna(c)
    return genes, owner, fc, share, cnt


PSEUDOCOUNT = 0.5             # punkst de-chisq --pseudocount default, for --pseudobulk fills
MARKERS_LONG_LABEL = 6       # --orient auto: factor labels longer than this go on rows
MARKERS_MAX_GENE_COLS = 60    # ... unless there would be more gene columns than this


def markers_orientation(orient, factor_labels, genes):
    """'factors-rows' or 'genes-rows'. auto: rotated column labels waste space when they are long
    (K:name), so long factor labels go on the rows unless that makes too many gene columns."""
    if orient in ("factors-rows", "genes-rows"):
        return orient
    longest = max((len(s) for s in factor_labels), default=0)
    return "factors-rows" if longest > MARKERS_LONG_LABEL and len(genes) <= MARKERS_MAX_GENE_COLS \
        else "genes-rows"


def run_markers(args):
    _start(args)
    df = _read(args.inputs, "markers")
    df["K"] = df["K"].astype(int)
    lays = list(dict.fromkeys(df.layer))
    layer = args.layer or (lays[0] if len(lays) == 1 else None)
    if layer is None:
        raise AmbiguousError(f"markers table has several layers ({', '.join(lays)}): choose one with --layer",
                             choices=lays)
    df = df[df.layer == layer]
    if df.empty:
        raise UserFixableError(f"layer '{layer}' not in the table (have {', '.join(lays)})")
    compare = {"label_a", "label_b", "low_n"} <= set(df.columns)
    dropped_low_n = 0
    if compare:
        la, lb = df["label_a"].iloc[0], df["label_b"].iloc[0]
        if not args.keep_low_n:
            bad = df["low_n"].astype(str).str.lower().eq("true") | df["direction"].astype(str).str.startswith("absent:")
            dropped_low_n = int(bad.sum())
            df = df[~bad]
            if dropped_low_n:
                log.info("compare table: dropped %d low_n / absent-label rows (--keep-low-n keeps them)",
                         dropped_low_n)
            if df.empty:
                raise UserFixableError("no compare rows left after dropping low_n rows; use --keep-low-n")
        log.info("compare table %s vs %s: color = log2(fold change), > 0 = higher in %s", la, lb, la)
    factors = _csv(args.factors, int) or sorted(df.K.unique())
    bad = [k for k in factors if k not in set(df.K)]
    if bad:
        raise UserFixableError(f"factor(s) {bad} not in the markers table for {layer}")
    if compare and args.pseudobulk:
        raise UserFixableError(
            f"--pseudobulk fills cells with a factor-vs-rest fold change, not {la} / {lb}: it cannot be "
            "used with a compare table (`markers --compare/--rest`); drop --pseudobulk (blank cells are "
            "genes without a significant difference)")
    pb = read_tsv(args.pseudobulk) if args.pseudobulk else None
    genes, owner, fc, share, cnt = marker_matrix(df, factors, args.top, pb)
    blank = int(fc.isna().to_numpy().sum())
    if blank:
        log.info("%d of %d gene x factor cells have no value in the markers table%s", blank, fc.size,
                 "" if pb is not None else " (blank; give --pseudobulk to fill them)")
    pal = Palette(args)
    t = pal.table(layer, factors, names=_kv(dict(zip(df.K, df.name))))
    names = P.name_map(t)
    flab = [_lab(args, k, names.get(k)) for k in factors]
    fhex = P.colors_for(t, factors)
    lfc = fc.to_numpy(dtype=float)
    size = (share if args.size == "share" else cnt).to_numpy(dtype=float)
    style, style_note = args.style, None
    unsized = int((np.isfinite(lfc) & ~np.isfinite(size)).sum())
    if style == "dot" and unsized:
        if not np.isfinite(size).any():
            # e.g. the Catalog's published DE table (`markers` default mode) has no per-factor counts
            style_note = (f"the markers table has no {args.size} values (no per-factor counts, e.g. the "
                          "Catalog's published DE table): drawn as a heatmap; give --pseudobulk for dot sizes")
            style = "heatmap"
        else:
            style_note = (f"{unsized} gene x factor cells have a fold change but no {args.size}: no dot is "
                          "drawn for them (--style heatmap shows them; --pseudobulk fills them)")
        log.warning(style_note)
    orient = markers_orientation(getattr(args, "orient", "auto"), flab, genes)
    transpose = orient == "factors-rows"
    if transpose:
        lfc, size = lfc.T, size.T
        row_labels, col_labels, row_hex = flab, genes, fhex
        col_hex = [P.color_for(t, owner[g]) for g in genes]
    else:
        row_labels, col_labels, col_hex = genes, flab, fhex
        row_hex = [P.color_for(t, owner[g]) for g in genes]
    nr, nc = lfc.shape
    title = title_of(args, layer)
    fig, ax, rs, cs, (xs, yt) = _matrix_axes(0, nr, nc, args.cell_mm, row_labels, col_labels, title,
                                             side_w=38 if style == "dot" else 24)
    finite = lfc[np.isfinite(lfc)]
    vmax = args.vmax or (max(1.0, float(np.percentile(np.abs(finite), 98))) if finite.size else 1.0)
    cmap = P.cmap(P.DIV_CMAP)
    if style == "heatmap":
        im = ax.imshow(np.ma.masked_invalid(lfc), cmap=cmap, vmin=-vmax, vmax=vmax, aspect="auto",
                       extent=(0, nc, nr, 0), interpolation="none")
        for i in range(nr + 1):
            ax.axhline(i, color="white", lw=0.3)
        for j in range(nc + 1):
            ax.axvline(j, color="white", lw=0.3)
    else:
        smax = 1.0 if args.size == "share" else float(np.nanmax(size)) if np.isfinite(size).any() else 1.0
        # colour = log2 enrichment, area = share of the gene's molecules (plotting.dot_matrix convention)
        im, to_s, vmax = P.dot_matrix(ax, lfc, size, vmax=vmax, smax=smax, cell_mm=args.cell_mm,
                                      scale=getattr(args, "size_scale", "sqrt"))
        vals = [0.1, 0.25, 0.5, 1.0] if args.size == "share" else [P.nice_length(smax * f) for f in (0.1, 0.3, 1)]
        fmt = "{:.0%}" if args.size == "share" else "{:g}"
        stitle = "share of gene\nin factor" if args.size == "share" else "count in factor"
        if compare:
            stitle = f"share of gene\nin {la}" if args.size == "share" else f"count in {la}"
    # block separators between factor groups
    owners = [owner[g] for g in genes]
    for i in range(1, len(genes)):
        if owners[i] != owners[i - 1]:
            if transpose:
                ax.axvline(i, color=P.MUTED, lw=0.4)
            else:
                ax.axhline(i, color=P.MUTED, lw=0.4)
    _label_axes(ax, rs, cs, row_labels, col_labels, row_hex, col_hex)
    for s in ax.spines.values():
        s.set_visible(True)
        s.set_linewidth(0.4)
        s.set_color("#bbbbbb")
    _colorbar(fig, im, xs, yt - 2, f"log2 FC ({la} / {lb})" if compare else "log2 fold change", h=14)
    if style == "dot":
        lax = P.add_axes_mm(fig, xs + 13, yt - 3, 1, 1)
        lax.set_axis_off()
        P.size_legend(lax, vals, lambda v: float(to_s(v)), fmt=fmt, title=stitle, bbox_to_anchor=(0, 1))
    P.fig_title(fig, title, [ax, rs, cs])
    prefix = _out_prefix(args, "markers", args.inputs[0])
    _finish(fig, prefix, args, {"tables": args.inputs, "pseudobulk": args.pseudobulk},
            {"layer": layer, "factors": [int(k) for k in factors], "top": args.top, "style": style, "size": args.size,
             "vmax": vmax, "genes": genes, "orient": orient},
            {"blank_cells": blank, "color_sources": pal.sources, "compare": compare,
             "dropped_low_n": dropped_low_n, "style_requested": args.style, "style_note": style_note})
    return _result(args, "markers", layer=layer, factors=[int(k) for k in factors], genes=genes,
                   gene_factor={g: int(owner[g]) for g in genes}, style=style, size=args.size,
                   orient=orient, vmax=float(vmax), blank_cells=blank, compare=compare,
                   dropped_low_n=dropped_low_n, color_sources=dict(pal.sources), style_note=style_note,
                   unsized_cells=unsized if args.style == "dot" else 0)


# ---------------------------------------------------------------- similarity (compare-models)

SIMILARITY_VALUES = ("similarity", "spatial_frac_of_a", "spatial_frac_of_b", "spatial_log2oe")


def add_similarity_args(p):
    p.add_argument("--value", choices=SIMILARITY_VALUES, default="similarity",
                   help="cell value (default similarity; spatial_* need `compare-models --spatial`)")
    p.add_argument("--order", choices=("matched", "K"), default="matched",
                   help="matched (default): Hungarian matches on the diagonal; K: factor ids")
    p.add_argument("--rows", metavar="K,K|@FILE[:NAME]",
                   help="comma list of model-A factors to show (default: all). " + K_LIST_FILE_HELP)
    p.add_argument("--cols", metavar="K,K|@FILE[:NAME]",
                   help="comma list of model-B factors to show (default: all; with --rows only columns reaching "
                        "--min-col-value in a shown row, or a row's best); @FILE as for --rows")
    p.add_argument("--min-col-value", type=float, default=0.1,
                   help="with --rows and no --cols: drop columns below this in every shown row (default 0.1)")
    p.add_argument("--vmin", type=float, help="color scale minimum (default 0, or symmetric when negative)")
    p.add_argument("--vmax", type=float, help="color scale maximum (default 1, log2oe: 98th percentile)")
    p.add_argument("--no-box", action="store_true", help="do not box the matched cells")
    p.add_argument("--annot", choices=("auto", "yes", "no"), default="auto",
                   help="print values (x100) in cells (auto: up to 200 cells)")
    p.add_argument("--cell-mm", type=float, default=2.4, help="heatmap cell size in mm (default 2.4)")


def similarity_matrix(df, value="similarity", rows=None, cols=None):
    """(values K_a x K_b DataFrame, names_a, names_b, colors_a, colors_b, (label_a, label_b))."""
    if value not in df.columns:
        raise UserFixableError(f"column '{value}' not in the table (run `cartoagent compare-models --spatial` for "
                               "spatial_* values)")
    d = df.copy()
    d["K_a"], d["K_b"] = d["K_a"].astype(int), d["K_b"].astype(int)
    if rows:
        d = d[d.K_a.isin(rows)]
    if cols:
        d = d[d.K_b.isin(cols)]
    if d.empty:
        raise UserFixableError("no rows left after --rows/--cols")
    m = d.pivot_table(index="K_a", columns="K_b", values=value, aggfunc="first")
    first = lambda c: (d[c].iloc[0] if c in d.columns else None)   # noqa: E731
    names_a = dict(zip(d.K_a, d.name_a.astype(str)))
    names_b = dict(zip(d.K_b, d.name_b.astype(str)))
    cola = dict(zip(d.K_a, d["color_a"])) if "color_a" in d.columns else {}
    colb = dict(zip(d.K_b, d["color_b"])) if "color_b" in d.columns else {}
    return m, names_a, names_b, cola, colb, (first("model_a") or "A", first("model_b") or "B")


def similarity_boxes(val, pairs, value):
    """Cells to box: the one-to-one (Hungarian) pairs for gene-profile similarity; for spatial values,
    which are many-to-one by nature (several fine programs inside one coarse one), each row's best
    column (spatial_frac_of_a, spatial_log2oe) or each column's best row (spatial_frac_of_b), so the
    boxes sit on the dark cells."""
    if value == "similarity":
        return list(pairs)
    v = np.nan_to_num(np.asarray(val, dtype=float), nan=-np.inf)
    if value == "spatial_frac_of_b":
        return [(int(np.argmax(v[:, j])), j) for j in range(v.shape[1]) if np.isfinite(v[:, j]).any()
                and v[:, j].max() > 0]
    return [(i, int(np.argmax(v[i]))) for i in range(v.shape[0]) if np.isfinite(v[i]).any() and v[i].max() > 0]


def similarity_figure(df, prefix, args, inputs):
    """Draw the compare-models heatmap (shared by `cartoagent plot similarity` and `cartoagent compare-models`)."""
    from cartoagent import compare as CM
    P.style(args.font_size)
    rows_k, rows_src = k_list(getattr(args, "rows", None), "--rows")
    cols_k, cols_src = k_list(getattr(args, "cols", None), "--cols")
    inputs = dict(inputs, **{k: v for k, v in (("rows_file", rows_src), ("cols_file", cols_src)) if v})
    m, na, nb, ca, cb, (la, lb) = similarity_matrix(df, args.value, rows_k, cols_k)
    dropped_cols = []
    if rows_k and not cols_k:     # a row subset: keep only the columns that relate to those rows
        v0 = np.nan_to_num(m.to_numpy(dtype=float), nan=0.0)
        best = set(np.argmax(v0, axis=1).tolist())
        keep = [j for j in range(v0.shape[1]) if j in best or v0[:, j].max() >= args.min_col_value]
        dropped_cols = [int(m.columns[j]) for j in range(v0.shape[1]) if j not in keep]
        if dropped_cols:
            log.info("--rows: %d column(s) below --min-col-value %g for every shown row dropped",
                     len(dropped_cols), args.min_col_value)
            m = m.iloc[:, keep]
    pal = Palette(args)            # --names LAYER:TSV relabels model A / model B by K
    for names, model in ((na, la), (nb, lb)):
        ov = pal.name_override(model)
        names.update({k: v for k, v in ov.items() if k in names})
    val = m.to_numpy(dtype=float)
    pairs = CM.hungarian(val)
    if args.order == "matched":
        ro, co = CM.heatmap_order(val, pairs)
    else:
        ro, co = list(range(val.shape[0])), list(range(val.shape[1]))
    rk, ck = [int(m.index[i]) for i in ro], [int(m.columns[j]) for j in co]
    v = val[np.ix_(ro, co)]
    rl = [_lab(args, k, na.get(k)) for k in rk]
    cl = [_lab(args, k, nb.get(k)) for k in ck]
    title = args.title if args.title is not None else f"{la} vs {lb}"
    fig, ax, rs, cs, (xs, yt) = _matrix_axes(0, len(rk), len(ck), args.cell_mm, rl, cl, title)
    finite = v[np.isfinite(v)]
    if args.value == "spatial_log2oe":
        vmax = args.vmax or max(1.0, float(np.percentile(np.abs(finite), 98)) if finite.size else 1.0)
        vmin, cmap, label = -vmax, P.cmap(P.DIV_CMAP), "spatial\nlog2(obs/exp)"
    else:
        neg = finite.size and finite.min() < 0
        vmax = args.vmax if args.vmax is not None else 1.0
        vmin = args.vmin if args.vmin is not None else (-vmax if neg else 0.0)
        cmap = P.cmap(P.DIV_CMAP if neg else P.SEQ_CMAP)
        label = {"similarity": f"{df['metric'].iloc[0] if 'metric' in df.columns else 'similarity'}",
                 "spatial_frac_of_a": "share of row factor\nmass (spatial)",
                 "spatial_frac_of_b": "share of column factor\nmass (spatial)"}[args.value]
    im = ax.imshow(np.ma.masked_invalid(v), cmap=cmap, vmin=vmin, vmax=vmax, aspect="auto",
                   extent=(0, len(ck), len(rk), 0), interpolation="none")
    boxes = similarity_boxes(val, pairs, args.value)
    if not args.no_box:
        from matplotlib.patches import Rectangle
        rpos, cpos = {r: i for i, r in enumerate(ro)}, {c: j for j, c in enumerate(co)}
        for i, j in boxes:
            if i in rpos and j in cpos:
                ax.add_patch(Rectangle((cpos[j], rpos[i]), 1, 1, fill=False, ec=P.INK, lw=0.5))
    if args.annot == "yes" or (args.annot == "auto" and v.size <= 200):
        for i in range(v.shape[0]):
            for j in range(v.shape[1]):
                if np.isfinite(v[i, j]) and abs(v[i, j]) >= 0.1:
                    rgba = cmap(im.norm(v[i, j]))
                    dark = 0.2126 * rgba[0] + 0.7152 * rgba[1] + 0.0722 * rgba[2] < 0.5
                    txt = f"{v[i, j]:.1f}" if args.value == "spatial_log2oe" else f"{100 * v[i, j]:.0f}"
                    ax.text(j + 0.5, i + 0.5, txt, ha="center", va="center", fontsize=plt_small() - 1,
                            color="white" if dark else P.INK)
    _label_axes(ax, rs, cs, rl, cl, [ca.get(k, P.colmod.MISSING_HEX) for k in rk],
                [cb.get(k, P.colmod.MISSING_HEX) for k in ck])
    rs.set_ylabel(la, labelpad=2)
    ax.set_xlabel(lb, labelpad=3)
    _colorbar(fig, im, xs, yt - 2, label, h=min(16.0, max(8.0, len(rk) * args.cell_mm * 0.6)))
    if title:
        P.fig_title(fig, title, [ax, rs, cs])
    args._similarity = {"model_a": str(la), "model_b": str(lb), "value": args.value, "rows": rk, "cols": ck,
                        "matched": [[int(m.index[i]), int(m.columns[j])] for i, j in pairs],
                        "dropped_cols": dropped_cols}
    return _finish(fig, prefix, args, inputs,
                   {"value": args.value, "order": args.order, "vmin": vmin, "vmax": vmax, "rows": rk, "cols": ck,
                    "matched": [[int(m.index[i]), int(m.columns[j])] for i, j in pairs],
                    "boxed": [[int(m.index[i]), int(m.columns[j])] for i, j in boxes],
                    "box_rule": "one-to-one match" if args.value == "similarity" else
                                ("best row per column" if args.value == "spatial_frac_of_b" else "best column per row")},
                   {"note": "descriptive similarity, no p-values", "dropped_cols": dropped_cols})


def run_similarity(args):
    args._written = []
    for p in args.inputs:
        if not Path(p).exists():
            raise UserFixableError(f"input not found: {p}")
    df = pd.concat([read_tsv(p) for p in args.inputs], ignore_index=True)
    need = SIMILARITY_COLUMNS
    miss = [c for c in need if c not in df.columns]
    if miss:
        raise UserFixableError(f"{args.inputs[0]}: not a compare-models table (missing {miss})")
    if len(args.inputs) > 1 and df.duplicated(["K_a", "K_b"]).any():
        raise UserFixableError("several compare-models tables with the same factor pairs: plot one at a time")
    if args.out:
        prefix = _out_prefix(args, "similarity", args.inputs[0])
    else:
        prefix = re.sub(r"(\.compare-models)?\.tsv(\.gz)?$", "", str(args.inputs[0])) + ".similarity"
    similarity_figure(df, prefix, args, {"tables": args.inputs})
    return _result(args, "similarity", **getattr(args, "_similarity", {}))


# ---------------------------------------------------------------- de (volcano / dot)

_rde = _lite.load("region_de", needs=("de_sides", "de_significant", "de_top_genes", "factor_order", "volcano_ymax",
                                      "label_positions"))
DE_SIDE_COLORS = ("#2166ac", "#b2182b")   # higher in A (beta < 0), higher in B (beta > 0); RdBu ends
DE_NS_COLOR = "#c8c8c8"


# What a volcano shows (the two sides, the significant rows, the genes named, the order of the factors, the top of
# the y axis and where the gene names go) is cartoagent-lite's (cartoagent_lite/region_de.py; ADR 0022).
de_sides = _rde.de_sides
de_significant = _rde.de_significant
de_top_genes = _rde.de_top_genes


def de_factor_order(d, sig, factors, max_factors):
    """Factors to plot: -k as given, else those with significant rows, most first, capped."""
    if factors:
        bad = [k for k in factors if k not in set(d["K"])]
        if bad:
            raise UserFixableError(f"factor(s) {bad} not in the DE table")
        return factors, []
    ks, rest = _rde.factor_order(d, sig, max_factors)
    if not ks:
        raise UserFixableError("no significant rows (fdr below --fdr and not low_n); pass -k to plot "
                               "factors anyway, or --fdr / --keep-low-n")
    return ks, rest


def _de_provenance_layer(path):
    """The layer recorded by `cartoagent de` for one tidy table: <out>.de.provenance.json (or
    <out>.provenance.json) found by dropping trailing `.<part>`s of <out>.<A>_vs_<B>[.da].tidy.tsv;
    a record whose outputs name other files is skipped. (layer, provenance path) or (None, None)."""
    p = Path(path)
    stem = re.sub(r"(\.tidy)?\.tsv(\.gz)?$", "", p.name)
    for _ in range(4):
        for kind in (".de", ""):
            prov = p.parent / f"{stem}{kind}.provenance.json"
            if not prov.is_file():
                continue
            try:
                rec = json.loads(prov.read_text())
            except (OSError, ValueError):
                continue
            outs = {Path(str(o)).name for o in rec.get("outputs") or []}
            if outs and p.name not in outs:
                continue
            for sect in ("inputs", "params"):
                lay = (rec.get(sect) or {}).get("layer")
                if isinstance(lay, str) and lay:
                    return lay, prov
        if "." not in stem:
            break
        stem = stem.rsplit(".", 1)[0]
    return None, None


def de_table_layers(df, inputs):
    """{layer: source} the DE table(s) were computed on: a `layer` (or `model`) column of the table, else
    the provenance JSON `cartoagent de` wrote next to each input. Empty when nothing says."""
    for col in ("layer", "model"):
        if col in df.columns:
            vals = [str(v) for v in dict.fromkeys(df[col].dropna()) if str(v)]
            if vals:
                return {v: f"table column '{col}'" for v in vals}
    out = {}
    for path in inputs:
        lay, prov = _de_provenance_layer(path)
        if lay:
            out.setdefault(lay, str(prov))
    return out


def de_layer(args, df, pal):
    """(layer, source) for factor names and colours: -l, else the DE table's own layer (column or
    provenance), else the -d Dataset's model. Several candidates, or a Dataset with several models and
    nothing else to go on: AmbiguousError (exit 3) with the choices. (None, None) without -d."""
    if args.layer:
        return args.layer, "--layer"
    found = de_table_layers(df, args.inputs)
    if len(found) > 1:
        raise AmbiguousError(f"the DE tables come from several layers ({', '.join(found)}): choose the one "
                             "whose names and colours to use with --layer", choices=list(found))
    if found:
        (lay, src), = found.items()
        log.info("factor names/colours from layer '%s' (%s)", lay, src)
        return lay, src
    ds = pal.dataset()
    if ds is None:
        return None, None
    if ds.model is not None:
        return ds.model, f"dataset {ds.name} model"
    choices = ds.layer_ids()
    raise AmbiguousError(f"{ds.name} has several models ({', '.join(choices)}) and the DE table does not say "
                         "which one it was computed on: choose it with --layer", choices=choices)


def run_de(args):
    _start(args)
    df = _read(args.inputs, "de")
    df["K"] = df["K"].astype(int)
    df["beta"] = df["beta"].astype(float)
    df["log10p"] = df["log10p"].astype(float)
    cons = list(dict.fromkeys(df["contrast"].astype(str)))
    if args.contrast:
        if args.contrast not in cons:
            raise UserFixableError(f"contrast '{args.contrast}' not in the table (have {cons})")
        cons = [args.contrast]
    elif len(cons) > 1:
        raise AmbiguousError(f"the DE table has several contrasts ({', '.join(cons)}): choose one with --contrast",
                             choices=cons)
    d = df[df["contrast"].astype(str) == cons[0]].reset_index(drop=True)
    sig = de_significant(d, args.fdr, args.keep_low_n)
    la, lb = de_sides(d)
    factors, dropped = de_factor_order(d, sig, _csv(args.factors, int), args.max_factors)
    if dropped:
        log.info("plotting %d of %d factors with significant genes (--max-factors %d); not shown: %s",
                 len(factors), len(factors) + len(dropped), args.max_factors, ",".join(map(str, dropped)))
    force = _csv(args.genes)
    pal = Palette(args)
    layer, layer_source = de_layer(args, d, pal)
    t = pal.table(layer or "de", factors, names=_kv(dict(zip(d.K, d.name))), single_fallback=layer is None)
    base = re.sub(r"\.(tidy|volcano|de-dot)$", "", _out_prefix(args, "de", args.inputs[0]).removesuffix(".de"))
    params = {"contrast": cons[0], "label_a": la, "label_b": lb, "fdr": args.fdr,
              "keep_low_n": args.keep_low_n, "factors": factors, "label_top": args.label_top, "genes": force,
              "direction": f"beta > 0 means higher in {lb}", "layer": layer, "layer_source": layer_source}
    notes = {"factors_not_shown": dropped, "n_significant": int(sig.sum()), "color_sources": pal.sources,
             "n_low_n": int(d["low_n"].astype(str).str.lower().eq("true").sum()) if "low_n" in d.columns else None}
    log.info("%s: %d of %d rows with fdr < %g%s; beta > 0 = higher in %s", cons[0], int(sig.sum()), len(d),
             args.fdr, "" if args.keep_low_n else " and not low_n", lb)
    if args.style in ("volcano", "both"):
        _volcano(d, sig, factors, t, la, lb, force, args, f"{base}.volcano", params, notes)
    if args.style in ("dot", "both"):
        _de_dot(d, sig, factors, t, la, lb, force, args, f"{base}.de-dot", params, notes)
    n_sig = {int(k): int(v) for k, v in d[sig].groupby("K").size().items()}
    return _result(args, "de", contrast=cons[0], label_a=la, label_b=lb, direction=params["direction"],
                   fdr=args.fdr, factors=[int(k) for k in factors], factors_not_shown=dropped,
                   n_significant=int(sig.sum()), n_significant_by_factor=n_sig, style=args.style,
                   layer=layer, layer_source=layer_source, color_sources=dict(pal.sources))


def _text_width_pt(s, size, weight="normal"):
    """Rendered width of a text in points at `size` pt and `weight` in the current font (no figure needed)."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextToPath
    return TextToPath().get_text_width_height_descent(s, FontProperties(size=size, weight=weight),
                                                      ismath=False)[0]


VOLCANO_TITLE_PAD = 2.0   # pt between a facet's frame and its title / count baseline
VOLCANO_COUNT_GAP = 3.0   # pt between the two counts
VOLCANO_TITLE_GAP = 6.0   # pt between the facet title and the counts on one line


def volcano_count_layout(titles, counts, panel_mm, size, title_size=None):
    """True when a facet title and its 'n=A n=B' counts do not fit on one line in `panel_mm`: the counts
    then go on a line of their own between the title and the frame (for every facet, so they align).
    The title is measured as drawn (`title_size`, default `size`, in the rcParams title weight)."""
    import matplotlib as mpl
    room = panel_mm * 72 / 25.4
    tsize, tweight = title_size or size, mpl.rcParams.get("axes.titleweight", "normal")
    for title, (na, nb) in zip(titles, counts):
        need = (_text_width_pt(title, tsize, tweight) + VOLCANO_TITLE_GAP + _text_width_pt(f"n={na}", size)
                + VOLCANO_COUNT_GAP + _text_width_pt(f"n={nb}", size))
        if need > room:
            return True
    return False


def _volcano(d, sig, factors, t, la, lb, force, args, prefix, params, notes):
    names = P.name_map(t)
    n = len(factors)
    ncol = args.ncol or min(4, n)
    nrow = -(-n // ncol)
    w = args.panel_mm
    h = w * 0.85
    gx, gy, left, bottom, top = 9.0, 11.0, 10.0, 8.0, 14.0
    # per-facet significant counts (higher in A, higher in B) go above the frame, next to the facet title
    # (or on their own line under it when they do not fit), never over the points and their labels
    fs = plt_small()
    titles = [_lab(args, k, names.get(k)) for k in factors]
    counts = []
    for k in factors:
        m = (d["K"] == k).to_numpy()
        xb, sk = d.loc[m, "beta"].to_numpy(), sig[m].to_numpy()
        counts.append((int((sk & (xb < 0)).sum()), int((sk & (xb > 0)).sum())))
    two_line = volcano_count_layout(titles, counts, w, fs - 0.5, title_size=fs)
    line_pt = 1.3 * fs
    if two_line:
        gy += line_pt * 25.4 / 72
        top += line_pt * 25.4 / 72
    fig = P.figure(left + ncol * w + (ncol - 1) * gx + 2, bottom + nrow * h + (nrow - 1) * gy + top)
    sel = d["K"].isin(factors)
    # --ymax, else the 99th percentile of significant rows x 1.1, unless the true maximum is close to it
    ymax = _rde.volcano_ymax(d, sel, sig, args.ymax)
    n_capped = 0
    top_genes = de_top_genes(d[sel], sig[sel], args.label_top, force)
    for i, k in enumerate(factors):
        r, c = divmod(i, ncol)
        ax = P.add_axes_mm(fig, left + c * (w + gx), bottom + (nrow - 1 - r) * (h + gy), w, h)
        m = (d["K"] == k).to_numpy()
        g, sg = d[m], sig[m].to_numpy()
        y = g["log10p"].to_numpy()
        capped = ~np.isfinite(y) | (y > ymax)
        capped &= ~np.isnan(y)
        n_capped += int(capped.sum())
        yc = np.where(capped, ymax, y)
        x = g["beta"].to_numpy()
        col = np.where(~sg, DE_NS_COLOR, np.where(x > 0, DE_SIDE_COLORS[1], DE_SIDE_COLORS[0]))
        order = np.argsort(sg, kind="mergesort")       # significant points on top
        for mk, sel_m in (("o", ~capped[order]), ("^", capped[order])):
            o = order[sel_m]
            ax.scatter(x[o], yc[o], s=np.where(sg[o], 5, 2.5), c=col[o], marker=mk, linewidths=0,
                       rasterized=len(o) > 2000)
        ax.axvline(0, color=P.MUTED, lw=0.4, ls=(0, (2, 2)), zorder=0)
        xm = float(np.nanmax(np.abs(x))) if len(x) else 1.0
        ax.set_xlim(-xm * 1.15, xm * 1.15)
        ax.set_ylim(0, ymax * 1.08)
        lab = set(top_genes.get(int(k), []))
        step = ymax * 1.08 / h * 2.4          # ~2.4 mm between stacked labels
        ty_max = ymax * 1.08 - step * 0.5     # a label's top stays inside the frame (counts sit above it)
        # top-down per side, names pushed down so they do not overlap; outward, except for points in the outer
        # half of the axis, whose name would run past the frame (lite's label_positions)
        for gene, xi, yi, tx, ty_, ha, ok in _rde.label_positions(x, yc, g["gene"].astype(str), sg, lab, xm, step,
                                                                  ty_max):
            ax.annotate(gene, (xi, yi), xytext=(tx, ty_), textcoords="data", ha=ha, va="center",
                        fontsize=plt_small() - 0.5, color=P.INK if ok else P.MUTED,
                        arrowprops=dict(arrowstyle="-", lw=0.3, color=P.MUTED, shrinkA=0, shrinkB=1.5))
        ax.set_title(titles[i], loc="left", pad=VOLCANO_TITLE_PAD + (line_pt if two_line else 0), fontsize=fs)
        if c == 0:
            ax.set_ylabel("-log10 p")
        if r == nrow - 1 or i + ncol >= n:
            ax.set_xlabel("beta")
        # right-aligned above the frame: 'n=<higher in A>  n=<higher in B>' in the side colours
        n_a, n_b = counts[i]
        dx = 0.0
        for cnt, colr in ((n_b, DE_SIDE_COLORS[1]), (n_a, DE_SIDE_COLORS[0])):
            s = f"n={cnt}"
            ax.annotate(s, (1.0, 1.0), xycoords="axes fraction", xytext=(-dx, VOLCANO_TITLE_PAD),
                        textcoords="offset points", ha="right", va="baseline", color=colr, fontsize=fs - 0.5,
                        annotation_clip=False, gid="de-count")
            dx += _text_width_pt(s, fs - 0.5) + VOLCANO_COUNT_GAP
    H = fig.get_size_inches()[1] / P.MM
    title = title_of(args, str(params["contrast"]))
    if title:
        fig.text(left / (fig.get_size_inches()[0] / P.MM), (H - 2.5) / H, title, ha="left", va="top",
                 fontweight="bold", fontsize=P.plt.rcParams["axes.titlesize"])
    thr = f"fdr < {args.fdr:g}" + ("" if args.keep_low_n else ", not low_n")
    P.place_legends(fig, [{"title": None, "marker": "o", "ncol": 3, "entries": [
        (f"higher in {la} ({thr})", DE_SIDE_COLORS[0]), (f"higher in {lb}", DE_SIDE_COLORS[1]),
        ("not significant", DE_NS_COLOR)]}], left, H - 7.0)
    if n_capped:
        log.info("volcano: %d point(s) above -log10 p %.1f (or infinite) drawn as triangles at the cap",
                 n_capped, ymax)
    _finish(fig, prefix, args, {"tables": args.inputs}, dict(params, ymax=ymax, style="volcano"),
            dict(notes, n_capped=n_capped, labeled=top_genes))


def _de_dot(d, sig, factors, t, la, lb, force, args, prefix, params, notes):
    sel = d["K"].isin(factors)
    top = de_top_genes(d[sel], sig[sel], args.label_top, force)
    genes, owner = [], {}
    for k in factors:
        for g in top.get(int(k), []):
            if g not in owner:
                owner[g] = int(k)
                genes.append(g)
    if not genes:
        raise UserFixableError("no significant genes to show in the dot plot; use -g, --fdr or --keep-low-n")
    dd = d[sel & d["gene"].isin(genes)]
    idx = pd.MultiIndex.from_frame(dd[["gene", "K"]].astype({"gene": str, "K": int}))
    beta = pd.Series(dd["beta"].to_numpy(), index=idx)
    lp = pd.Series(dd["log10p"].to_numpy(), index=idx)
    sg = pd.Series(sig[sel & d["gene"].isin(genes)].to_numpy(), index=idx)
    beta, lp, sg = (s[~s.index.duplicated()].unstack("K").reindex(index=genes, columns=factors)
                    for s in (beta, lp, sg))
    names = P.name_map(t)
    flab = [_lab(args, k, names.get(k)) for k in factors]
    fhex = P.colors_for(t, factors)
    row_hex = [P.color_for(t, owner[g]) for g in genes]
    title = title_of(args, str(params["contrast"]))
    nr, nc = len(genes), len(factors)
    fig, ax, rs, cs, (xs, yt) = _matrix_axes(0, nr, nc, args.cell_mm, genes, flab, title, side_w=40)
    b = beta.to_numpy(dtype=float)
    l = lp.to_numpy(dtype=float)
    s_ok = sg.fillna(False).to_numpy(dtype=bool)
    fin = l[np.isfinite(l)]
    lcap = float(np.percentile(fin, 98)) if fin.size else 1.0
    lcap = max(lcap, 1.0)
    vb = b[np.isfinite(b)]
    vmax = args.vmax or (max(0.5, float(np.percentile(np.abs(vb), 98))) if vb.size else 1.0)
    dmax = (args.cell_mm * 0.95 / 25.4 * 72) ** 2

    def to_s(v):
        return dmax * np.clip(np.nan_to_num(v, posinf=lcap) / lcap, 0.04, 1)

    yy, xx = np.mgrid[0:nr, 0:nc]
    ok = np.isfinite(b) & ~np.isnan(l)
    cmap = P.cmap(P.DIV_CMAP)
    im = ax.scatter(xx[ok] + 0.5, yy[ok] + 0.5, s=to_s(l[ok]), c=b[ok], cmap=cmap, vmin=-vmax, vmax=vmax,
                    edgecolors=np.where(s_ok[ok], P.INK, "none"), linewidths=0.35)
    ax.set_xlim(0, nc)
    ax.set_ylim(nr, 0)
    for i in range(nr):
        ax.axhline(i + 0.5, color="#eeeeee", lw=0.3, zorder=0)
    owners = [owner[g] for g in genes]
    for i in range(1, nr):
        if owners[i] != owners[i - 1]:
            ax.axhline(i, color=P.MUTED, lw=0.4)
    _label_axes(ax, rs, cs, genes, flab, row_hex, fhex)
    for sp in ax.spines.values():
        sp.set_visible(True)
        sp.set_linewidth(0.4)
        sp.set_color("#bbbbbb")
    _colorbar(fig, im, xs, yt - 2, f"beta (> 0: {lb})", h=14)
    lax = P.add_axes_mm(fig, xs + 15, yt - 3, 1, 1)
    lax.set_axis_off()
    vals = sorted({P.nice_length(lcap * f) for f in (0.1, 0.3, 1.0)} - {0})
    P.size_legend(lax, vals, lambda v: float(to_s(v)), fmt="{:g}", title="-log10 p\n(outline: significant)",
                  bbox_to_anchor=(0, 1))
    P.fig_title(fig, title, [ax, rs, cs])
    _finish(fig, prefix, args, {"tables": args.inputs},
            dict(params, style="dot", genes_shown=genes, vmax=vmax, log10p_cap=lcap), notes)


# ---------------------------------------------------------------- panel

SCALE_KEYS = ("um_per_px", "um_per_pixel", "scale")


def _bounds_of(d):
    b = d.get("bounds") or d.get("bbox")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        return [float(v) for v in b]
    if all(k in d for k in ("xmin", "ymin", "xmax", "ymax")):
        return [float(d[k]) for k in ("xmin", "ymin", "xmax", "ymax")]
    return None


def _scale_hits(obj, name, depth=0, out=None):
    """All (has_bounds, depth, info) for dicts that mention image `name` (a string value, or a
    list of strings, with that basename) and carry a µm/px key, directly or in `frame`/`params`."""
    out = [] if out is None else out
    if isinstance(obj, dict):
        vals = list(obj.values())
        named = any(isinstance(v, str) and Path(v).name == name for v in vals) or any(
            isinstance(v, list) and any(isinstance(x, str) and Path(x).name == name for x in v) for v in vals)
        if named:
            for src in (obj, obj.get("frame") or {}, obj.get("params") or {}):
                k = next((k for k in SCALE_KEYS if isinstance(src.get(k), (int, float))), None)
                if k:
                    b = _bounds_of(src) or _bounds_of(obj) or _bounds_of(obj.get("frame") or {})
                    ori = (obj.get("frame") or {}).get("orient") or obj.get("orient")
                    exp = src.get("expansion", (obj.get("frame") or {}).get("expansion"))
                    out.append((b is not None, depth, {"um_per_px": float(src[k]), "bounds": b,
                                                       "orient": ori if isinstance(ori, dict) else None,
                                                       "expansion": float(exp) if isinstance(exp, (int, float))
                                                       and exp > 0 else 1.0}))
                    break
        for v in vals:
            _scale_hits(v, name, depth + 1, out)
    elif isinstance(obj, list):
        for v in obj:
            _scale_hits(v, name, depth + 1, out)
    return out


def _scan(obj, name):
    """Best scale record for image `name` in a JSON document: with bounds first, then deepest."""
    hits = _scale_hits(obj, name)
    return max(hits, key=lambda h: (h[0], h[1]))[2] if hits else None


def _recorded_scale_bar(png):
    """The scale bar `cartoagent draw --scalebar` drew into an image, from the draw Record next to it (notes.images
    [{path, scalebar}]), for images whose sidecar does not note it (drawn by an earlier version); else None."""
    png = Path(png)
    for s in sorted(png.parent.glob("*.provenance.json"))[:200]:
        try:
            images = (json.loads(s.read_text()).get("notes") or {}).get("images") or []
        except (ValueError, AttributeError):
            continue
        for im in images if isinstance(images, list) else []:
            if isinstance(im, dict) and Path(str(im.get("path", ""))).name == png.name \
                    and isinstance(im.get("scalebar"), dict):
                return im["scalebar"]
    return None


def image_scale(png):
    """{um_per_px, bounds} for an image from a sidecar JSON (<png>.json, <stem>.json) or any
    *.provenance.json next to it that mentions the image with um_per_px/scale; else None."""
    png = Path(png)
    side = [Path(f"{png}.json"), png.with_suffix(".json")]
    for s in side:
        if s.exists():
            try:
                d = json.loads(s.read_text())
            except ValueError:
                continue
            for k in SCALE_KEYS:
                if isinstance(d.get(k), (int, float)):
                    ori = d.get("orient")
                    exp = d.get("expansion")   # draw: Expansion factor; um_per_px and bounds stay Catalog units
                    return {"um_per_px": float(d[k]), "bounds": _bounds_of(d), "source": str(s),
                            "scalebar": d.get("scalebar") if isinstance(d.get("scalebar"), dict)
                            else _recorded_scale_bar(png),
                            "orient": ori if isinstance(ori, dict) else None,
                            "expansion": float(exp) if isinstance(exp, (int, float)) and exp > 0 else 1.0}
    provs = sorted(png.parent.glob("*.provenance.json"), key=lambda p: (not png.name.startswith(
        p.name[:-len(".provenance.json")]), p.name))[:200]
    for s in provs:
        try:
            d = json.loads(s.read_text())
        except ValueError:
            continue
        hit = _scan(d, png.name)
        if hit:
            hit["source"] = str(s)
            return hit
    return None


def _file_order(path, layer):
    """K in the order they appear in a K/hex table (a `cartoagent draw` legend.tsv lists labels in draw order,
    e.g. the --channels order), restricted to `layer` when the table has a layer column; None when
    the file is not such a table."""
    t = read_tsv(path)
    if "K" not in t.columns:
        return None
    if "layer" in t.columns:
        t = t[t["layer"] == layer]
    return [int(k) for k in dict.fromkeys(t["K"])]


def _legend_members(path, layer, pal, args):
    """({K: [member K]} or None, grouped?) of a panel legend. A legend TSV with a `members` column (and an optional
    `background` column) is a groups legend and carries its members. With --groups, a legend whose names are all
    group names is a groups legend (`cartoagent draw --groups`): its members come from the groups file resolved
    against the layer's label names (from -d), or, without -d, from the rules that name a K (logged)."""
    t = read_tsv(path) if path else None
    if t is not None and "layer" in t.columns:
        t = t[t["layer"].astype(str) == str(layer)]
    if t is not None and "members" in t.columns and "K" in t.columns:
        return table_members(t.assign(layer=layer)).get(layer, {}), True
    gpath = getattr(args, "groups", None)
    if not gpath or t is None or "K" not in t.columns or "name" not in t.columns:
        return None, False
    groups = G.load_groups(gpath)
    known = set(groups.names) | {G.UNGROUPED, "unlabeled", "Unlabeled"}
    if not set(t["name"].astype(str)) <= known:
        return None, False
    by_group = None
    ds = pal.dataset()
    if ds is not None:
        from cartoagent import layers as L
        try:
            lay = L.resolve(ds, layer)
            names = {int(k): v for k, v in (lay.names or {}).items()}
            n = lay.n_labels or (max(names) + 1 if names else 0)
            by_group = G.members_by_group(groups, layer, {k: names.get(k, str(k)) for k in range(n)})
        except UserFixableError as e:
            log.warning("legend %s: cannot read the labels of '%s' from -d (%s); using the groups file's K rules",
                        path, layer, e)
    if by_group is None:
        by_group = {g: ([] if groups.is_background(g) else ks) for g, ks in G.explicit_members(groups, layer).items()}
        log.info("legend %s: members from the rules of %s that name a K (give -d to resolve rules by name)", path,
                 gpath)
    return {int(k): by_group.get(str(g), []) for k, g in zip(t["K"], t["name"]) if pd.notna(k)}, True


def _legend_spec(spec, pal, args, title=None):
    layer, path, ks = (spec.split(":") + [None, None])[:3]
    if path:
        pal.tables[layer] = P.read_colors(path, layer=layer)
        pal.sources[layer] = path
    ks = _csv(ks, int) or None
    members, grouped = _legend_members(path, layer, pal, args)
    # a legend of label groups (`cartoagent draw --groups`: K = group index, name = group) is not relabelled
    t = pal.table(layer, ks or [], relabel=not grouped)
    if ks is None:
        ks = (_file_order(path, layer) if path else None) or list(t["K"])
    # a `cartoagent draw genes` legend.tsv (layer 'genes', K = 0..n-1): gene names only, never 'K:name'
    entries = _entries(args, t, ks, members, mode="name" if layer == "genes" else None)
    ncol = getattr(args, "legend_ncol", None) or max(1, -(-len(entries) // 12))
    if getattr(args, "legend_no_title", False) or title == "":      # no heading line: asked for, or an empty title
        title = None
    elif title is None:
        title = layer
    return {"title": title, "entries": entries, "ncol": ncol, "ks": [int(k) for k in ks]}


def _merge_legends(specs, ncol, width_mm, title=None):
    """One legend from several: unique (label, colour) entries ordered by K. With `cartoagent draw --groups`
    legends the K is the group's index in the groups file, so the shared groups of all methods appear
    once, in the groups-file order. ncol None: as many columns as fit `width_mm` (~28 mm each)."""
    seen = {}
    for spec in specs:
        for k, e in zip(spec.get("ks") or range(len(spec["entries"])), spec["entries"]):
            seen.setdefault(tuple(e), k)
    entries = [e for e, _ in sorted(seen.items(), key=lambda kv: kv[1])]
    if not ncol:
        fit = max(1, int(width_mm // 28))
        ncol = -(-len(entries) // -(-len(entries) // fit))        # balanced rows
    return {"title": title, "entries": entries, "ncol": ncol}


PRINT_PT = {"label": 7.0, "letter": 13.0, "legend": 6.0, "scalebar": 6.0, "note": 6.0}   # --print-width-mm defaults
ABSENT_BG = "#ebebeb"                 # an --absent-note cell
ABSENT_INK = "#555555"
PRINT_MIN_DPI = 300                   # `figures check` floor; plot panel only warns
LETTER_PAD_MM = 1.0                   # letter to its panel (print layout)


def _panel_text_pt(args):
    """Point sizes of the panel's text: --text-pt over the print defaults (--print-width-mm) or the figure style."""
    rc = P.plt.rcParams
    if getattr(args, "print_width_mm", None):
        base = dict(PRINT_PT)
    else:
        base = {"label": float(rc["axes.titlesize"]), "letter": float(rc["axes.titlesize"]) + 1,
                "legend": float(rc["legend.fontsize"]), "scalebar": float(rc["xtick.labelsize"]),
                "note": float(rc["xtick.labelsize"])}
    if getattr(args, "strip_mm", None):
        base.update(PP.STRIP_PT)
    base["inside"] = PP.INSIDE_PT              # --legend-inside
    if getattr(args, "one_letter", False):     # tile titles under the strip; only then in the Record
        base["tile"] = PP.TILE_PT
    from cartoagent import figures as F
    pt = F.parse_text_pt(getattr(args, "text_pt", None), base)
    if not getattr(args, "legend_inside", None):      # recorded only when used: the Record of other calls is as before
        pt.pop("inside", None)
    if getattr(args, "scale_bar_pt", None) is not None:
        if args.scale_bar_pt <= 0:
            raise UserFixableError("--scale-bar-pt must be above 0")
        pt["scalebar"] = float(args.scale_bar_pt)
    return pt


def _absent_text(note, width_mm, size_pt):
    """The note wrapped to the cell width (approximate glyph width: half the size)."""
    import textwrap
    chars = max(4, int(width_mm / (size_pt * 25.4 / 72 * 0.5)))
    return "\n".join(textwrap.wrap(note, chars)) or note


def run_panel(args):
    # the print style (--print-width-mm) changes rcParams such as the mathtext family and svg.hashsalt; restore them
    # afterwards so later figures drawn in the same process do not inherit them
    with P.plt.rc_context():
        return _run_panel(args)


def _run_panel(args):
    _start(args)
    from PIL import Image
    from cartoagent import figures as F
    overlays = []                                 # --overlay: read and checked before anything is drawn
    if getattr(args, "overlay", None):
        from cartoagent import overlays as OV
        overlays = [OV.load(f) for f in args.overlay]
    overlay_keys = OV.key_entries(overlays) if overlays else []
    overlay_marks = any(lay["kind"] == "markers" for ov in overlays for lay in ov["layers"])
    overlay_rec, overlay_rows = [], []
    printing = getattr(args, "print_width_mm", None)
    if printing is not None and printing <= 0:
        raise UserFixableError("--print-width-mm must be > 0")
    absent_note = getattr(args, "absent_note", None)
    imgs = [Path(p) for p in args.images]
    absent = set()
    for i, p in enumerate(imgs):
        if str(p) == "-" or not p.exists():
            if absent_note is None:
                raise UserFixableError(f"image not found: {p} (give --absent-note TEXT to show a grey cell instead)")
            absent.add(i)
    if len(absent) == len(imgs):
        raise UserFixableError("every image is missing: nothing to place")
    strip = getattr(args, "strip_mm", None)
    if strip is not None and strip <= 0:
        raise UserFixableError("--strip-mm must be above 0")
    title_gap = getattr(args, "title_gap_mm", None)
    if title_gap is not None:
        if not 0 <= title_gap < float("inf"):      # also refuses nan and inf
            raise UserFixableError("--title-gap-mm must be 0 or above: it is the space in mm between the letter "
                                   "and the title")
        if not strip:
            raise UserFixableError("--title-gap-mm sets the space between the letter and the title in the strip "
                                   "above an image: give --strip-mm too (e.g. --strip-mm 7.53)")
    if strip and getattr(args, "trim", False):
        # --strip-mm promises the laid-out size, so that items made one by one line up; it has no blank border
        # at the left, right or bottom, and the strip above the image is part of the item
        log.warning("--trim is not applied with --strip-mm: the figure keeps its exact laid-out size, strip included")
        args.trim = False
    given = [args.titles] if isinstance(args.titles, str) else list(args.titles or [])
    one = getattr(args, "title", None)
    one_letter = bool(getattr(args, "one_letter", False))
    row_title = None                 # --one-letter: the title of the whole row, in the strip
    if one_letter:
        if not strip:
            raise UserFixableError("--one-letter puts one letter and one title in the strip above a row of tiles: "
                                   "give --strip-mm too (e.g. --strip-mm 7.53)")
        if args.ncol and args.ncol < len(imgs):
            raise UserFixableError("--one-letter is for one row of tiles: leave out --ncol (or give one item per "
                                   "row)")
        row_title, one = (PP.strip_title(one) if one is not None else ""), None
    if one is not None and (given or len(imgs) != 1):
        log.warning("--title is the title of a single image and is not used here: give --titles")
        one = None
    if one is not None:              # --title: the one image's title, commas kept
        titles = [one.strip()]
    elif len(given) > 1:             # --titles repeated: one title each, commas kept
        titles = [t.strip() for t in given]
    elif given:
        titles = _csv(given[0])
    else:                            # a strip without a title stays empty (same height)
        titles = [""] * len(imgs) if strip else _titles_from(imgs)
    if strip:
        titles = [PP.strip_title(t) for t in titles]
    if len(titles) != len(imgs):
        raise UserFixableError(f"--titles has {len(titles)} entries for {len(imgs)} images. A comma separates two "
                               "titles; when a title holds a comma, give --titles once per image instead")
    upp = _csv(args.um_per_px, float)
    if len(upp) not in (0, 1, len(imgs)):
        raise UserFixableError("--um-per-px needs one value or one per image")
    pt = _panel_text_pt(args)
    metas, arrays = [], []
    panel_orient = Orient.parse(args.orient, args.rotate_deg) if (getattr(args, "orient", None) or
                                                                  getattr(args, "rotate_deg", None)) else None
    for i, p in enumerate(imgs):
        if i in absent:
            metas.append({"path": str(p), "absent": True, "size": None, "expansion": 1.0})
            arrays.append(None)
            continue
        im = Image.open(p)
        meta = {"path": str(p), "size": list(im.size)}
        found = image_scale(p)
        if upp:
            meta["um_per_px"] = upp[0] if len(upp) == 1 else upp[i]
            meta["scale_source"] = "--um-per-px"
            meta["expansion"] = 1.0
            if found and found.get("bounds") and abs(found["um_per_px"] - meta["um_per_px"]) < 1e-6:
                meta["bounds"] = found["bounds"]
                meta["orient"] = found.get("orient")
                meta["expansion"] = found.get("expansion", 1.0)   # the sidecar's frame: its Expansion factor holds
        elif found:
            meta.update(um_per_px=found["um_per_px"], bounds=found.get("bounds"), scale_source=found["source"],
                        orient=found.get("orient"), expansion=found.get("expansion", 1.0))
        else:
            meta["expansion"] = 1.0
        if found and found.get("scalebar"):   # drawn into the image by `cartoagent draw --scalebar`
            meta["own_scale_bar"] = found["scalebar"]
        arr = np.asarray(im.convert("RGBA"))
        if panel_orient is not None and not panel_orient.identity:
            arr = _orient_in_panel(meta, arr, panel_orient)
        metas.append(meta)
        arrays.append(arr)
    for m in metas:
        if m.get("absent"):
            continue
        place = _placement(m)
        if m.get("um_per_px") is None:
            log.warning("%s: no um/px (no sidecar JSON; give --um-per-px): no scale bar", m["path"])
        elif place is not None:      # oriented: the µm extent is the oriented pixel grid
            m["extent_um"] = [m["size"][0] * m["um_per_px"], m["size"][1] * m["um_per_px"]]
        else:
            w, h = m["size"]
            b = m.get("bounds")
            m["extent_um"] = [b[2] - b[0], b[3] - b[1]] if b else [w * m["um_per_px"], h * m["um_per_px"]]
        if "extent_um" in m:   # extent_um is in Catalog units (the axes); sizes and the bar use tissue µm
            m["extent_tissue_um"] = [v / m["expansion"] for v in m["extent_um"]]
    if getattr(args, "same_scale", False):
        missing = [m["path"] for m in metas if "extent_um" not in m and not m.get("absent")]
        if missing:
            raise UserFixableError(f"--same-scale: no µm/px for {', '.join(missing)} (no sidecar JSON next to it); "
                                   "draw it with `cartoagent draw`, or give --um-per-px")
    names = {(m.get("orient") or {}).get("name", "raw") for m in metas if not m.get("absent")}
    if len(names) > 1:
        log.warning("panels have different orientations (%s): their µm axes do not line up", ", ".join(sorted(names)))
    n = len(imgs)
    ncol = args.ncol or n
    pw = args.panel_mm
    known = [m for m in metas if "extent_um" in m]
    # one mm per tissue µm for every panel with a known scale (the widest gets --panel-mm), so a single
    # scale bar holds for all of them, expansion assays included; panels without a scale get --panel-mm and
    # pixel aspect
    mm_per_um = pw / max(m["extent_tissue_um"][0] for m in known) if known else None
    exps = sorted({m["expansion"] for m in known})
    if len(exps) > 1:
        log.warning("panels have different Expansion factors (%s): all are drawn at one tissue-µm scale",
                    ", ".join(f"{e:g}x" for e in exps))
    for m in metas:
        if m.get("absent"):
            continue
        if "extent_um" in m:
            m["panel_mm"] = [m["extent_tissue_um"][0] * mm_per_um, m["extent_tissue_um"][1] * mm_per_um]
        else:
            m["panel_mm"] = [pw, pw * m["size"][1] / m["size"][0]]
    rows = [metas[k:k + ncol] for k in range(0, n, ncol)]
    shown = [m for m in metas if not m.get("absent")]
    for row in rows:             # an absent cell: as large as the first image of its row (else of the figure)
        ref = next((m for m in row if not m.get("absent")), shown[0])
        for m in row:
            if m.get("absent"):
                m["panel_mm"] = list(ref["panel_mm"])
    letters = None
    if strip:                    # the strip holds the letter: --letter L (or --letters) asks for one
        if getattr(args, "first_letter", None) or args.letters:
            letters = F.letters_from(getattr(args, "first_letter", None) or "A", 1 if one_letter else n)
            if one_letter:       # one panel: every tile carries the row's letter
                letters = letters * n
    elif args.letters:
        first = getattr(args, "first_letter", None) or ("A" if args.letters == "top" else "a")
        letters = F.letters_from(first, n)
    inset = _inset_meta(args, metas) if getattr(args, "inset", None) else None
    inside = _inside_specs(args, metas)
    inside_look = _inside_look(args, any(inside))
    shares = PP.read_shares(args.legend_shares) if getattr(args, "legend_shares", None) else None
    if shares and not any(inside):
        raise UserFixableError("--legend-shares adds shares to the lines of --legend-inside: give that too")
    sides = getattr(args, "connectors", None) == "sides"
    locator = None               # --overview-box with --connectors sides and no --overview: the images are locators
    if sides and not getattr(args, "overview", None):
        if not getattr(args, "overview_box", None):
            raise UserFixableError("--connectors sides needs the box to start from: --overview-box (the "
                                   "whole-section image is then the image itself) or --overview IMAGE")
        locator = overview_box(args.overview_box, metas)
    print_bar = any(getattr(args, a, None) is not None for a in ("scale_bar_where", "scale_bar_pt",
                                                                 "scale_bar_label"))
    extras = {"strips": [], "legend_inside": [], "scale_bars": [], "inset": None, "locators": [], "tile_titles": [],
              "scale_bar_moved": []}
    pal = Palette(args)
    gap = 2.0
    gut = 0.0                    # print layout, letters left: a gutter as wide as the widest letter before each panel
    if printing and args.letters == "left" and not strip:
        gut = max(F.text_mm(L, pt["letter"], weight="bold") for L in letters) + LETTER_PAD_MM
    if printing:                 # the widest row fills the print width; every size scales together
        fixed = [gap * (len(r) - 1) + gut * len(r) for r in rows]
        sums = [sum(m["panel_mm"][0] for m in r) for r in rows]
        f = min((printing - fx) / s for fx, s in zip(fixed, sums))
        if f <= 0:
            raise UserFixableError(f"--print-width-mm {printing:g}: no room for the panels between the gaps")
        for m in metas:
            m["panel_mm"] = [v * f for v in m["panel_mm"]]
        mm_per_um = mm_per_um * f if mm_per_um else None
        pw = pw * f
    cap = lambda size: size * 0.716 * 25.4 / 72            # noqa: E731 - cap height of a sans-serif face, mm
    band = PP.tile_band_mm(titles, pt["tile"]) if one_letter else 0.0   # the line of tile titles under the strip
    if strip:
        tgap = float(strip) + band
    elif args.letters == "top":
        tgap = max(cap(pt["letter"]), cap(pt["label"])) + LETTER_PAD_MM + 1.5
    else:
        tgap = max(5.0, pt["label"] * 25.4 / 72 * 1.2 + 1.5)
    row_h = [max(m["panel_mm"][1] for m in row) for row in rows]
    W = max(sum(m["panel_mm"][0] for m in row) + gap * (len(row) - 1) + gut * len(row) for row in rows)
    if printing:
        W = float(printing)
    H = sum(h + tgap for h in row_h)
    if getattr(args, "overview", None) and printing and getattr(args, "overview_mm", None) \
            and args.overview_mm > printing + 1e-6:
        raise UserFixableError(f"--overview-mm {args.overview_mm:g} is wider than --print-width-mm {printing:g}")
    ov = overview_meta(args, metas, W) if getattr(args, "overview", None) else None
    o_gap = 4.0                                   # mm between the overview and the first panel row's titles
    W_fig = max(W, ov["mm"][0]) if ov else W
    H_fig = H + (ov["mm"][1] + o_gap if ov else 0.0)
    fig = P.figure(W_fig, H_fig)
    if printing or strip:                         # one family for text and math; editable text in PDF and SVG
        P.plt.rcParams.update(F.print_rc(F.mpl_family(), font_size=args.font_size))
    family = P.plt.rcParams["font.sans-serif"][0]
    rois = []
    for r in args.roi:
        from cartoagent.roi import load_rois
        rois += load_rois(r, merge=False)         # drawn one by one: two features may share a name, or have none
    roi_colors, roi_label_colors, roi_names, roi_rec = _roi_styles(args, rois)
    # the panel's own bar goes on the last image that has a scale and no bar of its own (`cartoagent draw
    # --scalebar` notes its bar in the sidecar); a second bar over the first would be unreadable
    own = [m["path"] for m in metas if m.get("own_scale_bar")]
    free = lambda m: "extent_um" in m and not m.get("own_scale_bar")   # noqa: E731
    if args.scale_bar == 0:
        bars = set()
    elif getattr(args, "same_scale", False):                       # one bar per row
        bars = {max(ri * ncol + ci for ci, m in enumerate(row) if free(m))
                for ri, row in enumerate(rows) if any(free(m) for m in row)}
    else:
        bars = {max(i for i, m in enumerate(metas) if free(m))} if any(free(m) for m in metas) else set()
    if own and args.scale_bar != 0:
        log.info("%d image(s) already carry a scale bar drawn by `cartoagent draw --scalebar` (%s): no second bar "
                 "is drawn on them%s", len(own), ", ".join(Path(q).name for q in own),
                 "" if bars else "; the figure gets no other scale bar")
    sb_len, y_top = None, H
    if ov:
        oax = P.add_axes_mm(fig, 0.0, H_fig - ov["mm"][1], ov["mm"][0], ov["mm"][1])
        draw_overview(oax, ov, args, fontsize=pt["scalebar"])
    placed = []
    for ri, row in enumerate(rows):
        x = gut
        y_top -= tgap
        for ci, m in enumerate(row):
            i = ri * ncol + ci
            w, h = m["panel_mm"]
            ax = P.add_axes_mm(fig, x, y_top - h, w, h)
            placed.append({"letter": letters[i] if letters else None, "image": m["path"], "x_mm": round(x, 3),
                           "w_mm": round(w, 3), "h_mm": round(h, 3)})
            ax.set_xticks([])
            ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_visible(False)
            if strip and one_letter:              # one strip over the whole row, the tile titles under it
                if i == 0:
                    extras["strips"].append(dict(PP.draw_strip(fig, x, y_top + band, W - x, strip,
                                                               letters[0] if letters else None, row_title, pt,
                                                               W_fig, H_fig, family, title_gap_mm=title_gap),
                                                 images=[q["path"] for q in metas]))
                if band:
                    extras["tile_titles"].append(dict(PP.draw_tile_title(fig, x, y_top, w, titles[i], pt["tile"],
                                                                         W_fig, H_fig, family), image=m["path"]))
            elif strip:                           # letter at the strip's top left, title bottom-aligned
                extras["strips"].append(dict(PP.draw_strip(fig, x, y_top, w, strip, letters[i] if letters else None,
                                                           titles[i], pt, W_fig, H_fig, family,
                                                           title_gap_mm=title_gap), image=m["path"]))
            elif args.letters == "top":           # letter above the panel, title beside it, on one baseline
                yb = (y_top + LETTER_PAD_MM) / H_fig
                fig.text(x / W_fig, yb, letters[i], ha="left", va="baseline", fontweight="bold",
                         fontsize=pt["letter"])
                lw_mm = F.text_mm(letters[i], pt["letter"], weight="bold", family=family)
                if titles[i]:
                    fig.text((x + lw_mm + 1.2) / W_fig, yb, titles[i], ha="left", va="baseline",
                             fontsize=pt["label"])
            else:
                ax.set_title(titles[i], loc="left", fontweight="normal", pad=2, fontsize=pt["label"])
                if letters:
                    if printing:                  # in the gutter, cap top level with the title's top
                        ax.text(-LETTER_PAD_MM / w, 1.0, letters[i], transform=ax.transAxes, ha="right",
                                va="bottom", fontweight="bold", fontsize=pt["letter"])
                    else:
                        ax.text(-0.01, 1.0, letters[i], transform=ax.transAxes, ha="right", va="bottom",
                                fontweight="bold", fontsize=pt["letter"])
            x += w + gap + gut
            if m.get("absent"):                   # a grey cell with the note, no image, ROI or scale bar
                ax.set_facecolor(ABSENT_BG)
                ax.set_xlim(0, 1)
                ax.set_ylim(0, 1)
                ax.text(0.5, 0.5, _absent_text(absent_note, w, pt["note"]), transform=ax.transAxes, ha="center",
                        va="center", color=ABSENT_INK, fontsize=pt["note"], linespacing=1.1)
                continue
            ax.set_facecolor(args.background)
            arr = arrays[i]
            b = m.get("bounds")
            place = _placement(m)
            if place is not None:            # oriented image: display units = output pixels x um/px
                extent = (0, m["extent_um"][0], m["extent_um"][1], 0)
            elif b:
                extent = (b[0], b[2], b[3], b[1])     # row 0 = ymin at the top (punkst draw convention)
            elif "extent_um" in m:
                extent = (0, m["extent_um"][0], m["extent_um"][1], 0)
            else:
                extent = (0, m["size"][0], m["size"][1], 0)
            smooth = arr.shape[1] > 2 * w / 25.4 * args.dpi   # downsampled: antialias, else crisp pixels
            ax.imshow(arr, extent=extent, interpolation="antialiased" if smooth else "nearest")
            ax.set_xlim(extent[0], extent[1])
            ax.set_ylim(extent[2], extent[3])
            ax.set_aspect("auto")
            m["print_dpi"] = round(m["size"][0] / (w / 25.4), 1)
            if printing and m["print_dpi"] < PRINT_MIN_DPI:
                log.warning("%s is %.0f dpi at %.1f mm wide (< %d): draw it at a finer --scale", m["path"],
                            m["print_dpi"], w, PRINT_MIN_DPI)
            if rois and b:
                for roi, roi_color in zip(rois, roi_colors):
                    for poly in getattr(roi.geom, "geoms", [roi.geom]):
                        xy = poly.exterior.xy
                        if place is not None:
                            u, v = place.to_px(*xy)
                            xy = (u * place.scale, v * place.scale)
                        ax.plot(*xy, color=roi_color, lw=0.6,
                                ls="-" if getattr(args, "roi_style", "dashed") == "solid" else (0, (3, 2)))
            elif rois:
                log.warning("%s: ROI outline needs image bounds in um (sidecar/provenance); not drawn", imgs[i])
            cv = PP.Canvas(ax, w, h, family)
            space = []                            # the map's empty space, read once when something needs it

            def empty(arr=arr, w=w, space=space):
                if not space:
                    space.append(PP.FreeSpace(PP.drawn_mask(arr, args.background), w))
                return space[0]
            if locator is not None:
                _draw_locator(cv, m, locator, extras)
            if inset is not None and inset["panel"] == i:
                extras["inset"] = _draw_inset(fig, ax, cv, m, inset, args, pt, empty())
            if inside[i]:
                extras["legend_inside"].append(_draw_inside(cv, empty(), m, inside[i], shares, pal, args, pt,
                                                            inside_look, **({"more": overlay_keys} if overlay_keys
                                                                            else {})))
            # a legend at a fixed place: a scale bar that would lie on it goes to another corner
            fixed_key = bool(inside[i]) and inside_look is not None and inside_look["where"] != "auto"
            if i in bars and print_bar:
                from cartoagent.commands.draw import expansion_note
                ref = max(k["extent_tissue_um"][0] for k in (
                    [k for k in row if "extent_um" in k] if getattr(args, "same_scale", False) else known))
                note = expansion_note(m["expansion"]) or ("expansion-corrected" if any(e != 1 for e in exps) else "")
                sb_len = args.scale_bar or P.nice_length(ref * 0.25)
                where = args.scale_bar_where or "lower-right"
                extras["scale_bars"].append(dict(PP.print_scale_bar(
                    cv, sb_len, m["extent_tissue_um"][0] / w, pt["scalebar"], where=where,
                    label=args.scale_bar_label, color=args.scale_bar_color, suffix=note or None,
                    fs=empty() if (where == "black-space" or space or roi_names or overlay_marks) else None,
                    move=fixed_key),
                    image=m["path"]))
            elif i in bars:
                from cartoagent.commands.draw import expansion_note
                # the bar length fits the widest panel of the figure, or of its row with --same-scale (one bar per
                # row, so a row of small panels gets a shorter bar)
                ref = max(k["extent_tissue_um"][0] for k in (
                    [k for k in row if "extent_um" in k] if getattr(args, "same_scale", False) else known))
                note = expansion_note(m["expansion"]) or ("expansion-corrected" if any(e != 1 for e in exps) else "")
                sb_um = args.scale_bar or P.nice_length(ref * 0.25)
                bar_at = _thin_bar_corner(empty(), m, w, h, sb_um, pt["scalebar"], note or None) if fixed_key \
                    else "lower-right"
                if bar_at != "lower-right":
                    extras["scale_bar_moved"].append({"image": m["path"], "from": "lower-right", "to": bar_at})
                sb_len = P.scale_bar(ax, sb_um, units_per_um=m["expansion"],
                                     color=args.scale_bar_color, label_suffix=note or None, fontsize=pt["scalebar"],
                                     **({"loc": bar_at.replace("-", " ")} if bar_at != "lower-right" else {}))
                if roi_names or overlay_marks:    # the names and marker texts keep clear of this bar too
                    empty().take(*_thin_bar_box(m, w, h, sb_len, pt["scalebar"], note or None, bar_at))
            if overlays and b:                    # after the inset, the legend and the scale bar
                recs, rows_ = OV.draw(ax, cv, overlays, m, place, empty() if (overlay_marks or roi_names) else None)
                overlay_rec.append({"image": m["path"], "layers": recs})
                overlay_rows += rows_
            elif overlays:
                log.warning("%s: --overlay needs image bounds in um (sidecar/provenance); not drawn", imgs[i])
            if roi_names and rois and b:          # last: after the inset, the legend and the scale bar
                drawn_lines = []                  # the inset's field box, a locator box and its connectors
                if inset is not None and inset["panel"] == i and extras["inset"]:
                    q = extras["inset"]["box_mm"]
                    drawn_lines.append(q + q[:1])
                for loc in extras["locators"]:
                    if loc["image"] == m["path"]:
                        drawn_lines += [loc["box_mm"] + loc["box_mm"][:1]] + loc["connectors_mm"]
                roi_rec["labels"]["images"].append(_draw_roi_labels(
                    cv, empty(), m, place, rois, roi_label_colors, roi_rec["labels"]["pt"], drawn_lines))
        y_top -= row_h[ri]
    if ov and sides:              # to the overview's own left and right edges
        ocv = PP.Canvas(oax, ov["mm"][0], ov["mm"][1], family)
        ov["connectors_mm"] = PP.side_connectors(ocv, PP.to_panel_mm(ov["box_px"], ov["size"], *ov["mm"]))
        ov["connectors_style"] = "sides"
    elif ov and args.connectors != "none":
        row0_w = sum(m["panel_mm"][0] for m in rows[0]) + gap * (len(rows[0]) - 1) + gut * len(rows[0])
        overview_connectors(fig, oax, ov, H - 0.5, row0_w, W_fig, H_fig)
    specs = [_legend_spec(s, pal, args, args.legend_title[i] if i < len(args.legend_title) else None)
             for i, s in enumerate(args.legend)]
    if specs and args.legend_merge:
        merged_title = args.legend_title[0] if args.legend_title and not args.legend_no_title else None
        specs = [_merge_legends(specs, args.legend_ncol, W, merged_title or None)]
    legend_gap, legend_pad = getattr(args, "legend_gap_mm", None), getattr(args, "legend_pad_mm", None)
    for flag, value in (("--legend-gap-mm", legend_gap), ("--legend-pad-mm", legend_pad)):
        if value is not None and not 0 <= value < float("inf"):      # also refuses nan and inf
            raise UserFixableError(f"{flag} must be 0 or above: it is a space in mm")
    if specs:
        look = {"legend.fontsize": pt["legend"], "legend.title_fontsize": pt["legend"]}
        if legend_pad is not None:       # matplotlib counts this space in units of the text size
            look["legend.labelspacing"] = legend_pad / (pt["legend"] * 25.4 / 72)
        with P.plt.rc_context(look):
            P.place_legends(fig, specs, 0, -(1.5 if legend_gap is None else legend_gap), max_width=W_fig)
    elif legend_gap is not None or legend_pad is not None or getattr(args, "legend_no_title", False):
        log.warning("--legend-gap-mm, --legend-pad-mm and --legend-no-title act on the --legend legends below the "
                    "images: no --legend is given")
    prefix = _out_prefix(args, "panel", args.images[0]) if args.out else \
        re.sub(r"\.png$", "", str(imgs[0])).rsplit(".", 1)[0] + ".panel"
    ov_out = _overview_record(ov) if ov else None
    size = {}
    saver = _panel_saver(args, W_fig, H_fig, size, below=bool(specs))
    font = F.font_record(family)
    if not font["arial"]:
        log.info("figure text in %s (Arial is not installed)", family)
    extras = {k: v for k, v in extras.items() if v}
    if strip:
        extras["strip_mm"] = float(strip)
    if title_gap is not None:    # recorded only when given: the Record of other calls is as before
        extras["title_gap_mm"] = float(title_gap)
    if legend_gap is not None:
        extras["legend_gap_mm"] = float(legend_gap)
    if legend_pad is not None:
        extras["legend_pad_mm"] = float(legend_pad)
    if getattr(args, "legend_no_title", False):
        extras["legend_no_title"] = True
    elif specs and "" in args.legend_title:      # an empty --legend-title: which legends have no heading
        extras["legend_no_title"] = [i for i, s in enumerate(args.legend_title) if s == ""]
    if one_letter:               # recorded only when used: the Record of other calls is as before
        extras["one_letter"] = True
        if "tile_titles" in extras:
            extras["tile_titles"] = {"band_mm": band, "pt": pt["tile"], "tiles": extras["tile_titles"]}
    if getattr(args, "roi_style", "dashed") != "dashed":
        extras["roi_style"] = args.roi_style
    if roi_rec:                  # --roi-labels / --roi-colors / --roi-highlight: where each name went, the colours
        extras["roi"] = roi_rec
    if overlays:                 # --overlay: the layers as read, what each drew per image, and the table of marks
        if overlay_keys and not any(inside):
            log.info("--overlay: the `key:` lines are not shown: they go into the legend inside the map, and no "
                     "--legend-inside is given")
        extras["overlays"] = {"layers": OV.layer_params(overlays), "images": overlay_rec,
                              "table": f"{prefix}.overlays.tsv"}
        panel_save = saver

        def saver(fig, prefix):                   # the table is one of the outputs of the Record
            return panel_save(fig, prefix) + [OV.write_table(f"{prefix}.overlays.tsv", overlay_rows)]
    _finish(fig, prefix, args, {"images": [str(p) for p in imgs], "rois": args.roi,
                                "overview": args.overview if ov else None,
                                **({"inset": args.inset} if inset else {}),
                                **({"overlays": OV.record_inputs(overlays)} if overlays else {}),
                                **({"legend_shares": shares[2]} if shares else {})},
            {"titles": titles, "ncol": ncol, "panel_mm": pw, "scale_bar_um": sb_len, "mm_per_um": mm_per_um,
             "images_with_own_scale_bar": own,
             "same_scale": bool(getattr(args, "same_scale", False)),
             "scale_units": "tissue µm (Catalog units / Expansion factor)" if any(e != 1 for e in exps) else "µm",
             "legends": args.legend, "pdf_images": "native resolution (overview: at most 600 dpi of its width)",
             "print_width_mm": printing, "text_pt": pt, "letters": args.letters, "absent_note": absent_note,
             "font": font, "size_mm": size, **extras},
            {"images": metas, "color_sources": pal.sources, "overview": ov_out, "panels": placed},
            native_pdf_images=True, saver=saver)   # maps keep every pixel in the PDF; only the PNG preview is at --dpi
    return _result(args, "panel", titles=titles, ncol=ncol, scale_bar_um=sb_len, mm_per_um=mm_per_um,
                   images_with_own_scale_bar=own,
                   same_scale=bool(getattr(args, "same_scale", False)), overview=ov_out,
                   print_width_mm=printing, size_mm=size.get("size_mm"), text_pt=pt, font=font,
                   letters=[{"letter": q["letter"], "image": q["image"]} for q in placed] if letters else None,
                   **extras,
                   images=[{"path": m["path"], "um_per_px": m.get("um_per_px"), "scale_source": m.get("scale_source"),
                            "expansion": m.get("expansion", 1.0), "extent_um": m.get("extent_um"),
                            "absent": bool(m.get("absent")), "print_dpi": m.get("print_dpi"),
                            "panel_mm": [round(v, 3) for v in m["panel_mm"]]} for m in metas])


def _panel_saver(args, W_mm, H_mm, size, below=False):
    """Saver for _finish: the same bytes on every run (figures.save_exact), .svg with --svg. With --print-width-mm
    the page is exactly that wide (text past either edge is warned about and cut) and as tall as its content;
    with --strip-mm it is exactly the laid-out size (strip and image; `below`: plus the legends under it), so
    that items made one by one have the same size; else a tight box. Fills `size` with the written size in mm."""
    from matplotlib.transforms import Bbox
    from cartoagent import figures as F
    printing = getattr(args, "print_width_mm", None)
    formats = ("pdf", "png") + (("svg",) if getattr(args, "svg", False) else ())

    def save(fig, prefix):
        fig.canvas.draw()
        tb = fig.get_tightbbox(fig.canvas.get_renderer())
        if getattr(args, "strip_mm", None):
            Wi, Hi = W_mm / 25.4, H_mm / 25.4
            over = max(0.0, -tb.x0, tb.x1 - Wi) * 25.4
            if over > 0.3:
                log.warning("something runs %.1f mm past the %.1f mm wide figure and is cut: shorten the titles "
                            "or the legend", over, W_mm)
            box = Bbox([[0.0, min(tb.y0, 0.0) if below else 0.0], [Wi, Hi]])
        elif printing:
            Wi, Hi, pad = W_mm / 25.4, H_mm / 25.4, 0.3 / 25.4
            over = max(0.0, -tb.x0, tb.x1 - Wi) * 25.4
            if over > 0.05:
                log.warning("text runs %.1f mm past the %g mm print width and is cut: shorten the titles or legend",
                            over, printing)
            box = Bbox([[0.0, min(tb.y0, 0.0) - pad], [Wi, max(tb.y1, Hi) + pad]])
        else:
            box = tb.padded(0.02)
        size["size_mm"] = [round(box.width * 25.4, 2), round(box.height * 25.4, 2)]
        paths = F.save_exact(fig, prefix, dpi=args.dpi, formats=formats, bbox_inches=box,
                             native_pdf_images=True)
        if T.active():                       # --trim: the size written, not the laid-out box
            size["size_mm"] = list(T.active().report["size_mm"])
        return paths
    return save


# ---------------------------------------------------------------- panel --overview
# Ported from miniagent results/fig1/script/make_display_items.py fig_maps (the Fig. 1e layout: whole-section
# overview, white box around the field, dashed zoom lines to the outer top corners of the panel row). The overview
# now comes from a `cartoagent draw` image with a sidecar (the Catalog's raster PMTiles or the molecule density),
# not a local GDAL TIFF, and the box is placed through the overview's µm -> pixel map (oriented images too).

OVERVIEW_MAX_DPI = 600       # the overview is embedded at most at this resolution of its printed width


def overview_box(spec, metas):
    """(xmin, ymin, xmax, ymax) µm of the field to mark: --overview-box (a GeoJSON file: the union of its ROIs'
    bounds; or 'xmin,ymin,xmax,ymax'), else the union of the panels' sidecar bounds."""
    if spec:
        if Path(spec).exists():
            from cartoagent.roi import bounds as roi_bounds, load_rois
            bs = [roi_bounds(r) for r in load_rois(spec)]
            if not bs:
                raise UserFixableError(f"--overview-box {spec}: no ROI in the file")
        else:
            from cartoagent.roi import parse_bbox
            bs = [parse_bbox(spec)]
    else:
        bs = [m["bounds"] for m in metas if m.get("bounds")]
        if not bs:
            raise UserFixableError("--overview: no panel has µm bounds (sidecar JSON of `cartoagent draw`); give "
                                   "--overview-box ROI.geojson or XMIN,YMIN,XMAX,YMAX")
    return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))


def overview_box_px(box, meta):
    """The four corners of a µm box as continuous pixel coordinates (u, v) of the overview image: its recorded
    µm -> pixel map (oriented images), else (x - xmin) / µm per px, (y - ymin) / µm per px (raw, row 0 = ymin).
    Order: (xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)."""
    xs = [box[0], box[2], box[2], box[0]]
    ys = [box[1], box[1], box[3], box[3]]
    place = _placement(meta)
    if place is not None:
        u, v = place.to_px(xs, ys)
    else:
        b, s = meta["bounds"], float(meta["um_per_px"])
        u, v = (np.asarray(xs) - b[0]) / s, (np.asarray(ys) - b[1]) / s
    return [[float(a), float(c)] for a, c in zip(u, v)]


def overview_meta(args, metas, row_w):
    """Overview image, its scale and the box in its pixels. Exit 4 when it has no sidecar with µm bounds."""
    from PIL import Image
    p = Path(args.overview)
    if not p.exists():
        raise UserFixableError(f"overview image not found: {p}")
    found = image_scale(p)
    if not found or not found.get("bounds"):
        raise UserFixableError(f"--overview {p}: no sidecar JSON with µm bounds next to it; draw the overview with "
                               "`cartoagent draw raster --raster dapi` (or `draw molecules --density`) over the whole "
                               "Sample so it carries one")
    im = Image.open(p)
    meta = {"path": str(p), "size": list(im.size), "um_per_px": found["um_per_px"], "bounds": found["bounds"],
            "orient": found.get("orient"), "expansion": found.get("expansion", 1.0), "scale_source": found["source"]}
    names = {(m.get("orient") or {}).get("name", "raw") for m in metas if m.get("bounds")}
    o_name = (meta.get("orient") or {}).get("name", "raw")
    if names and names != {o_name}:
        log.warning("overview orientation %s differs from the panels' (%s): the box is placed correctly but the "
                    "panels are turned differently", o_name, ", ".join(sorted(names)))
    box = overview_box(getattr(args, "overview_box", None), metas)
    corners = overview_box_px(box, meta)
    w, h = meta["size"]
    us, vs = [c[0] for c in corners], [c[1] for c in corners]
    if max(us) < 0 or min(us) > w or max(vs) < 0 or min(vs) > h:
        raise UserFixableError(f"--overview: the box {[round(v, 1) for v in box]} µm lies outside the overview "
                               f"{meta['bounds']} µm; is it the same Sample?")
    if min(us) < 0 or max(us) > w or min(vs) < 0 or max(vs) > h:
        log.warning("--overview: the box %s µm reaches beyond the overview image", [round(v, 1) for v in box])
    ow = float(args.overview_mm) if getattr(args, "overview_mm", None) else float(row_w)
    arr = np.asarray(im.convert("RGBA"))
    max_px = int(ow / 25.4 * OVERVIEW_MAX_DPI)
    shown = arr
    if w > max_px:                       # embed at <= 600 dpi of its printed width; extent stays in source px
        shown = np.asarray(Image.fromarray(arr).resize((max_px, max(1, round(h * max_px / w))), Image.LANCZOS))
    s = float(meta["um_per_px"])
    return dict(meta, box_um=[float(v) for v in box], box_px=corners, mm=[ow, ow * h / w], array=shown,
                extent=(0.0, w * s, h * s, 0.0), embedded_px=[shown.shape[1], shown.shape[0]])


def draw_overview(ax, ov, args, fontsize=None):
    """The overview image (display units = its pixels x µm/px), the white box and its own scale bar (label at
    `fontsize` pt, default the style's)."""
    from matplotlib.patches import Polygon
    ax.imshow(ov["array"], extent=ov["extent"], interpolation="antialiased")
    ax.set_xlim(ov["extent"][0], ov["extent"][1])
    ax.set_ylim(ov["extent"][2], ov["extent"][3])
    ax.set_aspect("auto")
    ax.set_axis_off()
    s = float(ov["um_per_px"])
    xy = [[u * s, v * s] for u, v in ov["box_px"]]
    ax.add_patch(Polygon(xy, closed=True, fill=False, ec="white", lw=0.9, zorder=5))
    ov["scale_bar_um"] = None
    if args.overview_scale_bar != 0:
        ov["scale_bar_um"] = P.scale_bar(ax, args.overview_scale_bar or None, units_per_um=ov["expansion"],
                                         loc="lower left", color=args.scale_bar_color, frac=0.2,
                                         fontsize=fontsize)


def overview_connectors(fig, oax, ov, row_top_mm, row_w_mm, W, H):
    """Dashed grey lines from the box's two lowest corners (as displayed) to the outer top corners of the first
    panel row (above its titles)."""
    from matplotlib.lines import Line2D
    s = float(ov["um_per_px"])
    low = sorted(([u * s, v * s] for u, v in ov["box_px"]), key=lambda c: -c[1])[:2]
    left, right = sorted(low, key=lambda c: c[0])
    to_fig = fig.transFigure.inverted()
    ov["connectors_mm"] = []
    for corner, x_mm in ((left, 0.0), (right, row_w_mm)):
        p0 = to_fig.transform(oax.transData.transform(corner))
        p1 = (x_mm / W, row_top_mm / H)
        fig.add_artist(Line2D([p0[0], p1[0]], [p0[1], p1[1]], transform=fig.transFigure, color="#888888",
                              lw=0.5, ls=(0, (2, 2))))
        ov["connectors_mm"].append([[round(p0[0] * W, 3), round(p0[1] * H, 3)], [round(x_mm, 3), round(row_top_mm, 3)]])


def _overview_record(ov):
    rec = {k: ov.get(k) for k in ("path", "size", "um_per_px", "bounds", "scale_source", "box_um", "box_px",
                                  "mm", "embedded_px", "scale_bar_um", "connectors_mm")}
    if ov.get("connectors_style"):               # 'sides': connectors_mm are mm from the overview's top left
        rec["connectors_style"] = ov["connectors_style"]
    return rec


# ---------------------------------------------------------------- panel: print additions (cartoagent/panel_print.py)

def _has_frame(meta):
    return _placement(meta) is not None or (meta.get("bounds") and meta.get("um_per_px") is not None)


def _inset_meta(args, metas):
    """The --inset image, its scale and the index of the image it belongs to (the first whose µm bounds hold the
    inset's). Exit 4 without sidecars."""
    from PIL import Image
    p = Path(args.inset)
    if not p.exists():
        raise UserFixableError(f"inset image not found: {p}")
    found = image_scale(p)
    if not found or not found.get("bounds"):
        raise UserFixableError(f"--inset {p}: no sidecar JSON with µm bounds next to it; draw the inset with "
                               "`cartoagent draw` (a small --bbox of the same Sample) so it carries one")
    b = found["bounds"]
    tol = 1e-6 + float(found["um_per_px"])
    hold = [i for i, m in enumerate(metas) if not m.get("absent") and m.get("bounds") and _has_frame(m)
            and m["bounds"][0] - tol <= b[0] and m["bounds"][1] - tol <= b[1]
            and b[2] <= m["bounds"][2] + tol and b[3] <= m["bounds"][3] + tol]
    if not hold:
        raise UserFixableError(f"--inset {p} shows {[round(v, 1) for v in b]} µm, which lies in none of the "
                               "images (their µm bounds come from the `cartoagent draw` sidecars); is it the same "
                               "Sample?")
    im = Image.open(p)
    names = {(metas[hold[0]].get("orient") or {}).get("name", "raw"), (found.get("orient") or {}).get("name", "raw")}
    if len(names) > 1:
        log.warning("the inset and its image are oriented differently (%s): the box is placed correctly but the "
                    "inset is turned", ", ".join(sorted(names)))
    return {"path": str(p), "size": list(im.size), "um_per_px": float(found["um_per_px"]), "bounds": b,
            "expansion": found.get("expansion", 1.0), "array": np.asarray(im.convert("RGBA")), "panel": hold[0]}


def _draw_inset(fig, ax, cv, m, inset, args, pt, fs):
    """The inset's box on the map (solid white 0.6 pt, from the two sidecars), the inset in its corner (white
    0.8 pt border) and its own scale bar. Returns the record."""
    corners = PP.to_panel_mm(overview_box_px(inset["bounds"], m), m["size"], cv.w, cv.h)
    PP.frame_box(cv, corners, lw=0.6)
    iw_px, ih_px = inset["size"]
    rect = PP.inset_rect(args.inset_pos, args.inset_frac, ih_px / iw_px, cv.w, cv.h)
    _, icv = PP.draw_inset(fig, ax, cv, inset["array"], rect, dpi=args.dpi, background=args.background)
    fs.take(*rect, margin=0.0)
    rec = {"image": inset["path"], "on": m["path"], "pos": args.inset_pos, "frac": args.inset_frac,
           "rect_mm": [round(v, 3) for v in rect], "box_um": [float(v) for v in inset["bounds"]],
           "box_mm": [[round(x, 3), round(y, 3)] for x, y in corners], "scale_bar": None}
    if getattr(args, "inset_scale_bar", None):
        tissue_um = iw_px * inset["um_per_px"] / inset["expansion"]
        rec["scale_bar"] = PP.print_scale_bar(icv, args.inset_scale_bar, tissue_um / rect[2], pt["scalebar"],
                                              where="lower-right", color=args.scale_bar_color)
    return rec


def _inside_specs(args, metas):
    """Per image: (layer, colour table or None, [K]) of its --legend-inside, or None. One spec serves every
    image; several are taken in image order ('-' for none)."""
    specs = list(getattr(args, "legend_inside", None) or [])
    if not specs:
        return [None] * len(metas)
    if len(specs) == 1:
        specs = specs * len(metas)
    elif len(specs) != len(metas):
        raise UserFixableError(f"--legend-inside is given {len(specs)} times for {len(metas)} images: give it "
                               "once (for every image) or once per image, with '-' for an image without one")
    return [None if (s.strip() in ("", "-") or m.get("absent")) else PP.parse_legend_inside(s)
            for s, m in zip(specs, metas)]


INSIDE_LOOK_OPTIONS = (("--legend-inside-where", "legend_inside_where"), ("--legend-inside-ncol", "legend_inside_ncol"),
                       ("--legend-inside-box", "legend_inside_box"), ("--legend-inside-chip", "legend_inside_chip"),
                       ("--legend-inside-weight", "legend_inside_weight"),
                       ("--legend-inside-offset-mm", "legend_inside_offset_mm"))
INSIDE_LOOK_KEYS = ("where", "ncol", "nrow", "chip", "weight", "box", "box_by_rule", "box_mm", "offset_mm",
                    "chips_mm")


def _inside_look(args, used):
    """The look of the --legend-inside legends from the --legend-inside-* options: {where, ncol, box, chip,
    weight, offset}, or None when none of them is given (the legend is then drawn and recorded as before)."""
    given = [o for o, a in INSIDE_LOOK_OPTIONS if getattr(args, a, None) is not None]
    if not given:
        return None
    if not used:
        log.warning("%s: not used without --legend-inside", ", ".join(given))
    ncol = getattr(args, "legend_inside_ncol", None)
    if ncol is not None and ncol < 1:
        raise UserFixableError("--legend-inside-ncol must be 1 or more")
    where = getattr(args, "legend_inside_where", None) or "auto"
    offset = PP.parse_inside_offset(getattr(args, "legend_inside_offset_mm", None))
    if offset is not None and where == "auto":
        log.warning("--legend-inside-offset-mm is measured from a corner: it is not used with "
                    "--legend-inside-where auto (give one of %s)", ", ".join(PP.INSIDE_PLACES[1:]))
    return {"where": where, "ncol": ncol, "box": PP.parse_inside_box(getattr(args, "legend_inside_box", None)),
            "chip": getattr(args, "legend_inside_chip", None) or "square",
            "weight": getattr(args, "legend_inside_weight", None) or "bold", "offset": offset}


def _draw_inside(cv, fs, m, spec, shares, pal, args, pt, look=None, more=()):
    layer, path, ks = spec
    if path:
        pal.tables[layer] = P.read_colors(path, layer=layer)
        pal.sources[layer] = path
    t = pal.table(layer, ks)
    hexes, names = P.color_map(t), P.name_map(t)
    entries, rows = [], []
    for k in ks:
        sh = None
        if shares is not None:
            sh = shares[0].get((layer, k))
            if sh is None:
                log.warning("--legend-shares %s: no row for layer '%s' K %d%s; shown as 0.0%%", shares[2], layer, k,
                            f" in ROI {shares[1]}" if shares[1] else "")
                sh = 0.0
        name = names.get(k)
        if name is not None and getattr(args, "name_genes", None):
            name = P.shorten_genes(str(name), args.name_genes)
        mode = args.label_mode if args.label_mode in ("K", "name") else "K:name"
        lab = PP.inside_label(k, name, mode, sh)
        if look is not None and look["chip"] == "number":      # the number is in the square: the name beside it
            named = name is not None and str(name) not in ("", "nan", str(int(k))) and mode != "K"
            lab = " ".join(v for v in (str(name) if named else None,
                                       None if sh is None else f"{100 * sh:.1f}%") if v)
        entries.append((lab, hexes.get(k, P.colmod.MISSING_HEX), int(k)))
        rows.append({"K": int(k), "label": lab, "share_pct": None if sh is None else round(100 * sh, 1)})
    for lab, hexcol in more:                      # the `key:` lines of --overlay layers, after the labels
        entries.append((lab, hexcol, ""))
        rows.append({"K": None, "label": lab, "share_pct": None, "overlay": True})
    rec = PP.legend_inside(cv, fs, entries, size_pt=pt["inside"],
                           color="black" if PP.is_light(args.background) else "white", background=args.background,
                           **(look or {}))
    if rec["box_by_rule"] and rec["where"] != "auto":
        log.info("%s: the legend inside the map at the %s lies over the map (%.1f %% of its place is drawn): a box "
                 "is drawn behind it (--legend-inside-box off: no box)", m["path"], rec["where"].replace("-", " "),
                 100 * rec["drawn_fraction_under"])
    if look is None and not rec["box_by_rule"]:       # recorded only when used: the Record of other calls is as before
        for key in INSIDE_LOOK_KEYS:
            rec.pop(key)
    if (rec["allowed_drawn_fraction"] or 0) > PP.DRAWN_STEPS[0]:
        log.info("%s: the legend inside the map lies where %.2f %% of its box is drawn (no place with under "
                 "%g %%)", m["path"], 100 * rec["drawn_fraction_under"], 100 * PP.DRAWN_STEPS[0])
    return dict(rec, image=m["path"], layer=layer, roi=shares[1] if shares else None, entries=rows,
                pt=pt["inside"])


def _draw_locator(cv, m, box, extras):
    """--overview-box with --connectors sides on the image itself: the white box and the lines to both edges."""
    if not _has_frame(m):
        log.warning("%s: no µm bounds (sidecar JSON of `cartoagent draw`): the box cannot be placed on it", m["path"])
        return
    px = overview_box_px(box, m)
    wpx, hpx = m["size"]
    us, vs = [c[0] for c in px], [c[1] for c in px]
    if max(us) < 0 or min(us) > wpx or max(vs) < 0 or min(vs) > hpx:
        raise UserFixableError(f"--overview-box {[round(v, 1) for v in box]} µm lies outside {m['path']} "
                               f"({m.get('bounds')} µm); is it the same Sample?")
    corners = PP.to_panel_mm(px, m["size"], cv.w, cv.h)
    PP.frame_box(cv, corners, lw=0.9)
    extras["locators"].append({"image": m["path"], "box_um": [float(v) for v in box],
                               "box_mm": [[round(x, 3), round(y, 3)] for x, y in corners],
                               "connectors_mm": PP.side_connectors(cv, corners)})


def _roi_styles(args, rois):
    """(outline colour per ROI, label colour per ROI, names wanted?, record or None) from --roi-colors,
    --roi-highlight, --roi-labels, --roi-label-pt and --roi-label-color. A name takes the colour of its outline
    unless --roi-label-color gives one for all. Exit 4 for a colour count or a name that does not match."""
    from matplotlib.colors import is_color_like, to_hex
    names = [r.name for r in rois]
    want = getattr(args, "roi_labels", None) == "name"
    given = {o: getattr(args, a, None) for o, a in (("--roi-labels", "roi_labels"), ("--roi-colors", "roi_colors"),
                                                    ("--roi-highlight", "roi_highlight"))}
    used = [o for o, v in given.items() if v and v != "none"]
    if used and not rois:
        raise UserFixableError(f"{', '.join(used)}: no ROI to name or colour; give the regions with -r ROI.geojson")
    for o, a in (("--roi-label-pt", "roi_label_pt"), ("--roi-label-color", "roi_label_color")):
        if getattr(args, a, None) is not None and not want:
            log.warning("%s is not used without --roi-labels", o)
    colors = ["white"] * len(rois)

    def colour(text, option):
        if not is_color_like(text):
            raise UserFixableError(f"{option}: '{text}' is not a colour; give a hex colour such as #ffd92f")
        return to_hex(text)
    if given["--roi-colors"]:
        cols = [c.strip() for c in str(args.roi_colors).split(",") if c.strip()]
        if len(cols) != len(rois):
            raise UserFixableError(f"--roi-colors has {len(cols)} colours for {len(rois)} ROIs "
                                   f"({', '.join(names)}): give one per ROI, in this order")
        colors = [colour(c, "--roi-colors") for c in cols]
    for spec in given["--roi-highlight"] or []:
        name, hexcol = spec, PP.ROI_HIGHLIGHT_HEX
        if name not in names and ":" in spec:
            name, hexcol = spec.rsplit(":", 1)
        if name not in names:
            raise UserFixableError(f"--roi-highlight: no ROI named '{name}' (the ROIs are: {', '.join(names)})")
        for k, n in enumerate(names):     # every ROI of that name (the same name in two -r files)
            if n == name:
                colors[k] = colour(hexcol, "--roi-highlight")
    hexes = [to_hex(c) for c in colors]   # the Record and the names give every colour as hex
    label_colors = list(hexes)
    pt_size = getattr(args, "roi_label_pt", None)
    if want:
        if pt_size is not None and pt_size <= 0:
            raise UserFixableError("--roi-label-pt must be above 0")
        if getattr(args, "roi_label_color", None):
            label_colors = [colour(args.roi_label_color, "--roi-label-color")] * len(rois)
    rec = None
    if used:
        rec = {"colors": dict(zip(names, hexes))} if any(c != "white" for c in colors) else {}
        if want:
            rec["labels"] = {"by": "name", "pt": float(pt_size or PP.ROI_LABEL_PT), "images": []}
    return colors, label_colors, want, rec


def _roi_mm(roi, m, place, w, h):
    """An ROI (µm) as a shapely geometry in mm from the top left corner of image `m` shown w x h mm: through the
    image's recorded µm -> pixel map when it was drawn rotated or flipped, else from its µm bounds."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    b, parts = m["bounds"], []
    for poly in getattr(roi.geom, "geoms", [roi.geom]):
        x, y = (np.asarray(v, float) for v in poly.exterior.xy)
        if place is not None:
            u, v = place.to_px(x, y)
            xm, ym = np.asarray(u) / m["size"][0] * w, np.asarray(v) / m["size"][1] * h
        else:
            xm, ym = (x - b[0]) / (b[2] - b[0]) * w, (y - b[1]) / (b[3] - b[1]) * h
        parts.append(Polygon(np.column_stack([xm, ym])))
    return unary_union([p if p.is_valid else p.buffer(0) for p in parts])


def _thin_bar_box(m, w, h, um, size_pt, suffix=None, where="lower-right"):
    """(x, y, w, h) mm of the thin scale bar of plotting.scale_bar (label above it; at the lower right unless
    `where` names another corner) on an image shown w x h mm, so that the ROI names keep clear of it."""
    from cartoagent import figures as F
    bar = um / m["extent_tissue_um"][0] * w
    tw = F.text_mm(f"{um:g} µm" + (f", {suffix}" if suffix else ""), size_pt)
    xc = 0.96 * w - bar / 2
    top = 0.945 * h - PP.line_mm(size_pt)
    if where == "lower-right":
        return (xc - max(bar, tw) / 2, top, max(bar, tw), 0.96 * h + 0.3 - top)
    bh = 0.96 * h + 0.3 - top
    if where.endswith("left"):
        xc = 0.04 * w + bar / 2
    if where.startswith("upper"):         # plotting.scale_bar: the bar 10 % below the top, the label above it
        top = 0.085 * h - PP.line_mm(size_pt)
    return (xc - max(bar, tw) / 2, top, max(bar, tw), bh)


def _thin_bar_corner(fs, m, w, h, um, size_pt, suffix=None):
    """The corner of the thin scale bar on an image whose legend lies at a fixed place: the lower right, or the
    nearest corner the legend leaves free (said in the log)."""
    for where in ["lower-right"] + PP.other_corners("lower-right"):
        if not fs.is_taken(*_thin_bar_box(m, w, h, um, size_pt, suffix, where)):
            if where != "lower-right":
                log.info("%s: the scale bar goes to the %s: the legend inside the map is at the lower right",
                         m["path"], where.replace("-", " "))
            return where
    return "lower-right"


def _draw_roi_labels(cv, fs, m, place, rois, label_colors, pt_size, lines=()):
    """--roi-labels on one image: every ROI's name beside its outline (panel_print.roi_label_places), with a
    warning naming each one that had no clean place. lines: other lines drawn on the image, in mm (the box of
    the inset's field, a locator box and its connectors), which the names keep off. Returns the image's record."""
    geoms = [_roi_mm(r, m, place, cv.w, cv.h) for r in rois]
    sizes = [PP.roi_label_size(cv, r.name, pt_size) for r in rois]      # an empty or blank name: no label
    places = PP.roi_label_places([r.name for r in rois], geoms, sizes, cv.w, cv.h, fs, lines=lines)
    for p, col in zip(places, label_colors):
        p["color"] = col
        if p["status"] == "inside":
            log.warning("%s: the name '%s' is written inside its region: no free place beside its outline or at "
                        "the end of a leader line", m["path"], p["name"])
        elif p["status"] == "forced":
            log.warning("%s: no free place for the name '%s' beside its outline, at the end of a leader line or "
                        "inside its region: it is written at the least bad place, where it or its leader line "
                        "may cross an outline or the legend (look at the picture). Use a smaller "
                        "--roi-label-pt or a wider --panel-mm", m["path"], p["name"])
        elif p["status"] == "left out":
            log.warning("%s: the name '%s' is left out: no place within %g mm of its outline that is clear of the "
                        "other names, the legend, the scale bar and the inset. Use a smaller --roi-label-pt or a "
                        "wider --panel-mm", m["path"], p["name"], PP.LEADER_MAX_MM)
    PP.draw_roi_labels(cv, places, pt_size, label_colors)
    return {"image": m["path"], "labels": places}


def _placement(meta):
    """orient.Placement of a non-raw oriented image (its recorded orientation matches its size), else None."""
    o = meta.get("orient")
    if not o or o.get("name", "raw") == "raw" or meta.get("um_per_px") is None:
        return None
    try:
        place = Placement.from_meta(o)
    except (KeyError, TypeError, ValueError):
        return None
    if list(place.size) != list(meta["size"]):
        log.warning("%s: recorded orientation %s gives %s px but the image is %s px; treated as unoriented",
                    meta["path"], o.get("name"), list(place.size), meta["size"])
        meta["orient"] = None
        return None
    if abs(place.scale - float(meta["um_per_px"])) > 1e-9:
        place.scale = float(meta["um_per_px"])
    return place


def _orient_in_panel(meta, arr, orient):
    """`plot panel --orient`: orient a raw image (row 0 = ymin) and record it in meta. An image that
    was already drawn with an orientation exits 4."""
    o = meta.get("orient")
    if o and o.get("name", "raw") != "raw":
        raise UserFixableError(f"{meta['path']} was drawn with --orient {o.get('name')}; drop `plot panel --orient` "
                               "or draw it raw")
    h, w = arr.shape[:2]
    b = meta.get("bounds")
    s = float(meta.get("um_per_px") or 1.0)
    if b and (round((b[2] - b[0]) / s) != w or round((b[3] - b[1]) / s) != h):
        log.warning("%s: bounds %s at %g um/px do not match %dx%d px; orienting pixels only", meta["path"], b, s, w, h)
        b = None
    place = orient.place(b[0] if b else 0.0, b[1] if b else 0.0, s, w, h)
    out = place.apply(arr)
    meta["size"] = [out.shape[1], out.shape[0]]
    meta["orient"] = dict(place.describe(), oriented_by="plot panel")
    return out


def _titles_from(paths):
    """Panel titles from file names; adds the ROI part when the last parts alone repeat
    ('x.glom_2.dapi.png', 'x.glom_02.dapi.png' -> 'glom_2 dapi', 'glom_02 dapi')."""
    titles = [_title_from(p) for p in paths]
    if len(set(titles)) < len(titles):
        parts = [Path(p).name[:-len(Path(p).suffix)].split(".") for p in paths]
        titles = [" ".join(q[-2:]) if len(q) > 2 else t for q, t in zip(parts, titles)]
    return titles


def _title_from(p):
    """'glom_2.t12-f48.png' -> 't12-f48'; 'map.png' -> 'map'."""
    parts = Path(p).name[:-len(Path(p).suffix)].split(".")
    return parts[-1] if len(parts) > 1 else parts[0]
