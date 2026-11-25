"""`cartoagent plot neighbours`: the co-localization matrix: which labels sit next to which, as one plain label x
label dot plot for a disk (a sphere around the label) or a ring (a shell).

    cartoagent plot neighbours OUT.contacts.tsv [-d DS] [--band 15 | ring:15-30] -o OUT
    further options: [--band 15,ring:15-30] [--roi NAME | --by-roi] [--rows K,K|@FILE] [--cols K,K|@FILE|all]
                     [--min-share 0.01] [--order cluster|share|given] [--share-of all|others] [--row-share region|none]
                     [--vlim 2] [--size-scale sqrt|linear|log1p] [--size-max SHARE|auto] [--print-width-mm MM]
                     [--diagonal self|framed|blank] [--mark ci|agree|unsupported] [--summary sum|median]
                     [--min-regions N] [--cluster-on fold|share] [--cluster-metric euclidean|correlation]
                     [--style dot|heatmap] [--lower TABLE] [--layout plain|full]
                     [--legend-pos right|lower-left] [--legend-rotate 0|90] [--trim]

Input: OUT.contacts.tsv of `cartoagent coloc --contacts-table` (cartoagent/coloc.py says what its columns are).
The two tables of a run are told apart by their columns (table_kind): a contacts table has every ordered pair with
row_total and row_share, so it can be drawn as dots or as a heatmap; a pairs table (OUT.pairs.tsv) has one row per
pair with the fold and no shares, so it can be drawn only as a heatmap (`--style heatmap`).

The default figure (`--layout plain`, draw_plain) is one panel in the look of `plot crosstab --style dot`:
  rows          the label whose neighbourhood is described: 'K name (share of the region)', then its colour chip
  columns       the neighbouring label, the same labels in the same order, names slanted under the chips
  dot area      the share of the row label's neighbours, within the disk or ring, that are the column label, the
                label itself included (row_share = obs / the sum of obs over every label); area grows with the
                square root of the share and 100% fills the cell, as in `plot crosstab`. A share of the row, so it
                is not symmetric.
  dot colour    log2 fold over chance (observed / expected pairs under the null of `cartoagent coloc`), blue below
                0 and red above, clipped at +-2 (--vlim). The same for (a, b) and (b, a).
  the diagonal  a dot like the others: its size is the label's share of its own neighbours, its colour the fold
                of the label with itself, which `coloc --contacts-table` writes against a null of its own (the
                table's `null` column). A table without those rows gives light grey dots there.
  keys          at the right: three grey dots (the size) above the colour bar. Nothing else is on the picture.
                `--legend-pos lower-left` puts the two keys into the empty corner under the row names and left of
                the column names instead (cartoagent.legend_corner; `--legend-rotate 90` turns them), so that the
                figure is only as wide as the names and the grid; when they do not fit there, a warning says so
                and they are drawn at the right.
A cell with too few pairs for a reliable fold is a dot like any other (light grey when it has no fold at all); the
table drawn and the caption say which and how many. OUT.neighbours.caption.md holds what a careful reader needs:
the band, soft or hard labels, both nulls, the labels left out, those cells, the regions and windows.

Options, each unchanged in what it does:
  --band A,B        two panels side by side, e.g. the disk next to its ring; `--by-roi` one panel per region
                    (titles say how many windows the region's null had). Without `--roi` the regions of the table
                    are put together: obs and exp are summed over the regions, fold = sum of obs / sum of exp, the
                    share from the summed obs (panel_table). `--summary median` takes the median over the regions
                    of each region's own fold instead (panel_median), so that every region counts once; a cell
                    with a fold in fewer than `--min-regions` regions (default 2) is then drawn without a fold.
  --mark            unsupported: cells with too few pairs as empty rings with a slash, size only. ci: the cells
                    whose 95% window interval excludes x1 (one region per panel); agree: where at least 2/3 of the
                    regions with a fold, and at least 3 regions, are on the median's side of x1 (with --summary
                    median). The mark of ci and agree is a black top right corner of the cell in the dot plot, a
                    black dot in the middle of a heatmap cell. Each mark asked for gets one line under the keys.
  --diagonal        framed: the diagonal in a thin frame, named in the key; blank: no fold there.
  --share-of others the label itself is left out of the share; its cell is shaded (a framed square in the colour
                    of its fold with --diagonal framed)
  --style heatmap   the fold alone as the cell fill, no sizes; cells without a fold are grey (with a slash when
                    there are too few pairs); `--lower TABLE` puts a second table (e.g. the hard-label one) below
                    the diagonal. Always drawn with --layout full.
  --layout full     the figure with everything written on it (draw): the key under the panels with a line per
                    kind of cell, slashed rings, the framed diagonal, notes, a long title, upright column names,
                    linear dot areas scaled to the largest share of another label, K:name labels, the colour bar
                    in fold.
Writes OUT.neighbours.pdf/.png, OUT.neighbours.tsv (every cell it drew), OUT.neighbours.caption.md and
OUT.neighbours.plot.provenance.json. The figure is laid out in mm, so `--print-width-mm` is the width of the files;
with `--trim` it is laid out again, wider, until what is drawn fills that width (cartoagent.trim.relayout).
"""

import json
import logging
import math
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import coloc as CX, figure_commands as FC, legend_corner as LC, plotting as P, tools, trim as T
from cartoagent.commands import plot as PL
from cartoagent.commands._plot import coloc as PC
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

KIND = "neighbours"
ALIASES = ["neighbors"]
MIN_SHARE = 0.01                  # labels below this share of the region(s) are left out of the figure
CELL = 3.4                        # default cell, mm (square)
MIN_CELL = 1.2                    # the narrowest cell --print-width-mm may derive
WRAP_CELL = 2.4                   # --by-roi: panels go to a further row of panels rather than below this cell, mm
MAX_ROW_MM = 260.0                # --by-roi without a set width: a row of panels is at most this wide
NAME_LINE_MM = 25.4 / 72 * 1.12   # height in mm of a line of names per point of font size
MIN_NAME_PT = 3.5                 # names are never drawn smaller (below about 1.4 mm cells they overlap)
DOT_FILL = 0.92                   # the largest dot's diameter as a part of the cell
PANEL_GAP = 3.0                   # mm between panels
SELF_FC = "#c4c4c4"               # a label next to itself: a share, no fold
HOLLOW_EC = "#9a9a9a"             # too few pairs for a fold
SLASH_MIN = 0.55                  # mm: the slash of such a cell reaches at least this far from the cell centre
TOP_REGION = {2: 0.75}            # regions together: warn when one region gives more than this part of the pairs
TOP_REGION_MANY = 0.5             # ... with three regions or more
LEFT_OUT_FC = "#e9e9e9"           # --share-of others: the cell of a label with itself
EDGE = "#555555"                  # dot and chip edges, as plot crosstab --style dot
GRID = "#eeeeee"
FRAME = "#888888"
SIZE_STEPS = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0)
ORDERS = ("cluster", "share", "given")
SHARE_OF = ("all", "others")
NEED = ("roi", "a", "b", "radius", "obs", "row_total", "fold")
STYLES = ("dot", "heatmap")
SIZE_SCALES = ("linear", "sqrt", "log1p")     # log1p as `plot crosstab --size-scale log1p` (same --size-s0)
LOG_STEPS = (0.001, 0.005, 0.01, 0.05, 0.2, 0.5, 1.0)    # the shares a logarithmic size key picks from
DIAGONALS = ("self", "framed", "blank")
MARKS = ("ci", "agree", "unsupported")
LAYOUTS = ("plain", "full")
ROW_SHARES = ("region", "none")
PLAIN_CELL = 3.2                  # --layout plain: default cell, mm (as `plot crosstab --style dot`)
PLAIN_FILL = 0.95                 # ... and the dot of the largest share as a part of the cell (plotting.dot_matrix)
KEY_GAP = 5.0                     # ... mm between the panel and the two keys at its right
BAR_MM = (20.0, 1.6)              # ... the colour bar, mm
NOFOLD_FC = "#dcdcdc"             # ... a dot without a fold (a label with itself in a table without self rows)
KEY_STEPS = (0.001, 0.005, 0.01, 0.05, 0.2, 0.5, 1.0)     # ... the shares its size key picks three from
SUMMARIES = ("sum", "median")
CLUSTER_ON = ("fold", "share")
CLUSTER_METRICS = ("euclidean", "correlation")
AGREE_SHARE = CX.CALL_SHARE       # --mark agree: this share of the regions with a fold, as `coloc calls` counts it
AGREE_MIN = 3                     # ... and at least this many regions on the median's side: with fewer the rule
                                  # cannot fail (the median is on the side of the majority, so 2 of 3 always agree)
MIN_REGIONS = 2                   # --summary median: a cell needs a fold in this many regions (--min-regions)
NA_FC = "#e6e6e6"                 # heatmap: a cell without a fold
FRAME_SELF = "#222222"            # the frame of a label next to itself, drawn with its fold
MARK_FC = "#111111"
ABSENT_FC = "white"               # --lower: a cell whose label the second table does not have
SELF_NULL_TEXT = {"labelling": "the labels shuffled over the occupied pixels",
                  "csr": "pixels placed at random in the window"}

DESCRIPTION = (
    "The co-localization matrix: draw OUT.contacts.tsv of `cartoagent coloc --contacts-table` as one plain label x "
    "label dot plot: which labels sit next to which. A row is the label whose neighbourhood is described, a column "
    "the neighbouring label; both hold the same labels in the same order. Dot area = the share of the row label's neighbours, within the "
    "disk or ring, that are the column label, the label itself included (a share of the row, so the dot of A next "
    "to B and the dot of B next to A differ when one of them is more common). Dot colour = log2 fold over chance "
    "(observed / expected pairs under the null of `cartoagent coloc`), blue below 0 and red above, clipped at +-2 "
    "(--vlim); the colour is the same both ways. The diagonal is a dot like the others: its colour is the fold of "
    "the label with itself, which `coloc --contacts-table` writes against a null of its own (light grey for a "
    "table without it). Row names read 'K name (share of the region)' (labels are 'K name' here unless "
    "--label-mode says otherwise; --row-share none drops the share); the size key and the colour bar are at the "
    "right, and nothing else is on the picture: the band, the nulls, the labels left out and the cells with too "
    "few pairs for a reliable fold are in OUT.neighbours.caption.md. One panel: by default the table's "
    "second-largest disk (every neighbour within that radius: a sphere); '--band ring:15-30' draws the shell from "
    "15 to 30 um instead, which shares no pixel pair with the 15 um disk. Options add to this: '--band "
    "15,ring:15-30' two panels, --by-roi one panel per region, '--mark unsupported' an empty ring with a slash "
    "for a cell with too few pairs, '--mark ci | agree' a black corner on some cells, '--diagonal framed', "
    "'--share-of others', '--summary median', and '--layout full' the figure with everything written on it. "
    "Without --roi the regions of the table are put together (observed and expected pairs summed over the "
    "regions). The label 'other' of a run with a short -k list is counted in the shares and never drawn. Also "
    "writes the .pdf, the table it drew (OUT.neighbours.tsv) and a caption. "
    "--style heatmap draws the fold alone as the cell fill; it also takes OUT.pairs.tsv, which has the folds but "
    "no shares (the dot plot needs OUT.contacts.tsv); --lower puts a second table, such as the hard-label one, "
    "below the diagonal of a heatmap.")


def register(sub):
    p = sub.add_parser(
        KIND, aliases=ALIASES,
        help="the co-localization matrix, one plain label x label dot plot of neighbourhoods: dot size = share of "
             "the row label's neighbours, colour = log2 fold over chance, for a disk or a ring",
        description=DESCRIPTION, **FC.help_example("plot neighbours"))
    PL._common(p, KIND, in_help="OUT.contacts.tsv from `cartoagent coloc --contacts-table` (several are "
                                "concatenated: they must hold different regions of one run mode); with --style "
                                "heatmap also OUT.pairs.tsv",
               out_help="output prefix; writes <out>.neighbours.pdf/.png/.tsv/.caption.md and "
                        "<out>.neighbours.plot.provenance.json (default: the input without .contacts.tsv)")
    p.set_defaults(label_mode=None)       # 'K name' (members:name) in the plain figure, K:name with --layout full
    for act in p._actions:                # the shared help names the default of the other plot commands
        if act.dest == "label_mode" and act.help:
            act.help = act.help.split("Default K:name")[0].rstrip() + (
                " Default here: members:name, which reads 'K name' for a single label (K:name with --layout full)")
    p.add_argument("--band", metavar="BAND[,BAND]",
                   help="the disk or ring drawn: a radius (15: every neighbour within 15 um, a sphere around the "
                        "label) or a ring (ring:15-30 or 15-30: the shell from 15 to 30 um). Two bands give two "
                        "panels side by side, e.g. 15,ring:15-30 (default: one panel, the table's second-largest "
                        "disk; its only disk when it has one)")
    p.add_argument("--layout", choices=LAYOUTS, default=None,
                   help="plain = one light dot plot: row names with the label's share, column names slanted "
                        "under the colour chips, the size key and the colour bar at the right, and nothing else "
                        "on the picture (what a reader needs beyond that is in OUT.neighbours.caption.md); full "
                        "= the figure with everything written on it: the key under the panels with a line for "
                        "every kind of cell, cells with too few pairs as empty rings with a slash, the diagonal "
                        "in a frame, notes under the key, a long title, upright column names, and the defaults "
                        "--size-scale linear, --size-max auto, --label-mode K:name, --row-share none, a 3.4 mm "
                        "cell and the colour bar in fold (x0.25 .. x4) (default: plain; --style heatmap is "
                        "always drawn full)")
    p.add_argument("--row-share", choices=ROW_SHARES, default=None,
                   help="what follows a row name: region = the label's share of the region, '(5.2%%)', the mean "
                        "over the regions put together; none = the name alone (default: region; none with "
                        "--layout full)")
    p.add_argument("--vlim", type=float, default=PC.VL, metavar="LOG2",
                   help="colour limit in log2 fold: folds beyond +-LOG2 take the end colours [2: x0.25 .. x4]")
    p.add_argument("--roi", metavar="NAME[,NAME]",
                   help="draw one region, or put only these regions together (default: every region of the table "
                        "together: observed and expected pairs are summed over the regions)")
    p.add_argument("--by-roi", action="store_true",
                   help="one panel per region instead of the regions together (with one --band); many regions go "
                        "on several rows of panels (--panel-cols). Each panel title says how many windows the "
                        "region's null had")
    p.add_argument("--panel-cols", type=int, metavar="N",
                   help="panels per row of panels; 1 stacks them (default: the panels of --band side by side; "
                        "with --by-roi as many per row as keep the cells readable, about 2.4 mm)")
    p.add_argument("--rows", metavar="K,K|@FILE",
                   help="row labels, in this order (default: every label of at least --min-share). "
                        + PL.K_LIST_FILE_HELP)
    p.add_argument("--cols", metavar="K,K|@FILE|all",
                   help="column labels, in this order (default: the row labels); 'all' = every label of at least "
                        "--min-share, to show a few row labels against all of them; @FILE as for --rows")
    p.add_argument("--min-share", type=float, default=MIN_SHARE, metavar="SHARE",
                   help="leave out labels below this share of the region (the mean over the regions put together), "
                        "so that a model with many labels gives a readable figure; they stay in the shares and in "
                        "the null. Labels named in --rows / --cols are always shown [0.01]")
    p.add_argument("--order", choices=ORDERS, default=None,
                   help="order of the rows and columns: cluster = labels with alike folds side by side, so that "
                        "groups of labels that sit together form blocks (hierarchical clustering of the log2 "
                        "fold; one order for rows and columns when they are the same labels); share = the most "
                        "common label first; given = as listed in --rows / --cols, else by label number "
                        "(default: cluster, or given when --rows or --cols is a list)")
    p.add_argument("--share-of", choices=SHARE_OF, default="all",
                   help="what a dot's share is a share of: all = all neighbours of the row label, itself included "
                        "(default); others = its neighbours of other labels, so that a label that clumps with "
                        "itself does not shrink all its other dots (the label itself then has no dot and its "
                        "cell is shaded; with --diagonal framed or --layout full the cell holds a framed square "
                        "in the colour of the label's own fold)")
    p.add_argument("--size-scale", choices=SIZE_SCALES, default=None,
                   help="how a dot grows with the share: sqrt = area proportional to its square root, as `plot "
                        "crosstab --style dot`, so that small shares stay visible (default); linear = dot area "
                        "proportional to the share (the default with --layout full); log1p = area proportional "
                        "to log(1 + share / s0), s0 = "
                        "--size-s0: a logarithmic scale for a figure where a few shares are far larger than the "
                        "rest (a label next to itself, with --size-max 1). The key is drawn in the same scale")
    p.add_argument("--size-s0", type=float, default=1.0, metavar="PCT",
                   help="--size-scale log1p: the share, in %%, at which the logarithmic scale bends (default 1): "
                        "shares well below it grow about linearly, shares above it by their logarithm")
    p.add_argument("--style", choices=STYLES, default="dot",
                   help="dot = dot size is the share, colour the fold (default); heatmap = the fold alone as the "
                        "cell fill, no sizes. The heatmap can also be drawn from OUT.pairs.tsv, which has the "
                        "folds but not the shares")
    p.add_argument("--diagonal", choices=DIAGONALS, default=None,
                   help="the cell of a label with itself: self = a dot like any other, coloured by the label's own "
                        "fold, when the table has it (`cartoagent coloc --contacts-table` writes it; that fold "
                        "is measured against another null than the other cells, which the caption says); framed "
                        "= the same in a thin frame, with a line in the key (what --layout full and the heatmap "
                        "always draw); blank = no fold there, a grey dot, as for a table without those rows "
                        "(default: self when the table has the rows)")
    p.add_argument("--mark", metavar="ci|agree|unsupported", default=None,
                   help="mark some cells; 'unsupported' can be added to one of the other two with a comma. "
                        "unsupported = a cell with too few pairs for a reliable fold is drawn as an empty ring "
                        "with a slash, size only, and the key says so (default: such a cell is a dot with the "
                        "fold it has, grey when it has none, and the caption counts them; --layout full always "
                        "draws the rings). ci and agree put a mark on a cell "
                        "(a black dot in the middle of a heatmap cell; in the dot plot the cell's "
                        "top right corner in black, so that the mark is not taken for a dot): ci = the 95%% window "
                        "interval of the cell excludes x1 (one region, or --by-roi: regions put together have no interval); agree = with "
                        "--summary median, at least two thirds of the regions where the cell has a fold, and at least "
                        "three regions, have it on the same side of x1 as the median (with three regions: all "
                        "three; the median is on the side of the majority, so two of three say nothing). A mark is not a call: "
                        "`cartoagent coloc calls` makes the call for a pair")
    p.add_argument("--lower", metavar="TABLE",
                   help="--style heatmap: a second table (contacts or pairs) of the same regions, e.g. the "
                        "hard-label one: the cells above the diagonal and the diagonal come from the first "
                        "table, the cells below it from this one, the labels and their order being the same; "
                        "the key says which is which. Not with dots: a dot's size is a share of its row, which "
                        "differs both ways, so half a matrix would hide half of the sizes")
    p.add_argument("--summary", choices=SUMMARIES, default="sum",
                   help="how several regions become one panel: sum = observed and expected pairs summed over "
                        "the regions, so a region counts by its number of pairs (default); median = the median "
                        "over the regions of each region's own fold, over the regions where the cell has enough "
                        "pairs for a fold, so every region counts once (the share: the median of the regions' "
                        "shares). The table drawn then has n_supported and n_agree per cell")
    p.add_argument("--min-regions", type=int, default=None, metavar="N",
                   help="--summary median: draw a fold only where at least N regions have enough pairs for one; "
                        "other cells are drawn as cells without a fold (the table keeps their number, kind "
                        f"'unsupported'). 1 shows the fold of a single region as if it were a median [{MIN_REGIONS}]")
    p.add_argument("--cluster-on", choices=CLUSTER_ON, default="fold",
                   help="--order cluster: what to cluster on: fold = labels with alike folds side by side "
                        "(default); share = labels with alike neighbour shares side by side (which the common "
                        "labels dominate)")
    p.add_argument("--cluster-metric", choices=CLUSTER_METRICS, default="euclidean",
                   help="--order cluster: the distance between two labels' rows: euclidean (default) or "
                        "correlation (1 - Pearson r: alike in pattern, whatever the strength)")
    p.add_argument("--size-max", metavar="SHARE|auto",
                   help="the share drawn with the largest dot, e.g. 0.5; larger shares get the same dot and the "
                        "key then reads '>=' (default 1: every share to scale, a share of 100%% fills the cell, "
                        "as `plot crosstab --style dot`). auto = the largest share of another label on the "
                        "figure, rounded up, so that with --size-scale linear a label that is mostly next to "
                        "itself does not make every other dot small (the default with --layout full). Give two "
                        "figures you compare the same value")
    p.add_argument("--dot-max-mm", type=float, metavar="MM",
                   help="diameter of the largest dot in mm (default: 0.95 of the cell; 0.92 with --layout full)")
    p.add_argument("--cell-mm", default=None, metavar="W[xH]",
                   help="cell size in mm, one number for a square cell or WIDTHxHEIGHT [3.2; 3.4 with --layout "
                        "full]; with "
                        "--print-width-mm or --width the width follows from that (the cell stays square unless a "
                        "height is given here)")
    p.add_argument("--print-width-mm", type=float, metavar="MM",
                   help="lay the whole figure out at exactly this printed width, e.g. 89 or 183: the cells widen "
                        "or shrink to fit, and --font-size is in points at that width")
    LC.add_options(p, below=False)
    for act in p._actions:                # the shared help is written for `plot crosstab`: say what holds here
        if act.dest == "legend_pos":
            act.help = ("where the size key and the colour bar of the plain dot plot go: right (default: beside the "
                        "panel) or lower-left (in the empty corner under the row names and left of the slanted "
                        "column names, so that the figure is only as wide as the names and the grid). The corner "
                        "is measured after drawing; when the keys do not fit it, a warning says so and they go to "
                        "the right. Works with --print-width-mm and --trim. Not used by --layout full and --style "
                        "heatmap, whose key is under the panels. E.g. --legend-pos lower-left")
    p.set_defaults(func=run)


# ---------------------------------------------------------------------------------------------- the table

def table_kind(columns):
    """'contacts' (OUT.contacts.tsv: every ordered pair with its share of the row), 'pairs' (OUT.pairs.tsv: one
    row per pair, the fold and no shares) or None, told apart by the columns: only a contacts table has
    row_total."""
    cols = set(columns)
    if set(NEED) <= cols:
        return "contacts"
    if {"roi", "a", "b", "radius", "obs", "fold"} <= cols and "row_total" not in cols:
        return "pairs"
    return None


def mirror_pairs(t):
    """A pairs table (one row per pair, a before b) as a table of ordered pairs: each row both ways, without a
    share (row_total and row_share are empty). obs and exp of a pairs row are the means of the two directions, so
    the fold of the sums is the pair's fold."""
    cross = t[t["a"] != t["b"]]
    swap = {"a": "b", "b": "a", "name_a": "name_b", "name_b": "name_a", "share_a": "share_b", "share_b": "share_a"}
    back = cross.rename(columns={k: v for k, v in swap.items() if k in t.columns})[list(t.columns)]
    out = pd.concat([t, back], ignore_index=True)
    out["row_total"] = np.nan
    out["row_share"] = np.nan
    return out


def read_contacts(paths, heatmap=False, diagonal="blank"):
    """One or several OUT.contacts.tsv -> one table, labels and bands as text. heatmap: OUT.pairs.tsv is read too
    (mirror_pairs); the dot plot needs the shares, which only a contacts table has. diagonal: 'blank' = the fold
    of a label with itself (rows of `coloc --self`) is left out, as this figure drew it before; 'self' = kept
    (an error when the table has none); None = kept when the table has it. The table's attrs say what was read:
    kind ('contacts' or 'pairs') and self_null (the null of the self folds kept, else None)."""
    frames, kinds = [], []
    for f in paths:
        try:
            t = pd.read_csv(f, sep="\t", dtype={"a": str, "b": str, "roi": str, "radius": str})
        except FileNotFoundError as e:
            raise UserFixableError(f"no such contacts table: {e.filename}") from e
        kind = table_kind(t.columns)
        if kind == "pairs":
            if not heatmap:
                raise UserFixableError(
                    f"{f} is a pairs table (OUT.pairs.tsv): it has the fold of each pair, but not the shares "
                    "that give the dots their size. It can be drawn as a heatmap of the fold (--style heatmap). "
                    "For the dot plot give OUT.contacts.tsv: run `cartoagent coloc` again with --contacts-table")
            t = mirror_pairs(t)
        kinds.append(kind)
        miss = [c for c in NEED if c not in t.columns]
        if miss:
            raise UserFixableError(
                f"{f}: not a contacts table (no column {', '.join(miss)}). Run `cartoagent coloc` again with "
                "--contacts-table: it writes OUT.contacts.tsv next to OUT.pairs.tsv, and that is the table this "
                "figure draws")
        t["radius"] = [CX.band_label(v) for v in t["radius"]]
        frames.append(t)
    if len(set(kinds)) > 1:
        raise UserFixableError("the tables are of two kinds (a contacts table and a pairs table): give tables of "
                               "one kind")
    t = pd.concat(frames, ignore_index=True)
    for c, default in (("exp", np.nan), ("supported", np.nan), ("n_windows", 0), ("share_a", np.nan),
                       ("share_b", np.nan), ("mode", ""), ("expect", "qi"), ("ci_lo", np.nan), ("ci_hi", np.nan),
                       ("windows_used", np.nan)):
        if c not in t.columns:
            t[c] = default
    self_null = None
    own = pd.Series(False, index=t.index)
    if "null" in t.columns:
        # a table of `coloc --self`: its a == b rows have a fold against another null
        own = (t["a"] == t["b"]) & t["null"].isin(CX.SELF_NULLS)
    has = bool((own & t["fold"].notna()).any())
    if diagonal == "self" and not has:
        raise UserFixableError("--diagonal self: the table has no fold of a label with itself. Run `cartoagent "
                               "coloc` again with --self (and --contacts-table for the dot plot)")
    if has and diagonal != "blank":
        nulls = sorted(set(t.loc[own, "null"].astype(str)))
        if len(nulls) > 1:
            raise UserFixableError(f"the tables measure a label next to itself against two nulls ({' and '.join(nulls)}"
                                   "): draw one figure for each")
        self_null = nulls[0]
    elif own.any():                    # blank: the label itself stays a share without a fold
        t.loc[own, ["exp", "fold", "log2fold", "ci_lo", "ci_hi", "supported"]] = np.nan
    modes = sorted({str(m) for m in t["mode"].dropna()} - {""})
    if len(modes) > 1:
        raise UserFixableError(f"the tables hold rows of {' and '.join(modes)} labels: draw one figure for each "
                               "(give the soft table and the hard table to two runs of this command)")
    dup = t.duplicated(["roi", "radius", "a", "b"])
    if dup.any():
        r = t[dup].iloc[0]
        raise UserFixableError(f"region {r['roi']} is in the tables more than once (band {r['radius']}, labels "
                               f"{r['a']} and {r['b']}): give each region once")
    t.attrs["kind"], t.attrs["self_null"] = kinds[0], self_null
    return t


def default_bands(have):
    """The band drawn when --band is not given: the second-largest disk (the table's only disk when it has one).
    One band, so one panel; the ring that starts at that disk is asked for with --band."""
    disks = sorted((b for b in have if not b.startswith("ring:")), key=float)
    if not disks:
        return sorted(have)[:1]
    return [disks[-2] if len(disks) > 1 else disks[0]]


def parse_bands(spec, have):
    if not spec:
        return default_bands(have)
    try:
        out = [CX.band_label(t) for t in str(spec).split(",") if t.strip()]
    except CX.ColocInputError as e:
        raise UserFixableError(f"--band: {e}") from e
    bad = [b for b in out if b not in have]
    if bad or not out:
        raise UserFixableError(f"--band {spec}: the table has no band {', '.join(bad) or spec}; it has "
                               f"{', '.join(sorted(have, key=_band_key))}")
    return list(dict.fromkeys(out))


def _band_key(b):
    s = str(b)
    return (1, float(s[5:].split("-")[0])) if s.startswith("ring:") else (0, float(s))


def region_shares(t, rois):
    """{label: its share of the region, the mean over `rois`} from share_a (a label that a region does not report
    counts 0 there)."""
    s = t[t["roi"].isin(rois)].drop_duplicates(["roi", "a"])
    tot = s.groupby("a")["share_a"].sum()
    return {str(k): float(v) / len(rois) for k, v in tot.items()}


def record_gates(paths):
    """(min_o, min_e, min_windows) of the `cartoagent coloc` run that wrote these tables, from the Record beside
    them; the defaults of `cartoagent coloc` when no Record is found."""
    for f in paths:
        f = Path(f)
        suffix = next((x for x in (".contacts.tsv", ".pairs.tsv") if f.name.endswith(x)), None)
        if suffix is None:
            continue
        # coexp: a run under the command's earlier name. When both Records are there (the run was repeated under
        # the other name), the one written last is the one that wrote the table
        recs = [f.with_name(f.name[:-len(suffix)] + f".{kind}.provenance.json") for kind in ("coloc", "coexp")]
        recs = sorted((r for r in recs if r.is_file()), key=lambda r: r.stat().st_mtime, reverse=True)
        for rec in recs:
            try:
                g = json.loads(rec.read_text())["params"]["gates"]
                return float(g["min_o"]), float(g["min_e"]), int(g["min_windows"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return CX.MIN_O, CX.MIN_E, CX.MIN_WINDOWS


def panel_table(t, band, rois, gates=(CX.MIN_O, CX.MIN_E, CX.MIN_WINDOWS), share_of="all"):
    """The cells of one panel: one row per ordered pair (a, b) for the band, the regions `rois` put together.
    obs, exp, row_total and n_windows are summed over the regions. One region: fold and supported are the
    table's. Several: fold = (obs_ab + obs_ba) / (exp_ab + exp_ba) of the sums (the fold of the pair, as the pairs
    table defines it, so it is the same both ways) and supported = at least min_o pairs seen, min_e expected and
    min_windows windows, over the regions together. share = obs / row_total (share_of all), or obs / (row_total -
    the label's pairs with itself) with the label itself left out (others)."""
    s = t[(t["radius"] == band) & t["roi"].isin(rois)]
    if s.empty:
        return pd.DataFrame(columns=["a", "b", "obs", "exp", "row_total", "n_windows", "n_regions", "fold",
                                     "log2fold", "supported", "share", "self", "ci_lo", "ci_hi"])
    one = s["roi"].nunique() == 1
    g = s.groupby(["a", "b"], sort=False).agg(
        obs=("obs", "sum"), exp=("exp", lambda v: v.sum(min_count=1)), row_total=("row_total", "sum"),
        n_windows=("n_windows", "sum"), n_regions=("roi", "nunique"), fold_1=("fold", "first"),
        supported_1=("supported", "first"), ci_lo=("ci_lo", "first"), ci_hi=("ci_hi", "first")).reset_index()
    g["self"] = g["a"] == g["b"]
    if one:
        g["fold"], g["supported"] = g["fold_1"], g["supported_1"]
    else:
        back = g.set_index(["b", "a"])[["obs", "exp"]]
        idx = pd.MultiIndex.from_frame(g[["a", "b"]])
        ob = back["obs"].reindex(idx).to_numpy()
        eb = back["exp"].reindex(idx).to_numpy()
        o2 = np.where(np.isfinite(ob), g["obs"] + ob, 2 * g["obs"])
        e2 = np.where(np.isfinite(eb), g["exp"] + eb, 2 * g["exp"])
        with np.errstate(divide="ignore", invalid="ignore"):
            g["fold"] = np.where(e2 > 0, o2 / e2, np.nan)
        min_o, min_e, min_w = gates
        sup = (o2 / 2 >= min_o) & (e2 / 2 >= min_e) & (g["n_windows"] >= min_w)
        g["supported"] = np.where(np.isfinite(g["fold"]), sup.astype(float), np.nan)
        g["ci_lo"] = g["ci_hi"] = np.nan              # an interval is made per region, not for regions together
    with np.errstate(divide="ignore", invalid="ignore"):
        g["log2fold"] = np.log2(g["fold"].astype(float))
    den = g["row_total"].astype(float)
    if share_of == "others":
        own = g[g["self"]].set_index("a")["obs"]
        den = den - g["a"].map(own).fillna(0.0)
    g["share"] = np.where(den > 0, g["obs"] / den.where(den > 0, 1.0), np.nan)
    if share_of == "others":
        g.loc[g["self"], "share"] = np.nan
    return g.drop(columns=["fold_1", "supported_1"])


def panel_median(t, band, rois, gates=(CX.MIN_O, CX.MIN_E, CX.MIN_WINDOWS), share_of="all",
                 min_regions=MIN_REGIONS):
    """The cells of one panel for several regions, every region counting once (`--summary median`): fold = the
    median over the regions of the region's own fold, over the regions where the cell is supported (n_supported
    of them); n_agree = how many of those have their fold on the same side of x1 as the median; agree = at least
    AGREE_SHARE of them do (the rule of `coloc calls`, CX.needed) and at least AGREE_MIN regions do. The median is
    on the side of the majority, so with two or three regions 'two thirds' alone could never fail. A cell with a
    fold in fewer than min_regions regions keeps its number and is not supported (drawn without a fold). share =
    the median of the regions' shares. obs, exp, row_total and n_windows are sums, for the record. No interval."""
    per = [panel_table(t, band, [r], gates, share_of).assign(roi=r) for r in rois]
    per = [g for g in per if len(g)]
    if not per:
        return panel_table(t, band, [], gates, share_of).assign(n_supported=[], n_agree=[], agree=[])
    al = pd.concat(per, ignore_index=True)
    al["_sup"] = (al["supported"].fillna(0) > 0) & al["log2fold"].notna()
    g = al.groupby(["a", "b"], sort=False).agg(
        obs=("obs", "sum"), exp=("exp", lambda v: v.sum(min_count=1)), row_total=("row_total", "sum"),
        n_windows=("n_windows", "sum"), n_regions=("roi", "nunique"), share=("share", "median"),
        any_fold=("fold", lambda v: bool(v.notna().any()))).reset_index()
    sup = al[al["_sup"]]
    med = sup.groupby(["a", "b"])["fold"].median()
    idx = pd.MultiIndex.from_frame(g[["a", "b"]])
    g["fold"] = med.reindex(idx).to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        g["log2fold"] = np.log2(g["fold"].astype(float))
    side = np.sign(np.log2(med.clip(lower=1e-300)))
    side_of = side.reindex(pd.MultiIndex.from_frame(sup[["a", "b"]])).to_numpy()
    same = sup[np.sign(sup["log2fold"].clip(lower=-1e9)) == side_of]
    g["n_supported"] = sup.groupby(["a", "b"]).size().reindex(idx).fillna(0).astype(int).to_numpy()
    g["n_agree"] = same.groupby(["a", "b"]).size().reindex(idx).fillna(0).astype(int).to_numpy()
    g["agree"] = [bool(n >= min_regions and k >= max(CX.needed(int(n), AGREE_SHARE), AGREE_MIN))
                  for n, k in zip(g["n_supported"], g["n_agree"])]
    g["supported"] = np.where(g["n_supported"] >= max(int(min_regions), 1), 1.0,
                              np.where(g["any_fold"] | (g["n_supported"] > 0), 0.0, np.nan))
    g["self"] = g["a"] == g["b"]
    g["ci_lo"] = g["ci_hi"] = np.nan
    return g.drop(columns=["any_fold"])


def cell_kind(r, style="dot"):
    """dot | self fold | self | unsupported | empty: how a cell is drawn (the cells of --lower can also be 'absent':
    the second table does not have the label; run() sets that). dot = a supported fold (in the heatmap:
    a filled cell); self fold = a label with itself, with the fold of `coloc --self`; self = a label with itself
    without a fold. The dot plot needs a share to draw anything, the heatmap a counted pair."""
    has = r["share"] if style == "dot" else r["obs"]
    if not (pd.notna(has) and has > 0):
        return "empty"
    if not pd.notna(r["log2fold"]):
        return "self" if r["self"] else "unsupported"
    if pd.notna(r["supported"]) and r["supported"] > 0:
        return "self fold" if r["self"] else "dot"
    return "unsupported"


def order_labels(panels, rows, cols, how, shares, cluster_on="fold", metric="euclidean"):
    """(rows, cols) in display order. cluster: hierarchical clustering of the log2 fold (the mean over the panels,
    clipped at the colour limits; a label with itself counts as the upper limit, a cell without a supported fold
    as x1), or, cluster_on 'share', of each label's shares of its neighbours (its row). The same labels on both
    axes get one order. metric: the distance between two rows (plotting.cluster_order)."""
    if how == "given":
        return rows, cols
    if how == "share":
        key = lambda k: (-shares.get(k, 0.0), CX.label_key(k))   # noqa: E731
        return sorted(rows, key=key), sorted(cols, key=key)
    same = set(rows) == set(cols)
    if same:
        cols = rows
    mats = []
    for g in panels:
        if cluster_on == "share":
            v = g.assign(v=g["share"].astype(float))
        else:
            v = g.assign(v=np.where(g["kind"] == "dot", g["log2fold"].clip(-PC.VL, PC.VL), 0.0))
            v.loc[v["self"], "v"] = PC.VL
        mats.append(v.pivot_table(index="a", columns="b", values="v", aggfunc="first")
                    .reindex(index=rows, columns=cols).fillna(0.0).to_numpy())
    m = np.mean(mats, axis=0)
    if same:
        if cluster_on != "share":         # the fold is the same both ways; a share is a share of its row
            m = (m + m.T) / 2
        o = [rows[i] for i in P.cluster_order(m, metric)]
        return o, o
    return [rows[i] for i in P.cluster_order(m, metric)], [cols[j] for j in P.cluster_order(m.T, metric)]


# ---------------------------------------------------------------------------------------------- labels

def label_texts(args, t, ks):
    """({K: text}, {K: hex}, the K renamed from a Names table) for the labels shown: the table's names, then -d,
    --colors and --names, as `plot coloc` takes them."""
    layer = str(t["layer"].dropna().iloc[0]) if "layer" in t.columns and t["layer"].notna().any() else None
    names = {}
    if {"name_a", "name_b"} <= set(t.columns):
        names = {**dict(zip(t["b"], t["name_b"].astype(str))), **dict(zip(t["a"], t["name_a"].astype(str)))}
    names = {k: names.get(k, k) for k in ks}
    colors, renamed = {}, set()
    ids = [k for k in ks if k.isdigit()]
    has_colors = bool(getattr(args, "dataset", None) or args.colors)
    if layer and ids and (has_colors or getattr(args, "names", None)):
        pal = PL.Palette(args)
        if has_colors:
            tab = pal.table(layer, ks=[int(k) for k in ids], names={int(k): names[k] for k in ids})
            for k, n, h in zip(tab["K"], tab["name"], tab["hex"]):
                if str(int(k)) in names:
                    names[str(int(k))] = str(n)
                    colors[str(int(k))] = h
            args._ai_k = PC.dataset_ai_names(pal, layer, names)
        overrides = pal.name_override(layer)
        if not has_colors:
            for k, n in overrides.items():
                if str(int(k)) in names:
                    names[str(int(k))] = str(n)
        renamed = {str(int(k)) for k in overrides}
    elif has_colors and not layer:
        log.warning("the contacts table names no layer, so -d / --colors cannot give names or colour chips")

    def lab(k):
        n = names.get(k, k)
        if not k.isdigit():
            return str(k)
        return P.label_text(int(k), None if n == k else n, mode=args.label_mode if n != k else "K",
                            name_genes=args.name_genes)

    return {k: lab(k) for k in ks}, colors, renamed


def names_note(args, shown, renamed, paths):
    """'draft names' when the figure shows a draft name (the rule of `plot coloc`): a draft row of a Names table
    applied with --draft-names, names that the `coloc` run wrote into the table with --draft-names, or the
    Catalog's AI-generated names (plot coloc's ai_names_note), unless every label shown was renamed from a Names
    table here."""
    note = PL._names_note(args)
    if note:
        return note
    ids = {k for k in shown if k.isdigit()}
    if ids and ids <= renamed:
        return None
    from cartoagent.commands import coloc as CC
    return CC.source_names_note(paths) or PC.ai_names_note(args, ids, renamed, paths)


# ---------------------------------------------------------------------------------------------- drawing

def band_text(label):
    """'15' -> '15 µm disk'; 'ring:15-30' -> '15–30 µm ring'."""
    return PC._band_text(label)


def size_steps(smax):
    """The shares of the size key: up to four round values, the largest at most `smax`."""
    c = [v for v in SIZE_STEPS if v <= smax * 1.0001]
    if not c:
        return [smax]
    out = [c[-1]]
    while len(out) < 4:
        nxt = [v for v in c if v <= out[-1] / 2.4]
        if not nxt:
            break
        out.append(nxt[-1])
    return out[::-1]


def nice_max(v):
    """The smallest step of the size key that is at least v (1 when v is above every step)."""
    return next((s for s in SIZE_STEPS if s >= v * 0.9999), 1.0)


def default_size_max(shown):
    """The share drawn with the largest dot when --size-max is not given: the largest share among the coloured
    dots (another label, with a fold), rounded up to a step of the key. A label is mostly next to itself, so its
    own share would make every other dot small, and so would one cell with too few pairs for a fold in a small
    region: those get the largest dot. Without a coloured dot: the largest share of another label, else of any
    cell. shown: the cells drawn (share, kind, self)."""
    for pick in (shown["kind"] == "dot", ~shown["self"].astype(bool), shown["share"].notna()):
        v = shown.loc[pick, "share"]
        if len(v) and v.max() > 0:
            return nice_max(float(v.max()))
    return 1.0


def pct(v):
    return f"{100 * v:g}%"


def log_steps(smax, smin=None):
    """The shares of a logarithmic size key: up to four of LOG_STEPS from the smallest share drawn up to smax,
    the largest being smax itself."""
    c = [v for v in LOG_STEPS if v < smax / 1.5 and (smin is None or v >= smin / 5)]
    return c[-3:] + [smax]


def dot_mm(share, smax, dmax, scale="linear", s0=0.01):
    """Diameter in mm of the dot of a share: area proportional to share / smax (linear), to its square root
    (sqrt), or to log(1 + share / s0) (log1p; s0 a share), the dot of smax being dmax across."""
    f = float(np.clip(share / smax, 0.0, 1.0)) if smax > 0 else 0.0
    if scale == "log1p":
        return dmax * math.sqrt(math.log1p(f * smax / s0) / math.log1p(smax / s0))
    return dmax * (math.sqrt(f) if scale == "linear" else f ** 0.25)


def edge_lw(d):
    """Edge width in points of a dot d mm across: 0.25, thinner below 1 mm so that a small dot keeps its colour."""
    return float(np.clip(0.25 * d, 0.06, 0.25))


def crossed_ring(ax, x, y, rad, limit=None, zorder=3):
    """The mark of a cell without a fold: an empty ring of radius rad (mm), the size of the share as for any dot,
    with a slash through it. The slash is at least SLASH_MIN mm to each side, so that a share too small for a
    visible ring is still marked, and never leaves the cell (limit: half the cell, mm)."""
    from matplotlib.patches import Circle
    if rad > 0.05:
        ax.add_patch(Circle((x, y), rad, fc="white", ec=HOLLOW_EC, lw=0.4, zorder=zorder))
    h = max(rad * 1.3, SLASH_MIN) * math.sqrt(0.5)
    if limit is not None:
        h = min(h, limit)
    ax.plot([x - h, x + h], [y + h, y - h], color=HOLLOW_EC, lw=0.4, zorder=zorder + 0.1, solid_capstyle="butt")


def fold_color(log2fold, vl=PC.VL):
    """The colour of a log2 fold on the diverging map, clipped at +-vl (`plot coloc`'s fold_color at vl 2)."""
    import matplotlib.pyplot as plt
    v = -vl if log2fold == float("-inf") else float(log2fold)
    return plt.get_cmap(P.DIV_CMAP)((np.clip(v, -vl, vl) + vl) / (2 * vl))


def fold_bar(vl):
    """(ticks, labels) of the colour bar of --layout full for the colour limit vl (log2): fold values."""
    if abs(vl - PC.VL) < 1e-9:
        return PC.FOLD_TICKS, PC.FOLD_LABELS
    return [-vl, 0, vl], [f"≤×{2 ** -vl:.3g}", "×1", f"≥×{2 ** vl:.3g}"]


def key_steps(shares, smax, capped=False):
    """The shares of the size key of the plain figure: up to three round values (KEY_STEPS) within the shares
    drawn, e.g. 5%, 20%, 50%; the largest is smax itself when some share is above it (capped)."""
    v = np.asarray(shares, dtype=float)
    v = v[np.isfinite(v) & (v > 0)]
    c = [s for s in KEY_STEPS if s <= smax * 1.0001]
    if not v.size or not c:
        return [smax]
    lo, hi = float(v.min()), min(float(v.max()), smax)
    inside = [s for s in c if lo <= s <= hi * 1.0001]
    if len(inside) < 2:
        inside = [s for s in c if s < lo][-1:] + inside + [s for s in c if s > hi * 1.0001][:1]
    if capped:
        inside = [s for s in inside if s < smax * 0.9999][-2:] + [smax]
    return inside[-3:]


def _cell(spec, default=CELL):
    """(width, height or None) from --cell-mm."""
    if not spec:
        return default, None
    try:
        parts = [float(v) for v in str(spec).lower().split("x")]
        w, h = (parts[0], None) if len(parts) == 1 else parts
    except ValueError:
        raise UserFixableError(f"--cell-mm '{spec}': give a size (3.4) or WIDTHxHEIGHT (3.4x3) in mm") from None
    if w <= 0 or (h is not None and h <= 0):
        raise UserFixableError("--cell-mm must be above 0")
    return w, h


def mark_mm(cw, ch):
    """Diameter in mm of the mark of --mark: a quarter of the cell, between 0.4 and 0.9 mm."""
    return float(np.clip(0.24 * min(cw, ch), 0.4, 0.9))


def fit_titles(full, short, rooms, fs):
    """The panel titles and their font size: `full` when every one fits its room (mm), else `short` (the titles
    without the window counts), in a smaller font when even those are too wide (never below MIN_NAME_PT).
    Without `short` (the panels of --band) the titles are drawn as they are.
    Returns (titles, font size, whether the short ones were taken)."""
    if not short:
        return list(full), fs, False
    wide = lambda texts: max(PC.text_mm(t, fs) * 1.08 / r for t, r in zip(texts, rooms))   # noqa: E731
    if wide(full) <= 1 or list(short) == list(full):
        use, cut = full, False
    else:
        use, cut = short, True
    over = wide(use)
    return list(use), (fs if over <= 1 else max(fs / over, MIN_NAME_PT)), cut


def draw(panels, rows, cols, labels, colors, args, title, smax, share_of, self_kind, capped=False, foot=(),
         opt=None, short_titles=None):
    """The figure. panels: [(panel title, cells with a, b, share, log2fold, kind)]. Everything is placed in mm from
    the top-left corner. capped: some share is above smax (the key then reads '>='). foot: further lines of the
    note under the key. Panels are laid out `--panel-cols` per row of panels. opt: what is not the plain dot plot:
    style ('heatmap': the fold as the cell fill), s0 (the share of --size-s0), min_share (the smallest share
    drawn, for the logarithmic key), self_null (the null of the framed diagonal), mark ('ci' or 'agree': cells
    whose `mark` is true get a small black dot), lower ((text of the cells above the diagonal, text of those
    below)). short_titles: the panel titles to fall back on when the ones in `panels` are wider than their panels
    (fit_titles). Returns (fig, W, H, info). opt layout 'plain': the plain figure (draw_plain); what follows here is
    --layout full and the heatmap."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon, Rectangle
    opt = opt or {}
    if opt.get("layout") == "plain":
        return draw_plain(panels, rows, cols, labels, colors, args, title, smax, share_of, capped=capped, opt=opt,
                          short_titles=short_titles)
    vl = float(opt.get("vlim") or PC.VL)
    fold_ticks, fold_labels = fold_bar(vl)
    heat = opt.get("style") == "heatmap"
    s0 = opt.get("s0") or 0.01
    fs = args.font_size
    fss = max(fs - 0.5, 4.0)
    line = fss * 25.4 / 72 * 1.25
    tm = PC.text_mm
    npan, nr, nc = len(panels), len(rows), len(cols)
    chip = 1.5 if colors else 0.0
    chip_gap = 0.7 if colors else 0.0
    row_txt = [labels.get(k, k) for k in rows]
    col_txt = [labels.get(k, k) for k in cols]
    corner = "row: a label"
    cell_w, cell_h = _cell(args.cell_mm)
    if args.print_width_mm is not None and args.print_width_mm <= 0:
        raise UserFixableError("--print-width-mm must be above 0")
    # names never run into each other: a name's font shrinks to the height of its row (the width of its column).
    # The row font sets the width left for the cells, so the two are settled together.
    def fit(ncp):
        """(left, fixed, cell width, cell height, row font) with ncp panels per row of panels."""
        fs_row = fss
        for _ in range(6):
            lab_w = max([tm(s, fs_row) + 1.2 for s in row_txt]
                        + [tm(corner, fss, "italic") - chip - chip_gap + 2.5])
            left = PC.MARGIN + lab_w + chip + chip_gap
            fixed = left + (ncp - 1) * PANEL_GAP + PC.MARGIN
            cw = cell_w
            if args.print_width_mm:
                cw = (args.print_width_mm - fixed) / (ncp * nc)
            elif args.width:
                cw = args.width / (ncp * nc)
            ch = cw if cell_h is None else cell_h
            if cw <= 0:
                break
            new = max(min(fss, ch / NAME_LINE_MM), MIN_NAME_PT)
            if abs(new - fs_row) < 0.02:
                break
            fs_row = new
        return left, fixed, cw, ch, fs_row

    want = getattr(args, "panel_cols", None)
    if want is not None and want < 1:
        raise UserFixableError("--panel-cols must be 1 or more")
    if want:
        ncp = min(int(want), npan)
    elif getattr(args, "by_roi", False) and npan > 2:      # many regions: keep the cells readable
        if args.print_width_mm or args.width:
            ncp = next((n for n in range(npan, 0, -1) if fit(n)[2] >= WRAP_CELL), 1)
        else:
            ncp = min(npan, max(1, int(MAX_ROW_MM // (nc * cell_w))))
    else:
        ncp = npan
    left, fixed, cw, ch, fs_row = fit(ncp)
    if args.print_width_mm and cw < MIN_CELL:
        raise UserFixableError(
            f"--print-width-mm {args.print_width_mm:g}: the row names take {fixed:.0f} mm, which leaves "
            f"{math.floor(max(cw, 0) * 10) / 10:.1f} mm per column for {ncp * nc} columns: make the figure wider, "
            "show fewer labels (--min-share, --rows, --cols) or fewer panels (--band), "
            + ("put the panels below each other (--panel-cols 1), " if ncp > 1 else "") + "or use --label-mode K")
    nrp = -(-npan // ncp)                                      # rows of panels
    fs_col = max(min(fss, cw / NAME_LINE_MM), MIN_NAME_PT)
    if min(fs_row, fs_col) < fss - 0.05:
        log.info("label names are drawn at %.1f pt (rows) and %.1f pt (columns) to fit the %.1f x %.1f mm cells",
                 fs_row, fs_col, cw, ch)
    dmax = float(args.dot_max_mm) if args.dot_max_mm else DOT_FILL * min(cw, ch)
    if dmax <= 0:
        raise UserFixableError("--dot-max-mm must be above 0")
    pan_w, grid_h = nc * cw, nr * ch
    W = fixed + ncp * pan_w
    # a panel title may run over the gap to the next panel, never into its title
    rooms = [pan_w + (PANEL_GAP - 1.0 if (pi + 1) % ncp and pi + 1 < npan else PC.MARGIN - 0.3)
             for pi in range(npan)]
    ptitles, fs_pt, cut_titles = fit_titles([p[0] for p in panels], short_titles, rooms, fss)
    if cut_titles:
        log.info("the panels are too narrow for the window counts in their titles: the titles are the region "
                 "names alone (the caption and the Record have the counts)")
    # ---- the key: three blocks placed side by side, wrapped to the figure width
    size_title = ("share of the row label's neighbours" if share_of == "all"
                  else "share of the row label's other neighbours")
    steps = log_steps(smax, opt.get("min_share")) if args.size_scale == "log1p" else size_steps(smax)
    step_d = [dot_mm(v, smax, dmax, args.size_scale, s0) for v in steps]
    if args.size_scale == "log1p":
        size_title += " (logarithmic)"
    step_txt = [pct(v) for v in steps]
    if capped:
        step_txt[-1] = "≥" + step_txt[-1]
    step_w = [max(d, 1.0) + 0.7 + tm(s_, fss) + 2.2 for d, s_ in zip(step_d, step_txt)]
    size_w = max(tm(size_title, fss), sum(step_w) - 2.2)
    size_h = line + 0.8 + max(max(step_d), line)
    bar_title = "fold over chance (obs/exp)"
    bar_x, bar_w = PC.key_bar(fss)
    col_w = max(tm(bar_title, fss), bar_x + bar_w + tm(fold_labels[-1], fss) / 2)
    col_h = line + 1.0 + 1.5 + 0.8 + line
    kd = min(max(dmax * 0.7, 1.4), 2.6)                       # the sample dots of the third block
    kinds = []
    if self_kind:
        kinds.append(("self", "the label itself: a share, no fold"))
    if share_of == "others" and set(rows) & set(cols):
        kinds.append(("left out", "the label itself: not part of the share"))
    few = "too few pairs for a fold"
    if opt.get("min_regions"):
        few = (f"a fold in fewer than {opt['min_regions']} regions" if opt["min_regions"] > 1
               else "too few pairs for a fold in every region")
    kinds.append(("unsupported", f"{few}: read the size only"))
    # what is on the figure: a cell that the table lacks is 'empty', on the diagonal of a heatmap 'self'
    here = set()
    for _, g_ in panels:
        seen = dict(zip(zip(g_["a"], g_["b"]), g_["kind"]))
        for a_ in rows:
            for b_ in cols:
                k_ = seen.get((a_, b_), "empty")
                here.add("self" if heat and k_ == "empty" and a_ == b_ else k_)
                if k_ == "empty" and a_ == b_:
                    here.add("empty:diagonal")
    mark_d = mark_mm(cw, ch)
    extra = []                                               # entries that the plain dot plot does not have
    square = share_of == "others" and not heat                # the label itself has no share: no dot to colour
    if "self fold" in here:
        null = SELF_NULL_TEXT.get(opt.get("self_null"), str(opt.get("self_null")))
        extra.append(("self fold", ("framed square: a label next to itself (not part of the share), its fold "
                                    f"against another null ({null})") if square else
                      f"in a frame: a label next to itself, against another null ({null})"))
        if square and not here & {"empty:diagonal"}:
            kinds = [k for k in kinds if k[0] != "left out"]
    if heat:
        kinds = [k for k in (("self", "the label itself: no fold"), ("unsupported", few),
                             ("empty", "no pair counted"),
                             ("absent", "white: the label is not in the table below the diagonal"))
                 if k[0] in here]
    if opt.get("mark"):
        sign = "black dot" if heat else "black corner"
        extra.append(("mark", {"ci": f"{sign}: the 95% window interval excludes ×1",
                               "agree": f"{sign}: at least {AGREE_MIN} regions, and at least "
                                        f"{CX.share_text(AGREE_SHARE)} of those with a fold, are on the median's "
                                        "side of ×1"}[opt["mark"]]))
    room = max((args.print_width_mm or 0) - 2 * PC.MARGIN - kd - 0.9, 60.0)
    kinds = [(k, [text]) for k, text in kinds] + [(k, PL.wrap_mm(text, room, fss).split("\n")) for k, text in extra]
    ent_h = [max(len(ls) * line + 0.3, kd + 0.5) for _, ls in kinds]
    kind_w = kd + 0.9 + max([tm(s_, fss) for _, ls in kinds for s_ in ls] or [0.0])
    kind_h = sum(ent_h)
    blocks = [("size", size_w, size_h), ("colour", col_w, col_h), ("kinds", kind_w, kind_h)]
    if heat:
        blocks = blocks[1:]
    if not kinds:
        blocks = blocks[:-1]
    if not args.print_width_mm:
        W = max(W, 2 * PC.MARGIN + max(b[1] for b in blocks))
        if title:
            W = max(W, 2 * PC.MARGIN + min(tm(title, fs) * 1.08, 120.0))
    # a title wider than the figure is broken into lines (bold text is wider than tm measures: 8% is allowed for)
    title_lines = PL.wrap_mm(title, (W - 2 * PC.MARGIN) / 1.02, fs, "bold").split("\n") if title else []
    line_t = fs * 25.4 / 72 * 1.25
    place, x, y, row_h = [], PC.MARGIN, 0.0, 0.0
    for name, w, h in blocks:
        if x > PC.MARGIN and x + w > W - PC.MARGIN + 0.01:
            x, y, row_h = PC.MARGIN, y + row_h + 1.6, 0.0
        place.append((name, x, y))
        x += w + 5.0
        row_h = max(row_h, h)
    key_h = y + row_h
    note = "row: a label; column: a label next to it. Dot size is a share of the row, so it differs both ways."
    notes = [note] if tm(note, fss) <= W - 2 * PC.MARGIN else [
        "row: a label; column: a label next to it.", "Dot size is a share of the row, so it differs both ways."]
    if any(tm(s, fss) > W - 2 * PC.MARGIN for s in notes):
        notes = ["row: a label", "column: a label next to it", "dot size: a share of the row"]
    if heat:
        low = opt.get("lower")
        notes = PL.wrap_mm("row and column: two labels; the cell is the fold of the pair"
                           + (f". Above the diagonal: {low[0]}; below it: {low[1]}." if low
                              else ", the same both ways."), W - 2 * PC.MARGIN, fss).split("\n")
    for s_ in foot:
        notes += PL.wrap_mm(s_, W - 2 * PC.MARGIN, fss).split("\n")
    # ---- vertical layout
    title_h = (len(title_lines) * line_t + 1.2) if title else 0.0
    head_h = line + 0.8                                       # panel titles
    gy = PC.MARGIN + title_h + head_h
    col_h_txt = max(tm(s, fs_col) for s in col_txt)
    below = chip_gap + chip + 0.8 + col_h_txt
    row_block = head_h + grid_h + chip_gap + chip + 1.8      # one row of panels (names go under the last panel)
    gys = [gy + r * row_block for r in range(nrp)]
    ky = gys[-1] + grid_h + below + 2.2
    H = ky + key_h + 1.4 + len(notes) * (line + 0.2) + PC.MARGIN
    fig = plt.figure(figsize=P.mm(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    for i, s_ in enumerate(title_lines):
        ax.text(PC.MARGIN, PC.MARGIN + (i + 0.5) * line_t, s_, fontsize=fs, va="center", ha="left",
                fontweight="bold")
    ax.text(PC.MARGIN, gy - 0.9, corner, fontsize=fss, va="baseline", ha="left", color=PC.DIM_TXT, style="italic")
    for gy in gys:
        for i, k in enumerate(rows):
            yc = gy + (i + 0.5) * ch
            ax.text(left - chip - chip_gap - 0.6, yc, row_txt[i], fontsize=fs_row, va="center", ha="right")
            if colors:
                ax.add_patch(Rectangle((left - chip - chip_gap + 0.1, yc - chip / 2), chip, chip,
                                       fc=colors.get(k, P.MISSING_COLOR), ec=EDGE, lw=0.25))
    n_drawn = {"dot": 0, "self": 0, "unsupported": 0, "empty": 0}
    n_marks = 0
    for pi, (ptitle, g) in enumerate(panels):
        x0 = left + (pi % ncp) * (pan_w + PANEL_GAP)
        gy = gys[pi // ncp]
        C = g.set_index(["a", "b"])
        ax.text(x0, gy - 0.9, ptitles[pi], fontsize=fs_pt, va="baseline", ha="left", fontweight="bold",
                gid=f"panel-title:{pi}")
        for i in range(nr):
            ax.plot([x0, x0 + pan_w], [gy + (i + 0.5) * ch] * 2, color=GRID, lw=0.3, zorder=0)
        for j in range(nc):
            ax.plot([x0 + (j + 0.5) * cw] * 2, [gy, gy + grid_h], color=GRID, lw=0.3, zorder=0)
        ax.add_patch(Rectangle((x0, gy), pan_w, grid_h, fill=False, ec=FRAME, lw=0.4, zorder=1))
        for i, a in enumerate(rows):
            for j, b in enumerate(cols):
                xc, yc = x0 + (j + 0.5) * cw, gy + (i + 0.5) * ch
                r = C.loc[(a, b)] if (a, b) in C.index else None
                kind = "empty" if r is None else r["kind"]
                if heat and kind == "empty" and a == b:
                    kind = "self"
                n_drawn[kind] = n_drawn.get(kind, 0) + 1
                marked = bool(opt.get("mark")) and r is not None and bool(r.get("mark", False)) \
                    and kind in ("dot", "self fold")
                n_marks += int(marked)
                if kind == "self fold":                          # its fold is against another null: framed
                    # (dots, --share-of others: a square smaller than the cell, so that the diagonal does not
                    # outweigh the dots)
                    inset = 0.1 if heat else 0.03 if pd.notna(r["share"]) else 0.2
                    box = ((xc - cw / 2 + inset * cw, yc - ch / 2 + inset * ch), (1 - 2 * inset) * cw,
                           (1 - 2 * inset) * ch)
                    if heat:                                     # a white line under it: seen on a dark cell too
                        ax.add_patch(Rectangle(*box, fill=False, ec="white", lw=1.3, zorder=3.4))
                    ax.add_patch(Rectangle(*box, fill=False, ec=FRAME_SELF, lw=0.5 if heat else 0.4, zorder=3.5,
                                           gid=f"frame:{pi}:{a}:{b}"))
                if heat:
                    fc = (fold_color(float(r["log2fold"]), vl) if kind in ("dot", "self fold")
                          else SELF_FC if kind == "self" else ABSENT_FC if kind == "absent" else NA_FC)
                    ax.add_patch(Rectangle((xc - cw / 2, yc - ch / 2), cw, ch, fc=fc, ec="white", lw=0.3,
                                           zorder=0.6, gid=f"cell:{pi}:{a}:{b}:{kind}"))
                    if kind == "unsupported":
                        h = 0.28 * min(cw, ch)
                        ax.plot([xc - h, xc + h], [yc + h, yc - h], color=HOLLOW_EC, lw=0.4, zorder=3,
                                solid_capstyle="butt")
                    if marked:
                        ax.add_patch(Circle((xc, yc), mark_d / 2, fc=MARK_FC, ec="white", lw=0.3, zorder=4,
                                            gid=f"mark:{pi}:{a}:{b}"))
                    continue
                if marked:        # the cell's top right corner in black: clear of the largest dot, and not a dot
                    cx_, cy_ = xc + cw / 2, yc - ch / 2
                    ax.add_patch(Polygon([(cx_, cy_), (cx_ - mark_d, cy_), (cx_, cy_ + mark_d)], closed=True,
                                         fc=MARK_FC, ec="none", zorder=4, gid=f"mark:{pi}:{a}:{b}"))
                if kind == "empty":
                    if a == b and share_of == "others":      # the label itself is not part of the share
                        ax.add_patch(Rectangle((xc - cw / 2, yc - ch / 2), cw, ch, fc=LEFT_OUT_FC, ec="none",
                                               zorder=0.5))
                    continue
                if kind == "self fold" and not pd.notna(r["share"]):     # --share-of others: no share, a square
                    ax.add_patch(Rectangle(*box, fc=fold_color(float(r["log2fold"]), vl), ec="none", zorder=3,
                                           gid=f"cell:{pi}:{a}:{b}:{kind}"))
                    continue
                rad = dot_mm(float(r["share"]), smax, dmax, args.size_scale, s0) / 2
                if kind in ("dot", "self fold"):
                    ax.add_patch(Circle((xc, yc), rad, fc=fold_color(float(r["log2fold"]), vl), ec=EDGE,
                                        lw=edge_lw(2 * rad),
                                        zorder=3, gid=f"cell:{pi}:{a}:{b}:{kind}"))
                elif kind == "self":
                    ax.add_patch(Circle((xc, yc), rad, fc=SELF_FC, ec=EDGE, lw=edge_lw(2 * rad), zorder=3,
                                        gid=f"cell:{pi}:{a}:{b}:{kind}"))
                else:
                    crossed_ring(ax, xc, yc, rad, limit=0.47 * min(cw, ch))
        for j, b in enumerate(cols):
            xc = x0 + (j + 0.5) * cw
            if colors:
                ax.add_patch(Rectangle((xc - chip / 2, gy + grid_h + chip_gap), chip, chip,
                                       fc=colors.get(b, P.MISSING_COLOR), ec=EDGE, lw=0.25))
            if pi + ncp >= npan:                                 # no panel below this one: the names go here
                ax.text(xc, gy + grid_h + chip_gap + chip + 0.8, col_txt[j], fontsize=fs_col, rotation=90,
                        ha="center", va="top")
    # ---- the key
    for name, kx, dy in place:
        y0 = ky + dy
        if name == "size":
            ax.text(kx, y0 + line * 0.5, size_title, fontsize=fss, va="center")
            yc = y0 + line + 0.8 + max(max(step_d), line) / 2
            x = kx
            for v, d, w in zip(step_txt, step_d, step_w):
                ax.add_patch(Circle((x + max(d, 1.0) / 2, yc), d / 2, fc="#9e9e9e", ec=EDGE, lw=edge_lw(d)))
                ax.text(x + max(d, 1.0) + 0.7, yc, v, fontsize=fss, va="center")
                x += w
        elif name == "colour":
            ax.text(kx, y0 + line * 0.5, bar_title, fontsize=fss, va="center")
            cax = fig.add_axes([(kx + bar_x) / W, 1 - (y0 + line + 1.0 + 1.5) / H, bar_w / W, 1.5 / H])
            sm = plt.cm.ScalarMappable(norm=plt.Normalize(-vl, vl), cmap=plt.get_cmap(P.DIV_CMAP))
            cb = fig.colorbar(sm, cax=cax, orientation="horizontal", ticks=fold_ticks)
            cb.ax.set_xticklabels(fold_labels, fontsize=fss)
            cb.ax.tick_params(length=1.2, width=0.4, pad=0.8)
            cb.outline.set_linewidth(0.4)
        else:
            yk = y0
            for (k, lines_), eh in zip(kinds, ent_h):
                yc = yk + (max(line + 0.3, kd + 0.5) if len(lines_) > 1 else eh) / 2
                sq = ((kx, yc - kd / 2), kd, kd)
                if heat and k == "absent":
                    ax.add_patch(Rectangle(*sq, fc=ABSENT_FC, ec=HOLLOW_EC, lw=0.3))
                elif heat and k in ("self", "unsupported", "empty"):
                    ax.add_patch(Rectangle(*sq, fc=SELF_FC if k == "self" else NA_FC, ec="none"))
                    if k == "unsupported":
                        h = 0.28 * kd
                        ax.plot([kx + kd / 2 - h, kx + kd / 2 + h], [yc + h, yc - h], color=HOLLOW_EC, lw=0.4,
                                solid_capstyle="butt")
                elif k == "self fold":
                    if heat:
                        ax.add_patch(Rectangle(*sq, fc=fold_color(1.2, vl), ec="none"))
                    elif square:
                        ax.add_patch(Rectangle(*sq, fc=fold_color(1.2, vl), ec="none"))
                    else:
                        ax.add_patch(Circle((kx + kd / 2, yc), kd * 0.36, fc=fold_color(1.2, vl), ec=EDGE, lw=0.25))
                    ins = 0.1 * kd if heat else 0.0
                    if heat:
                        ax.add_patch(Rectangle((kx + ins, yc - kd / 2 + ins), kd - 2 * ins, kd - 2 * ins,
                                               fill=False, ec="white", lw=1.3))
                    ax.add_patch(Rectangle((kx + ins, yc - kd / 2 + ins), kd - 2 * ins, kd - 2 * ins, fill=False,
                                           ec=FRAME_SELF, lw=0.5 if heat else 0.4))
                elif k == "mark":
                    if heat:
                        ax.add_patch(Rectangle(*sq, fc=fold_color(1.2, vl), ec="none"))
                        ax.add_patch(Circle((kx + kd / 2, yc), mark_d / 2, fc=MARK_FC, ec="white", lw=0.3))
                    else:                       # a sample cell with its top right corner in black
                        ax.add_patch(Rectangle(*sq, fc="white", ec=FRAME, lw=0.3))
                        m_ = min(mark_d, 0.6 * kd)
                        ax.add_patch(Polygon([(kx + kd, yc - kd / 2), (kx + kd - m_, yc - kd / 2),
                                              (kx + kd, yc - kd / 2 + m_)], closed=True, fc=MARK_FC, ec="none"))
                elif k == "self":
                    ax.add_patch(Circle((kx + kd / 2, yc), kd / 2, fc=SELF_FC, ec=EDGE, lw=0.25))
                elif k == "left out":
                    ax.add_patch(Rectangle((kx, yc - kd / 2), kd, kd, fc=LEFT_OUT_FC, ec="none"))
                else:
                    crossed_ring(ax, kx + kd / 2, yc, kd / 2 * 0.72)
                for li, text in enumerate(lines_):
                    ax.text(kx + kd + 0.9, yc + li * line, text, fontsize=fss, va="center", gid=f"key:{k}")
                yk += eh
    ny = ky + key_h + 1.4
    for i, s in enumerate(notes):
        ax.text(PC.MARGIN, ny + (i + 0.5) * (line + 0.2), s, fontsize=fss, va="center", color=PC.DIM_TXT)
    info = {"cell_mm": [round(cw, 3), round(ch, 3)], "dot_max_mm": round(dmax, 3), "size_max": smax,
            "name_pt": [round(fs_row, 2), round(fs_col, 2)],
            "size_steps": steps, "size_key": step_txt, "cells": n_drawn, "panel_cols": ncp, "panel_rows": nrp, "notes": notes}
    if short_titles:
        info["panel_titles"] = ptitles
    if heat:
        info = {k: v for k, v in info.items() if k not in ("dot_max_mm", "size_max", "size_steps", "size_key")}
    if opt.get("mark"):
        info["marks"] = n_marks
        info["mark_mm"] = round(mark_d, 3)       # the dot's diameter (heatmap), the corner's two sides (dots)
    if opt:
        info["key"] = [" ".join(ls) for _, ls in kinds]
    return fig, W, H, info


def draw_plain(panels, rows, cols, labels, colors, args, title, smax, share_of, capped=False, opt=None,
               short_titles=None):
    """The plain figure (--layout plain, the default): the look of `plot crosstab --style dot`. Every cell with a
    share is a dot (area = the share, colour = the log2 fold clipped at +-opt['vlim'], light grey without a fold),
    grid lines through the dot centres, a thin frame, colour chips, row names at the left (opt['row_labels']: with
    the label's share), column names slanted at 45 degrees under the chips (upright when panels sit side by side),
    and at the right the size key above the colour bar. Nothing else is written on it, unless an option asks for
    a mark, which then gets one line under the colour bar: opt rings (cells with too few pairs as slashed rings),
    mark (ci | agree), frame (the diagonal of self folds in a frame). panels: [(panel title, cells)]; a title
    that is '' is not drawn. Placed in mm from the top-left corner. Returns (fig, W, H, info) as draw().
    opt legend_pos 'lower-left': the figure has no key column; once everything else is drawn, the two keys (and a
    line of text for each mark) are put into the empty corner under the row names (legend_corner.place, opt
    legend_rotate). info['legend_corner'] then says where they went; when they do not fit, the figure is returned
    without keys and info['legend_unplaced'] says why (the caller draws it again with the keys at the right)."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon, Rectangle
    opt = opt or {}
    vl = float(opt.get("vlim") or PC.VL)
    s0 = opt.get("s0") or 0.01
    corner = opt.get("legend_pos") == "lower-left"
    fs = args.font_size
    fss = max(fs - 0.5, 4.0)
    line = fss * 25.4 / 72 * 1.25
    line_t = fs * 25.4 / 72 * 1.25
    pt_mm = 25.4 / 72
    unit = {}

    def tm(s, size, style="normal"):
        """Width of a text in mm: measured once per text (the width is proportional to the font size), since the
        layout of a set width asks for it many times."""
        if (s, style) not in unit:
            unit[(s, style)] = PC.text_mm(s, 10.0, style) / 10.0
        return unit[(s, style)] * size
    npan, nr, nc = len(panels), len(rows), len(cols)
    row_txt = [(opt.get("row_labels") or labels).get(k, k) for k in rows]
    col_txt = [labels.get(k, k) for k in cols]
    cell_w, cell_h = _cell(args.cell_mm, PLAIN_CELL)
    if args.print_width_mm is not None and args.print_width_mm <= 0:
        raise UserFixableError("--print-width-mm must be above 0")
    gap = 0.6                                                 # between names, chips and the grid, mm
    # ---- the two keys, and a line for each mark an option asked for
    size_title = "Neighbour share (%)" if share_of == "all" else "Share of other neighbours (%)"
    if args.size_scale == "log1p":
        size_title += ", log scale"
    shown = np.concatenate([g["share"].to_numpy(dtype=float) for _, g in panels] or [np.zeros(0)])
    steps = key_steps(shown, smax, capped)
    step_txt = [pct(v) for v in steps]
    if capped:
        step_txt[-1] = "≥" + step_txt[-1]
    bar_title = r"log$_2$ fold"
    bar_w, bar_h = BAR_MM
    ticks = [PL.true_minus(f"≤-{vl:g}"), "0", f"≥{vl:g}"]
    here = set()
    for _, g_ in panels:
        here |= set(g_["kind"])
    marks = []
    if opt.get("rings") and "unsupported" in here:
        marks.append(("unsupported", "too few pairs for a fold"))
    if opt.get("frame") and "self fold" in here:
        marks.append(("self fold", "the label itself: another null"))
    if opt.get("mark"):
        marks.append(("mark", {"ci": "95% interval excludes ×1", "agree": "the regions agree"}[opt["mark"]]))
    key_w0 = max(tm(size_title, fs), tm("log2 fold", fs), bar_w + tm(ticks[-1], fss) / 2)

    def key_dots(cw, ch):
        dmax = float(args.dot_max_mm) if args.dot_max_mm else PLAIN_FILL * min(cw, ch)
        d = [dot_mm(v, smax, dmax, args.size_scale, s0) for v in steps]
        w = [max(x, 0.8) + 0.5 + tm(t, fss) + 1.6 for x, t in zip(d, step_txt)]
        return dmax, d, w

    def fit(ncp):
        """The layout with ncp panels per row of panels: names shrink to their row (column), and with a set width
        the cells take what the names and the keys leave. The room the names and the keys take grows with the cell
        (a larger cell has larger names and key dots), so the cell of a set width is searched for, not iterated:
        an iteration swings between two widths when the names are long, and the row names then leave the page."""
        slant = ncp == 1                                      # slanted names of one panel would run under the next

        def at(cw):
            ch = cw if cell_h is None else cell_h
            fs_row = max(min(fss, ch / NAME_LINE_MM), MIN_NAME_PT)
            fs_col = max(min(fss, (0.7071 * cw / pt_mm) if slant else cw / NAME_LINE_MM), MIN_NAME_PT)
            chip = min(1.8, 0.6 * min(cw, ch)) if colors else 0.0
            left = PC.MARGIN + max(tm(s, fs_row) for s in row_txt) + gap + ((chip + gap) if colors else 0.4)
            if slant:                                         # a slanted name reaches to the left of its column
                left = max([left] + [PC.MARGIN + 0.5 + 0.7071 * tm(s, fs_col) - (j + 0.5) * cw
                                     for j, s in enumerate(col_txt)])
            dmax, step_d, step_w = key_dots(cw, ch)
            key_w = max(key_w0, sum(step_w) - 1.6)
            mark_lines = [(k, PL.wrap_mm(t, max(key_w, 30.0) - 3.2, fss).split("\n")) for k, t in marks]
            key_w = max([key_w] + [3.2 + tm(s, fss) for _, ls in mark_lines for s in ls])
            fixed = left + (ncp - 1) * PANEL_GAP + KEY_GAP + key_w + PC.MARGIN
            if corner:                                        # no key column
                fixed = left + (ncp - 1) * PANEL_GAP + PC.MARGIN
            return {"slant": slant, "cw": cw, "ch": ch, "fs_row": fs_row, "fs_col": fs_col, "chip": chip,
                    "left": left, "fixed": fixed, "key_w": key_w, "dmax": dmax, "step_d": step_d,
                    "step_w": step_w, "mark_lines": mark_lines}

        n = ncp * nc
        if args.print_width_mm:
            want_w = float(args.print_width_mm)
            lo = at(MIN_CELL)
            if lo["fixed"] + n * MIN_CELL > want_w:           # too narrow: the caller says so, with these numbers
                lo["cw"] = (want_w - lo["fixed"]) / n
                return lo
            a_, b_ = MIN_CELL, want_w / n
            for _ in range(24):                               # to a thousandth of a mm and better
                mid = (a_ + b_) / 2
                if at(mid)["fixed"] + n * mid > want_w:
                    b_ = mid
                else:
                    a_ = mid
            return at(a_)
        if args.width:
            return at(args.width / n)
        return at(cell_w)

    want = getattr(args, "panel_cols", None)
    if want is not None and want < 1:
        raise UserFixableError("--panel-cols must be 1 or more")
    if want:
        ncp = min(int(want), npan)
    elif getattr(args, "by_roi", False) and npan > 2:         # many regions: keep the cells readable
        if args.print_width_mm or args.width:
            ncp = next((n for n in range(npan, 0, -1) if fit(n)["cw"] >= WRAP_CELL), 1)
        else:
            ncp = min(npan, max(1, int(MAX_ROW_MM // (nc * cell_w))))
    else:
        ncp = npan
    L = fit(ncp)
    cw, ch, left, chip, slant = L["cw"], L["ch"], L["left"], L["chip"], L["slant"]
    fs_row, fs_col, dmax = L["fs_row"], L["fs_col"], L["dmax"]
    if args.print_width_mm and cw < MIN_CELL:
        raise UserFixableError(
            f"--print-width-mm {args.print_width_mm:g}: the names{'' if corner else ' and the keys'} take "
            f"{L['fixed']:.0f} mm, which "
            f"leaves {math.floor(max(cw, 0) * 10) / 10:.1f} mm per column for {ncp * nc} columns: make the figure "
            "wider, show fewer labels (--min-share, --rows, --cols) or fewer panels (--band), "
            + ("put the panels below each other (--panel-cols 1), " if ncp > 1 else "") + "or use --label-mode K")
    if dmax <= 0:
        raise UserFixableError("--dot-max-mm must be above 0")
    if min(fs_row, fs_col) < fss - 0.05:
        log.info("label names are drawn at %.1f pt (rows) and %.1f pt (columns) to fit the %.1f x %.1f mm cells",
                 fs_row, fs_col, cw, ch)
    nrp = -(-npan // ncp)
    pan_w, grid_h = nc * cw, nr * ch
    key_x = left + ncp * pan_w + (ncp - 1) * PANEL_GAP + KEY_GAP
    W = key_x + L["key_w"] + PC.MARGIN
    if corner:
        W = left + ncp * pan_w + (ncp - 1) * PANEL_GAP + PC.MARGIN
    if args.print_width_mm:
        W = float(args.print_width_mm)
    # ---- titles: a line above everything only when one was given for several panels
    rooms = [pan_w + (PANEL_GAP - 1.0 if (pi + 1) % ncp and pi + 1 < npan else
                      PC.MARGIN - 0.3 if corner else KEY_GAP - 1.0)
             for pi in range(npan)]
    ptitles, fs_pt, cut_titles = fit_titles([p[0] for p in panels], short_titles, rooms, fss)
    if cut_titles:
        log.info("the panels are too narrow for the window counts in their titles: the titles are the region "
                 "names alone (the caption and the Record have the counts)")
    title_lines = PL.wrap_mm(title, (W - 2 * PC.MARGIN) / 1.02, fs, "bold").split("\n") if title else []
    title_h = (len(title_lines) * line_t + 0.8) if title_lines else 0.0
    head_h = (line + 0.6) if any(ptitles) else 0.0
    if slant:
        col_h = max(0.7071 * (tm(s, fs_col) + fs_col * pt_mm) for s in col_txt)
    else:
        col_h = max(tm(s, fs_col) for s in col_txt)
    below = (gap + chip if colors else 0.0) + 0.8 + col_h
    row_block = head_h + grid_h + (gap + chip if colors else 0.0) + 1.8
    gys = [PC.MARGIN + 0.4 + title_h + head_h + r * row_block for r in range(nrp)]
    # ---- the keys, from the top of the first panel down
    step_d, step_w = L["step_d"], L["step_w"]
    dots_h = max(max(step_d), line)
    y_dots = gys[0] + line_t + 0.6
    y_bar_title = y_dots + dots_h + 2.6
    y_bar = y_bar_title + line_t + 0.5
    y_marks = y_bar + bar_h + 0.8 + line + 1.6
    kd = 2.2
    mark_h = [max(len(ls) * line + 0.3, kd + 0.5) for _, ls in L["mark_lines"]]
    key_bottom = (y_marks + sum(mark_h)) if marks else (y_bar + bar_h + 0.8 + line)
    H = max(gys[-1] + grid_h + below, key_bottom) + PC.MARGIN
    if corner:
        H = gys[-1] + grid_h + below + PC.MARGIN
    fig = plt.figure(figsize=P.mm(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    for i, s_ in enumerate(title_lines):
        ax.text(PC.MARGIN, PC.MARGIN + (i + 0.5) * line_t, s_, fontsize=fs, va="center", ha="left",
                fontweight="bold", gid="title")
    for gy in gys:
        for i, k in enumerate(rows):
            yc = gy + (i + 0.5) * ch
            ax.text(left - ((chip + 2 * gap) if colors else 0.4), yc, row_txt[i], fontsize=fs_row,
                    va="center", ha="right", gid=f"row-name:{k}")
            if colors:
                ax.add_patch(Rectangle((left - gap - chip, yc - chip / 2), chip, chip,
                                       fc=colors.get(k, P.MISSING_COLOR), ec=EDGE, lw=0.3))
    n_drawn = {"dot": 0, "self": 0, "unsupported": 0, "empty": 0}
    n_marks = 0
    mark_d = mark_mm(cw, ch)
    for pi, (_, g) in enumerate(panels):
        x0 = left + (pi % ncp) * (pan_w + PANEL_GAP)
        gy = gys[pi // ncp]
        C = g.set_index(["a", "b"])
        if ptitles[pi]:
            ax.text(x0, gy - 0.8, ptitles[pi], fontsize=fs_pt, va="baseline", ha="left", gid=f"panel-title:{pi}")
        for i in range(nr):
            ax.plot([x0, x0 + pan_w], [gy + (i + 0.5) * ch] * 2, color=GRID, lw=0.3, zorder=0)
        for j in range(nc):
            ax.plot([x0 + (j + 0.5) * cw] * 2, [gy, gy + grid_h], color=GRID, lw=0.3, zorder=0)
        ax.add_patch(Rectangle((x0, gy), pan_w, grid_h, fill=False, ec=FRAME, lw=0.4, zorder=1))
        for i, a in enumerate(rows):
            for j, b in enumerate(cols):
                xc, yc = x0 + (j + 0.5) * cw, gy + (i + 0.5) * ch
                r = C.loc[(a, b)] if (a, b) in C.index else None
                kind = "empty" if r is None else r["kind"]
                n_drawn[kind] = n_drawn.get(kind, 0) + 1
                marked = bool(opt.get("mark")) and r is not None and bool(r.get("mark", False)) \
                    and kind in ("dot", "self fold")
                n_marks += int(marked)
                if marked:        # the cell's top right corner in black: clear of the largest dot, and not a dot
                    cx_, cy_ = xc + cw / 2, yc - ch / 2
                    ax.add_patch(Polygon([(cx_, cy_), (cx_ - mark_d, cy_), (cx_, cy_ + mark_d)], closed=True,
                                         fc=MARK_FC, ec="none", zorder=4, gid=f"mark:{pi}:{a}:{b}"))
                if kind == "self fold" and opt.get("frame"):
                    ins = 0.03 if pd.notna(r["share"]) else 0.2
                    box = ((xc - cw / 2 + ins * cw, yc - ch / 2 + ins * ch), (1 - 2 * ins) * cw, (1 - 2 * ins) * ch)
                    ax.add_patch(Rectangle(*box, fill=False, ec=FRAME_SELF, lw=0.4, zorder=3.5,
                                           gid=f"frame:{pi}:{a}:{b}"))
                    if not pd.notna(r["share"]):                 # --share-of others: no share, a square
                        ax.add_patch(Rectangle(*box, fc=fold_color(float(r["log2fold"]), vl), ec="none", zorder=3,
                                               gid=f"cell:{pi}:{a}:{b}:{kind}"))
                if r is None or not (pd.notna(r["share"]) and r["share"] > 0):
                    if a == b and share_of == "others" and not (kind == "self fold" and opt.get("frame")):
                        ax.add_patch(Rectangle((xc - cw / 2, yc - ch / 2), cw, ch, fc=LEFT_OUT_FC, ec="none",
                                               zorder=0.5))      # the label itself is not part of the share
                    continue
                rad = dot_mm(float(r["share"]), smax, dmax, args.size_scale, s0) / 2
                if kind == "unsupported" and opt.get("rings"):
                    crossed_ring(ax, xc, yc, rad, limit=0.47 * min(cw, ch))
                    continue
                fc = fold_color(float(r["log2fold"]), vl) if bool(r.get("show_fold", False)) else NOFOLD_FC
                ax.add_patch(Circle((xc, yc), rad, fc=fc, ec=EDGE, lw=edge_lw(2 * rad), zorder=3,
                                    gid=f"cell:{pi}:{a}:{b}:{kind}"))
        for j, b in enumerate(cols):
            xc = x0 + (j + 0.5) * cw
            yb = gy + grid_h
            if colors:
                ax.add_patch(Rectangle((xc - chip / 2, yb + gap), chip, chip,
                                       fc=colors.get(b, P.MISSING_COLOR), ec=EDGE, lw=0.3))
                yb += gap + chip
            if pi + ncp >= npan:                                 # no panel below this one: the names go here
                if slant:                                        # each name ends under its chip
                    ax.text(xc + 0.25 * fs_col * pt_mm, yb + 0.8, col_txt[j], fontsize=fs_col, rotation=45,
                            ha="right", va="top", rotation_mode="anchor", gid=f"col-name:{b}")
                else:
                    ax.text(xc, yb + 0.8, col_txt[j], fontsize=fs_col, rotation=90, ha="center", va="top",
                            gid=f"col-name:{b}")
    placed = unplaced = None
    if corner:
        # ---- the same two keys, in the empty corner under the row names (measured on the drawn figure)
        to_s = lambda v: (dot_mm(float(v), smax, dmax, args.size_scale, s0) / pt_mm) ** 2    # noqa: E731
        keys = [LC.SizeKey(size_title, list(steps), list(step_txt), to_s, edge=EDGE),
                LC.ColorKey(bar_title, plt.get_cmap(P.DIV_CMAP), -vl, vl, [-vl, 0, vl], ticks)]
        sign = {"unsupported": "ring with a slash: ", "self fold": "in a frame: ", "mark": "black corner: "}
        keys += [LC.NoteKey(sign[k] + t) for k, t in marks]
        why = []
        placed = LC.place(fig, keys, corner_of=(left, H - (gys[-1] + grid_h)), rotate=opt.get("legend_rotate"),
                          why=why)
        if placed is None:
            unplaced = LC.NO_ROOM % "; ".join(why)
            if opt.get("legend_rotate") is not None:
                unplaced += f" (only --legend-rotate {opt['legend_rotate']} was tried: without it both ways are)"
    else:
        # ---- the size key above the colour bar, at the right of the panels
        ax.text(key_x, gys[0] + line_t * 0.5, size_title, fontsize=fs, va="center", ha="left", gid="key:size-title")
        x = key_x
        for v, t, d, w in zip(steps, step_txt, step_d, step_w):
            ax.add_patch(Circle((x + max(d, 0.8) / 2, y_dots + dots_h / 2), d / 2, fc="#9e9e9e", ec=EDGE,
                                lw=edge_lw(d), gid=f"key-dot:{v:g}"))
            ax.text(x + max(d, 0.8) + 0.5, y_dots + dots_h / 2, t, fontsize=fss, va="center", ha="left",
                    gid="key:size")
            x += w
        ax.text(key_x, y_bar_title + line_t * 0.5, bar_title, fontsize=fs, va="center", ha="left", gid="key:bar-title")
        cax = fig.add_axes([key_x / W, 1 - (y_bar + bar_h) / H, bar_w / W, bar_h / H])
        sm = plt.cm.ScalarMappable(norm=plt.Normalize(-vl, vl), cmap=plt.get_cmap(P.DIV_CMAP))
        cb = fig.colorbar(sm, cax=cax, orientation="horizontal", ticks=[-vl, 0, vl])
        cb.ax.set_xticklabels(ticks, fontsize=fss)
        cb.ax.tick_params(length=1.6, width=0.4, pad=0.8)
        cb.outline.set_linewidth(0.4)
        yk = y_marks
        for (k, lines_), eh in zip(L["mark_lines"], mark_h):
            yc = yk + (max(line + 0.3, kd + 0.5) if len(lines_) > 1 else eh) / 2
            if k == "unsupported":
                crossed_ring(ax, key_x + kd / 2, yc, kd / 2 * 0.72)
            elif k == "self fold":
                ax.add_patch(Circle((key_x + kd / 2, yc), kd * 0.36, fc=fold_color(1.2, vl), ec=EDGE, lw=0.25))
                ax.add_patch(Rectangle((key_x, yc - kd / 2), kd, kd, fill=False, ec=FRAME_SELF, lw=0.4))
            else:                                                    # a sample cell with its top right corner in black
                ax.add_patch(Rectangle((key_x, yc - kd / 2), kd, kd, fc="white", ec=FRAME, lw=0.3))
                m_ = min(mark_d, 0.6 * kd)
                ax.add_patch(Polygon([(key_x + kd, yc - kd / 2), (key_x + kd - m_, yc - kd / 2),
                                      (key_x + kd, yc - kd / 2 + m_)], closed=True, fc=MARK_FC, ec="none"))
            for li, text in enumerate(lines_):
                ax.text(key_x + kd + 1.0, yc + li * line, text, fontsize=fss, va="center", gid=f"key:{k}")
            yk += eh
    info = {"cell_mm": [round(cw, 3), round(ch, 3)], "dot_max_mm": round(dmax, 3), "size_max": smax,
            "name_pt": [round(fs_row, 2), round(fs_col, 2)], "size_steps": steps, "size_key": step_txt,
            "size_key_mm": [round(d, 4) for d in step_d], "cells": n_drawn, "panel_cols": ncp, "panel_rows": nrp,
            "notes": [], "layout": "plain", "col_rotation": 45 if slant else 90, "vlim": vl,
            "key": [" ".join(ls) for _, ls in L["mark_lines"]]}
    if short_titles:
        info["panel_titles"] = ptitles
    if opt.get("mark"):
        info["marks"] = n_marks
        info["mark_mm"] = round(mark_d, 3)
    if placed is not None:
        info["legend_corner"] = LC.placed_info(placed)
    if unplaced:
        info["legend_unplaced"] = unplaced
    return fig, W, H, info


# ---------------------------------------------------------------------------------------------- caption

def _capped_text(info):
    """What the caption says about shares above the largest dot."""
    c = info.get("capped")
    if not c or not c["n"]:
        return ""
    own = ("the grey dots" if not info.get("self_null") else
           "the framed dots" if info.get("frame", True) else "the dots on the diagonal")
    what = (f"all of them a label next to itself, {own}" if c["n"] == c["n_self"]
            else f"{c['n_self']} of them a label next to itself")
    return (f" or more ({c['n']} larger shares, up to {pct(round(c['max'], 2))}, are drawn with that same dot: "
            f"{what}; `--size-max 1` draws every share to scale)")


def caption(info):
    """The caption, in plain words: what size and colour mean, the band, soft or hard, the null, how many regions
    and windows, what was left out."""
    bands = " and the ".join(band_text(b) for b in info["bands"])
    mode = {"soft": "soft labels (each molecule's probability over its top labels)",
            "hard": "hard labels (one label per 2 µm pixel)"}.get(info["mode"], f"{info['mode']} labels")
    rois = info["rois"]
    heat, median = info.get("style") == "heatmap", info.get("summary") == "median"
    if info["by_roi"]:
        where = f"each of {len(rois)} regions ({', '.join(rois)}), one panel per region"
    elif len(rois) == 1:
        where = f"region {rois[0]}"
    elif median:
        where = (f"{len(rois)} regions ({', '.join(rois)}), every region counting once: a cell's fold is the "
                 "median over the regions of the region's own fold, taken over the regions where the cell has "
                 "enough pairs for a fold (the table beside the figure has that number per cell, n_supported, "
                 "and how many of them are on the median's side of ×1, n_agree)"
                 + (f"; a cell with a fold in fewer than {info['min_regions']} regions is drawn without a fold "
                    f"({info.get('few_regions', 0)} cells)" if info.get("min_regions", 1) > 1 else
                    f"; {info.get('one_region', 0)} cells have a fold in one region only, and show that region's "
                    "fold"))
    else:
        where = (f"{len(rois)} regions put together ({', '.join(rois)}): observed and expected pairs are summed "
                 "over the regions")
        top = info.get("top_region")
        if top:
            where += (f", so a region counts by its number of pairs (the largest, {top[0]}, gives "
                      f"{100 * top[1]:.0f}% of them)")
    null = ("a null fitted inside each window over the full table of labels, in which each label keeps its own "
            "number of neighbours and its pairs with itself are left out" if info["expect"] == "qi"
            else "the earlier neighbourhood-ratio null")
    of = ("all neighbours of the row label (the label itself included)" if info["share_of"] == "all"
          else "the row label's neighbours of other labels (the label itself is left out: its cell is shaded"
               + (", or holds a framed square)" if info.get("self_null") else ")"))
    area = {"linear": "proportional to that share", "sqrt": "proportional to the square root of that share",
            "log1p": f"proportional to log(1 + share / {info.get('size_s0', 1):g}%), a logarithmic scale: a large "
                     "share is drawn much less than proportionally larger than a small one, so compare sizes with "
                     "the key, not by eye"}[info["size_scale"]]
    low = info.get("lower")
    both = ("The colour is the same both ways" if not low else
            f"Above the diagonal and on it the fold is that of {low[0]}, below the diagonal that of {low[1]} (the "
            "fold of a pair is the same both ways, so each half shows every pair once)")
    vl = float(info.get("vlim") or PC.VL)
    plain = info.get("layout") == "plain"
    clip = f"clipped at ×{2 ** -vl:.3g} and ×{2 ** vl:.3g}" + (
        f" (a log2 fold of {PL.true_minus(f'-{vl:g}')} and {vl:g} on the colour bar)" if plain else "")
    heat_parts = [
        f"Which labels sit next to which, within the {bands}, in {where}. Rows and columns are labels; a cell is "
        "the pair of its row label and its column label. Cell colour: fold over chance (observed / expected "
        "number of pairs of the two labels in different 2 µm "
        f"pixels; `cartoagent coloc`, {mode}, {null}), on a log2 scale {clip}, blue below ×1 "
        f"and red above. {both}, and it is the fold alone, without its interval and without how common the "
        "neighbour is: make the call for a pair with `cartoagent coloc calls`.",
    ]
    largest = (f"a share of 100% would fill its cell" if plain and info["size_max"] >= 1 else
               f"the largest dot is a share of {pct(info['size_max'])}{_capped_text(info)}")
    parts = [
        f"Which labels sit next to which, within the {bands}, in {where}. Rows are the label whose neighbourhood "
        f"is described, columns the neighbouring label. Dot size: the share of {of} that are the column label"
        + (" (the median of the regions' shares); " if median else "; ") +
        f"dot area is {area}, and {largest}. "
        "The size is a share of "
        "the row, so the dot of A next to B and the dot of B next to A differ when one label is more common."
        + (" The percentage after a row name is the label's share of the region"
           + (" (the mean over the regions)." if len(rois) > 1 else ".") if info.get("row_share") else ""),
        "Dot colour: fold over chance (observed / expected number of pairs of the two labels in different 2 µm "
        f"pixels; `cartoagent coloc`, {mode}, {null}), on a log2 scale {clip}, blue below ×1 "
        "and red above. The colour is the same both ways, and it is the fold alone, without its interval: make "
        "the call for a pair with `cartoagent coloc calls`. A big pale dot is a common neighbour that is there "
        "because it is common; a small dark red dot is a rare neighbour that is there more often than chance.",
    ]
    if heat:
        parts = heat_parts
    if info.get("self_null"):
        framed = info.get("frame", True)
        parts.append(("Framed cell on the diagonal" if heat else
                      ("Framed square on the diagonal" if framed else "The diagonal (shaded, no dot)")
                      if info["share_of"] == "others" else
                      "Framed dot on the diagonal" if framed else "The dot on the diagonal")
                     + ": a label next to itself. Its fold is measured against another null than the other cells ("
                     + SELF_NULL_TEXT.get(info["self_null"], info["self_null"]) + "; `cartoagent coloc --self`, which `--contacts-table` also runs, "
                     f"null '{info['self_null']}'), so it says how much the label clumps with itself and is not on "
                     "the scale of the other cells. Under that null a fold cannot be larger than about 1 / the "
                     "label's share of the occupied pixels of a window, so a common label has a smaller fold than "
                     "a rare one that clumps as much: compare labels of alike share, and the disk with the ring "
                     "(within the disk nearly every label that fills cells is far above ×1).")
    if info["self_kind"]:
        parts.append(("Darker grey cell" if heat else "Grey dot")
                     + ": a label next to itself; it has " + ("" if heat else "a share but ")
                     + "no fold, because the null leaves a label's pairs with itself out."
                     + (" A table written by `cartoagent coloc --contacts-table` today has that fold, against a "
                        "null of its own, and the diagonal is then coloured." if plain else ""))
    if heat:
        c = info["cells"]
        parts.append(f"Light grey cell with a slash: too few pairs for a fold (fewer than {info['gates'][0]:g} "
                     f"pairs seen, {info['gates'][1]:g} expected or {info['gates'][2]} windows"
                     + (f"), or a fold in fewer than {info['min_regions']} regions" if median
                        and info.get("min_regions", 1) > 1 else " in every region)" if median else ")")
                     + f"; {c.get('unsupported', 0)} of "
                     f"{info['cells_total']} cells. Light grey cell without a slash: no pair of the two labels was "
                     "counted. Labels that keep fully apart show as grey cells, not as dark blue ones.")
    mark = info.get("mark")
    sign = "Black dot" if heat else "Black top right corner of a cell"
    if mark == "ci":
        parts.append(f"{sign}: the 95% window interval of the cell excludes ×1 ({info.get('marks', 0)} cells). "
                     "It is the interval alone, without the further checks of a call (the size of the fold, the "
                     "hard-label run, the number of windows).")
    elif mark == "agree":
        parts.append(f"{sign}: at least {CX.share_text(AGREE_SHARE)} of the regions where the cell has a fold, "
                     f"and at least {AGREE_MIN} regions, have it on the same side of ×1 as the median "
                     f"({info.get('marks', 0)} cells). It is the side alone: regions can agree on a fold that is "
                     "close to ×1.")
    if info.get("lower_absent"):
        parts.append(f"White cells below the diagonal: the table drawn there ({info['lower_absent'][0]}) does not "
                     f"have the label{'s' if len(info['lower_absent'][1]) > 1 else ''} "
                     f"{', '.join(info['lower_absent'][1])}.")
    if not heat:
        parts.append(_ring_text(info))
    if info["ring_and_disk"]:
        parts.append("The ring shares no pixel pair with the disk, and pixels that far apart rarely belong to "
                     "one cell: a colour that is in the disk but not in the ring is contact or mixed labels, one "
                     "that stays is a neighbourhood.")
    w = info["windows"]
    win = f"{w[0]}" if w[0] == w[1] else f"{w[0]} to {w[1]}"
    each = ""
    if info["by_roi"] and info.get("windows_by_roi") and w[0] != w[1]:
        each = ": " + ", ".join(f"{r} {n}" for r, n in info["windows_by_roi"].items())
    parts.append(f"Windows of the null: {win} per region ({info['windows_total']} in all{each}); they are "
                 "neighbouring tiles, not independent samples.")
    left = []
    if info["left_out"]:
        left.append(f"{info['left_out']} of {info['labels_total']} labels are below {pct(info['min_share'])} of "
                    "the region and are not shown; they are counted in the shares and in the null")
    elif info.get("not_shown"):
        left.append(f"{info['not_shown']} of {info['labels_total']} labels are not shown (the rows and columns "
                    "were chosen); they are counted in the shares and in the null")
    if info["has_other"]:
        left.append("the labels the run did not list are one label 'other', counted in the shares and not shown")
    if left:
        parts.append("; ".join(left).capitalize() + ".")
    if info["order"] == "cluster":
        on = "folds" if info.get("cluster_on", "fold") == "fold" else "neighbour shares"
        parts.append(f"Rows and columns are ordered so that labels with alike {on} are side by side."
                     + (" (Alike by correlation.)" if info.get("cluster_metric") == "correlation" else ""))
    if info["names_note"]:
        parts.append(PC.names_sentence(info["names_note"], info.get("ai_names")).strip())
    return " ".join(parts)


def _ring_text(info):
    """The caption's sentence about cells without a fold in the dot plot."""
    few = (f", or a fold in fewer than {info['min_regions']} regions" if info.get("summary") == "median"
           and info.get("min_regions", 1) > 1 else "")
    if not info.get("rings", True):
        n, total = info["cells"]["unsupported"], info["cells_total"]
        how = ("They are drawn as light grey dots, without a fold" if info.get("summary") == "median" else
               f"They are drawn like every other dot: {info.get('unsupported_with_fold', 0)} with the fold they "
               "have, which is not reliable, the others in light grey because they have none")
        if not n:
            return (f"Every one of the {total} cells drawn has enough pairs for a fold (at least "
                    f"{info['gates'][0]:g} pairs seen, {info['gates'][1]:g} expected and {info['gates'][2]} "
                    "windows). A cell with nothing in it: no pair of the two labels was counted.")
        return (f"Too few pairs for a reliable fold (fewer than {info['gates'][0]:g} pairs seen, "
                f"{info['gates'][1]:g} expected or {info['gates'][2]} windows){few}: {n} of {total} cells. {how}; "
                "the table beside the figure names them (kind 'unsupported'), and `--mark unsupported` draws them "
                "as empty rings with a slash. A cell with nothing in it: no pair of the two labels was counted. "
                f"Two labels that are hardly ever next to each other (fewer than {info['gates'][0]:g} pairs) have "
                "no reliable fold either: labels that keep fully apart show as light grey or pale dots or empty "
                "cells, not always as dark blue dots.")
    return (f"Empty ring with a slash: too few pairs for a fold (fewer than {info['gates'][0]:g} pairs seen, "
            f"{info['gates'][1]:g} expected or {info['gates'][2]} windows){few}: its size can be read, a fold "
            f"cannot. {info['cells']['unsupported']} of {info['cells_total']} cells are such rings. A cell "
            "with nothing in it: no pair of the two labels "
            f"was counted. Two labels that are hardly ever next to each other (fewer than {info['gates'][0]:g} "
            "pairs) have no fold either: labels that keep fully apart show as rings or empty cells, not as "
            "dark blue dots.")


# ---------------------------------------------------------------------------------------------- run

def _saver(args):
    from cartoagent import figures as F

    def save(fig, prefix):
        return F.save_exact(fig, prefix, dpi=args.dpi, formats=("pdf", "png"))
    return save


def run(args):
    PL._start(args)
    if not 0 <= args.min_share < 1:
        raise UserFixableError("--min-share is a share of the region (0 to 1), e.g. 0.01")
    heat = args.style == "heatmap"
    if heat and args.layout == "plain":
        log.warning("--layout plain is the dot plot's; a heatmap is drawn with --layout full")
    plain = not heat and args.layout != "full"
    legend_pos = LC.position(args)       # checked once (and --legend-rotate without lower-left warned about)
    if legend_pos == "lower-left" and not plain:
        log.warning("--legend-pos lower-left moves the two keys of the plain dot plot; %s has its key under the "
                    "panels and is drawn as before", "a heatmap" if heat else "--layout full")
        legend_pos = "right"
    # the size of the largest dot: a share, or 'auto' (size_max None: default_size_max of what is drawn)
    size_max = None
    if args.size_max is None:
        size_max = 1.0 if plain else None
    elif str(args.size_max).strip().lower() != "auto":
        try:
            size_max = float(args.size_max)
        except ValueError:
            size_max = -1.0
        if not 0 < size_max <= 1:
            raise UserFixableError("--size-max is a share (above 0, up to 1), e.g. 0.5, or 'auto'")
    size_scale_given = args.size_scale is not None
    args.size_scale = args.size_scale or ("sqrt" if plain else "linear")
    args.label_mode = args.label_mode or ("members:name" if plain else "K:name")
    row_share = args.row_share or ("region" if plain else "none")
    if not args.vlim > 0:
        raise UserFixableError(f"--vlim is a log2 fold above 0, e.g. 2, got {args.vlim:g}")
    marks = [m.strip().lower() for m in str(args.mark or "").split(",") if m.strip()]
    bad = [m for m in marks if m not in MARKS]
    if bad or len(set(marks) & {"ci", "agree"}) > 1:
        raise UserFixableError(f"--mark takes ci, agree or unsupported (unsupported may be added to one of the "
                               f"other two: ci,unsupported), got '{args.mark}'")
    rings = "unsupported" in marks or not plain          # --layout full always draws the rings
    args.mark = next((m for m in marks if m != "unsupported"), None)
    frame = args.diagonal == "framed"
    if frame:
        args.diagonal = "self"
    if not args.size_s0 > 0:
        raise UserFixableError(f"--size-s0 takes a share in % above 0, got {args.size_s0:g}")
    if args.size_s0 != 1.0 and args.size_scale != "log1p":
        log.warning("--size-s0 sets the bend of --size-scale log1p; not used with --size-scale %s", args.size_scale)
    if heat:
        given = [o for o, on in (("--size-scale", size_scale_given), ("--size-max", args.size_max),
                                 ("--dot-max-mm", args.dot_max_mm), ("--share-of", args.share_of != "all"),
                                 ("--row-share", args.row_share == "region")) if on]
        if given:
            log.warning("%s: a heatmap has no dot sizes, so %s not used", ", ".join(given),
                        "this is" if len(given) == 1 else "these are")
    elif args.lower:
        raise UserFixableError(
            "--lower goes with --style heatmap: the fold of a pair is the same both ways, so each half of the "
            "matrix can show another table. A dot's size is a share of its row, which differs both ways: half a "
            "matrix of dots would hide half of the sizes. Draw two dot plots, or add --style heatmap")
    t = read_contacts(args.inputs, heatmap=heat, diagonal=args.diagonal)
    kind_in, self_null = t.attrs.get("kind", "contacts"), t.attrs.get("self_null")
    if kind_in == "pairs" and args.order == "cluster" and args.cluster_on == "share":
        raise UserFixableError("--cluster-on share: a pairs table has no shares; cluster on the fold, or give "
                               "OUT.contacts.tsv")
    all_rois = list(dict.fromkeys(t["roi"]))
    rois = all_rois
    if args.roi:
        rois = list(dict.fromkeys(PC._split(args.roi)))
        bad = [r for r in rois if r not in all_rois]
        if bad:
            raise UserFixableError(f"--roi: no region {', '.join(bad)} in the table (it has {', '.join(all_rois)})")
    bands = parse_bands(args.band, set(t["radius"]))
    if args.band is None:
        log.info("--band not given: drawing %s", ", ".join(bands))
    if args.by_roi and len(bands) > 1:
        raise UserFixableError("--by-roi draws one panel per region for one band: give one --band, e.g. --band "
                               f"{bands[0]}")
    t = t[t["roi"].isin(rois)]
    pooled = len(rois) > 1 and not args.by_roi                  # several regions in one panel
    median = args.summary == "median" and pooled
    if args.summary == "median" and not pooled:
        log.warning("--summary median: every panel is one region, so there is nothing to take a median over")
    if args.mark == "ci" and pooled:
        raise UserFixableError(
            "--mark ci: regions put together have no interval (an interval is made per region, over its "
            "windows). Give one region (--roi NAME) or one panel per region (--by-roi); or, for the regions "
            "together, use --summary median --mark agree, which marks the cells where the regions agree")
    if args.min_regions is not None and args.min_regions < 1:
        raise UserFixableError("--min-regions is a number of regions, 1 or more")
    if args.min_regions is not None and not median:
        log.warning("--min-regions is used by --summary median with several regions in one panel; not used here")
    min_regions = (args.min_regions or MIN_REGIONS) if median else None
    if median and min_regions > len(rois):
        raise UserFixableError(f"--min-regions {min_regions}: the figure has {len(rois)} regions, so no cell could "
                               "have a fold")
    if args.mark == "agree" and median and len(rois) < AGREE_MIN:
        raise UserFixableError(
            f"--mark agree needs at least {AGREE_MIN} regions: the median is on the side of the majority, so with "
            f"{len(rois)} regions the mark could not tell agreement from chance. Draw one panel per region "
            "(--by-roi) and compare them")
    if args.mark == "agree" and not median:
        raise UserFixableError("--mark agree marks the cells where the regions agree, so it needs several regions "
                               "in one panel and --summary median")
    # ---- the labels
    shares = region_shares(t, rois)
    known = sorted({k for k in shares if k.isdigit()}, key=CX.label_key)
    has_other = any(not k.isdigit() for k in set(t["a"]))
    passing = [k for k in known if shares[k] >= args.min_share]
    rows_k, rows_src = PL.k_list(args.rows, "--rows")
    cols_all = str(args.cols or "").strip().lower() == "all"
    cols_k, cols_src = ([], None) if cols_all else PL.k_list(args.cols, "--cols")
    for opt, ks in (("--rows", rows_k), ("--cols", cols_k)):
        bad = [str(k) for k in ks if str(k) not in known]
        if bad:
            raise UserFixableError(f"{opt}: no label {', '.join(bad)} in the table for these regions (a label "
                                   "below --report-min-share of `cartoagent coloc` is not in it)")
    rows = [str(k) for k in rows_k] or list(passing)
    cols = list(passing) if cols_all else ([str(k) for k in cols_k] or list(rows))
    if not rows or not cols:
        raise UserFixableError(f"no label is at least {args.min_share:g} of the region: lower --min-share or name "
                               "the labels with --rows")
    left_out = len([k for k in known if k not in passing]) if not (rows_k and (cols_k or not cols_all)) else 0
    if left_out:
        log.info("%d of %d labels are below %g of the region and are not shown (--min-share)", left_out,
                 len(known), args.min_share)
    # ---- the panels
    gates = record_gates(args.inputs)
    wu = t.drop_duplicates("roi").set_index("roi")["windows_used"].reindex(rois)
    specs = [(r, bands[0], [r]) for r in rois] if args.by_roi else [(band_text(b), b, rois) for b in bands]

    def cells_of(tab, band, rs, gts):
        """The cells of one panel from one table, with their kind and their mark."""
        g = (panel_median(tab, band, rs, gts, args.share_of, min_regions) if median
             else panel_table(tab, band, rs, gts, args.share_of))
        g = g[g["a"].isin(rows) & g["b"].isin(cols)].copy()
        g["kind"] = [cell_kind(r, args.style) for _, r in g.iterrows()] if len(g) else []
        if args.share_of == "others" and not heat and len(g):      # the label itself has no share, yet a fold
            own = (g["self"].astype(bool) & g["log2fold"].notna() & (g["supported"].fillna(0) > 0)
                   & (g["obs"].fillna(0) > 0))
            g.loc[own, "kind"] = "self fold"
        if args.mark == "ci":            # the interval excludes x1
            g["mark"] = ((g["ci_lo"] > 1) | (g["ci_hi"] < 1)).fillna(False) & g["kind"].isin(["dot", "self fold"])
        elif args.mark == "agree":
            g["mark"] = g["agree"].astype(bool) & g["kind"].isin(["dot", "self fold"])
        # the plain figure colours every dot that has a fold, also one with too few pairs (the table and the
        # caption say which those are); a median over fewer than --min-regions regions is no fold
        g["show_fold"] = g["kind"].isin(["dot", "self fold"]) | (
            (g["kind"] == "unsupported") & g["log2fold"].notna() & (not median))
        return g

    panels = []
    for pkey, band, rs in specs:
        g = cells_of(t, band, rs, gates)
        g["panel"], g["band"], g["regions"] = pkey, band, ",".join(rs)
        ptitle = pkey
        if args.by_roi and pd.notna(wu.get(pkey)):               # how many windows the region's null had
            n_w = int(wu[pkey])
            ptitle = f"{pkey} ({n_w} window{'' if n_w == 1 else 's'})"
        panels.append((ptitle, g))
    short_titles = [pkey for pkey, _, _ in specs] if args.by_roi else None
    top_region = None
    if pooled and not median:                  # which region weighs most in the sums
        w = t[t["radius"] == bands[0]].groupby("roi")["obs"].sum()
        if w.sum() > 0:
            top_region = (str(w.idxmax()), float(w.max() / w.sum()))
            if top_region[1] > TOP_REGION.get(len(rois), TOP_REGION_MANY):
                log.warning("region %s gives %.0f%% of the pairs: the figure of the regions together shows mostly "
                            "that region. Look at --by-roi (one panel per region) before reading it as all of them",
                            top_region[0], 100 * top_region[1])
    how = args.order or ("given" if (rows_k or cols_k) else "cluster")
    if how != "cluster" and (args.cluster_on != "fold" or args.cluster_metric != "euclidean"):
        log.warning("--cluster-on / --cluster-metric are used by --order cluster only; the order is '%s'", how)
    rows, cols = order_labels([g for _, g in panels], rows, cols, how, shares, args.cluster_on, args.cluster_metric)
    lower = None
    if args.lower:                       # the cells below the diagonal come from a second table
        if rows != cols:
            raise UserFixableError("--lower needs the same labels in the same order on the rows and the columns "
                                   "(leave --cols out, or give it the list of --rows)")
        tl = read_contacts([args.lower], heatmap=True, diagonal="blank")
        miss_r = [r for r in rois if r not in set(tl["roi"])]
        miss_b = [b for b in bands if b not in set(tl["radius"])]
        if miss_r or miss_b:
            raise UserFixableError(f"--lower {args.lower}: it has no " + " and no ".join(
                x for x in (f"region {', '.join(miss_r)}" if miss_r else "",
                            f"band {', '.join(miss_b)}" if miss_b else "") if x)
                + ": give the table of the same regions and radii as the first one")
        tl = tl[tl["roi"].isin(rois)]
        gl = record_gates([args.lower])
        mode_l = next(iter(tl["mode"].dropna().astype(str)), "")
        mode_u = next(iter(t["mode"].dropna().astype(str)), "")
        f_up, f_lo = Path(str(args.inputs[0])), Path(str(args.lower))
        if f_up.name == f_lo.name:                # two tables of one name: say them apart by their folders
            f_up, f_lo = (Path(f.absolute().parent.name) / f.name for f in (f_up, f_lo))
        lower = ((f"{mode_u} labels", f"{mode_l} labels") if mode_u and mode_l and mode_u != mode_l
                 else (str(f_up) if f_up.name == f_lo.name else f_up.name,
                       str(f_lo) if f_up.name == f_lo.name else f_lo.name))
        pos = {k: i for i, k in enumerate(rows)}
        absent = sorted(set(rows) - set(tl["a"]) - set(tl["b"]), key=CX.label_key)
        merged = []
        for (ptitle, g), (pkey, band, rs) in zip(panels, specs):
            lo = cells_of(tl, band, rs, gl)
            lo["panel"], lo["band"], lo["regions"] = pkey, band, ",".join(rs)
            up = g[g["a"].map(pos) <= g["b"].map(pos)].assign(table=Path(str(args.inputs[0])).name)
            lo = lo[lo["a"].map(pos) > lo["b"].map(pos)].assign(table=Path(str(args.lower)).name)
            # a label the second table does not have: its cells below the diagonal are not 'no pair counted'
            gone = [(a, b) for a in rows for b in rows if pos[a] > pos[b] and (a in absent or b in absent)
                    and not ((lo["a"] == a) & (lo["b"] == b)).any()]
            if gone:
                add = pd.DataFrame(gone, columns=["a", "b"]).assign(
                    kind="absent", panel=pkey, band=band, regions=",".join(rs), table=Path(str(args.lower)).name)
                add["self"] = False
                if args.mark:
                    add["mark"] = False
                lo = pd.concat([lo, add], ignore_index=True)
            both = pd.concat([up, lo], ignore_index=True)
            both["triangle"] = np.where(both["a"] == both["b"], "diagonal",
                                        np.where(both["a"].map(pos) < both["b"].map(pos), "upper", "lower"))
            merged.append((ptitle, both))
        if absent:
            log.warning("--lower: labels %s are not in %s: their cells below the diagonal are left white",
                        ", ".join(absent), args.lower)
        panels = merged
    drawn = pd.concat([g for _, g in panels], ignore_index=True)
    shown = drawn[~drawn["kind"].isin(["empty", "absent"])]
    top = float(shown["obs" if heat else "share"].max()) if len(shown) else 0.0
    if not top > 0:
        raise UserFixableError("nothing to draw: no pair of the chosen labels was counted in these regions and "
                               "bands")
    smax = 1.0 if heat else (size_max if size_max else default_size_max(shown))
    over = shown[shown["share"] > smax * 1.0001]
    capped = {"n": int(len(over)), "n_self": int(over["self"].astype(bool).sum()),
              "max": float(over["share"].max()) if len(over) else None}
    if not size_max and not heat:
        log.info("the largest dot is a share of %s%s (--size-max sets it: give two figures you compare the same "
                 "value)", pct(smax), f" or more: {capped['n']} larger shares, up to {pct(round(capped['max'], 2))}, "
                 "are drawn with that dot" if capped["n"] else "")
    labels, colors, renamed = label_texts(args, t, list(dict.fromkeys(rows + cols)))
    note = names_note(args, set(rows) | set(cols), renamed, args.inputs)
    mode = next(iter(t["mode"].dropna().astype(str)), "")
    expect = next(iter(t["expect"].dropna().astype(str)), "qi")
    self_kind = bool((drawn["kind"] == "self").any())
    row_labels = None
    if plain and row_share == "region":       # 'K name (5.2%)': the label's share of the region(s)
        row_labels = {k: f"{labels[k]} ({100 * shares.get(k, 0.0):.1f}%)" for k in rows}
    if plain:
        # one panel: its small title names the band (--title replaces it, --title '' removes it); several
        # panels keep their own titles, and a line above them is drawn only when --title gives one
        title = None
        if len(panels) == 1:
            where = rois[0] if len(rois) == 1 else (f"the median of {len(rois)} regions" if median
                                                    else f"{len(rois)} regions")
            short = "" if getattr(args, "_no_title", False) else (args.title or (
                f"{band_text(bands[0])}, {where}" + (" (draft names)" if note else "")))
            if not args.by_roi:
                panels = [(short, panels[0][1])]
        elif args.title:
            title = args.title
    elif args.title:
        title = args.title
    elif getattr(args, "_no_title", False):       # --title '': no title, and no line kept for it
        title = None
    else:
        where = rois[0] if len(rois) == 1 else (f"the median of {len(rois)} regions" if median else
                                                f"{len(rois)} regions" + ("" if args.by_roi else " together"))
        what = band_text(bands[0]) if args.by_roi else "neighbours of each label"
        title = f"{what[0].upper()}{what[1:]}: {where}" + (
            f", {lower[0]} above the diagonal, {lower[1]} below" if lower and lower[0].endswith(" labels")
            else f", {mode} labels" if mode else "") + (" (draft names)" if note else "")
    foot = []
    not_shown = len(set(known) - set(rows) - set(cols))       # with chosen rows and columns
    if left_out:
        foot.append(f"{left_out} of {len(known)} labels are below {pct(args.min_share)} of the region and are not "
                    "shown (--min-share).")
    elif not_shown:
        foot.append(f"{not_shown} of {len(known)} labels are not shown (the rows and columns were chosen).")
    self_fold = bool((drawn["kind"] == "self fold").any())
    opt = {}
    if heat or self_fold or args.mark or args.size_scale == "log1p" or median:
        pos_share = shown.loc[shown["share"] > 0, "share"]
        opt = {"style": args.style, "s0": args.size_s0 / 100.0, "self_null": self_null if self_fold else None,
               "mark": args.mark, "lower": lower, "min_regions": min_regions,
               "min_share": float(pos_share.min()) if len(pos_share) else None}
    if plain:
        opt = {"layout": "plain", "s0": args.size_s0 / 100.0, "mark": args.mark, "rings": rings, "frame": frame,
               "row_labels": row_labels, "vlim": args.vlim}
    elif opt or args.vlim != PC.VL:
        opt["vlim"] = args.vlim
    def make(pos):
        """The figure with the keys at `pos`; with --trim and --print-width-mm laid out again, wider, until what
        is drawn fills the width (trim.relayout). One place for the keys through that search: a fall-back inside
        it would switch layouts between two widths tried, and the width found would be wrong."""
        o = dict(opt, legend_pos=pos, legend_rotate=args.legend_rotate) if pos == "lower-left" else opt
        return T.relayout(args, lambda a: draw(panels, rows, cols, labels, colors, a, title, smax, args.share_of,
                                               self_kind, capped=bool(capped["n"]), foot=foot, opt=o,
                                               short_titles=short_titles))
    fig, W, H, info = make(legend_pos)
    if info.get("legend_unplaced"):          # the keys do not fit the corner: the figure with them at the right
        why = info["legend_unplaced"]
        P.plt.close(fig)
        log.warning("%s", why)
        try:
            fig, W, H, info = make("right")
        except UserFixableError as e:        # neither place for the keys gives a figure of this width
            raise UserFixableError(f"{why}. With the keys at the right: {e}") from e
        info["legend_fallback"] = why
    if min(info["cell_mm"]) < 2.0 and heat:
        log.info("the cells are %.1f mm", math.floor(min(info["cell_mm"]) * 10) / 10)
    elif min(info["cell_mm"]) < 2.0:
        log.warning("the cells are %.1f mm: small dots are hard to read at this size; show fewer labels "
                    "(--min-share, --rows) or fewer panels, make the figure wider%s",
                    math.floor(min(info["cell_mm"]) * 10) / 10,
                    ", or put the panels below each other (--panel-cols 1)" if info["panel_cols"] > 1 else "")
    prefix = PL._out_prefix(args, KIND, str(args.inputs[0]).replace(".contacts.tsv", ".tsv"))
    wins = [int(v) for v in wu.dropna()]
    cap_info = {
        "bands": bands, "rois": rois, "by_roi": bool(args.by_roi), "mode": mode, "expect": expect,
        "share_of": args.share_of, "size_scale": args.size_scale, "size_max": smax,
        "self_kind": self_kind or bool(info["cells"].get("self")),      # also a diagonal the table has no row for
        "lower_absent": (Path(str(args.lower)).name, absent) if args.lower and absent else None,
        "windows_by_roi": {r: int(v) for r, v in wu.dropna().items()},
        "gates": list(gates), "cells": info["cells"], "cells_total": int(sum(info["cells"].values())),
        "ring_and_disk": (not args.by_roi and any(b.startswith("ring:") for b in bands)
                          and any(not b.startswith("ring:") for b in bands)),
        "windows": [min(wins), max(wins)] if wins else [0, 0], "windows_total": int(sum(wins)),
        "left_out": left_out, "not_shown": not_shown, "labels_total": len(known), "min_share": args.min_share, "has_other": has_other,
        "order": how, "names_note": note, "top_region": top_region, "capped": capped,
        "style": args.style, "summary": "median" if median else "sum", "size_s0": args.size_s0,
        "min_regions": min_regions or 1,
        "few_regions": int(((drawn["n_supported"] < (min_regions or 1)) & (drawn["kind"] == "unsupported")
                            & (drawn["n_supported"] > 0)).sum()) if median else 0,
        "one_region": int(((drawn["n_supported"] == 1) & drawn["kind"].isin(["dot", "self fold"])).sum())
        if median else 0,
        # (the plain figure with --share-of others shows no self fold unless --diagonal framed asks for it)
        "self_null": self_null if self_fold and not (plain and args.share_of == "others" and not frame) else None,
        "mark": args.mark, "marks": info.get("marks", 0),
        "lower": lower, "cluster_on": args.cluster_on, "cluster_metric": args.cluster_metric,
        "ai_names": bool(note) and bool(getattr(args, "_ai_names", False)),
        "layout": "plain" if plain else "full", "rings": rings, "frame": frame or not plain, "vlim": args.vlim,
        "row_share": bool(row_labels),
        "unsupported_with_fold": int(((drawn["kind"] == "unsupported") & drawn["show_fold"].astype(bool)).sum())}
    size = {"size_mm": [round(W, 2), round(H, 2)]}
    params = {"bands": bands, "rois": rois, "by_roi": bool(args.by_roi), "rows": rows, "cols": cols, "order": how,
              "share_of": args.share_of, "size_scale": args.size_scale, "min_share": args.min_share,
              "labels_left_out": left_out, "labels_not_shown": not_shown, "mode": mode, "expect": expect, "print_width_mm": args.print_width_mm,
              "shares_above_size_max": capped,
              "font_size": args.font_size, "support": {"min_o": gates[0], "min_e": gates[1], "min_windows": gates[2]},
              "windows_used": {r: int(v) for r, v in wu.dropna().items()}, **info, **size}
    if top_region:
        params["largest_region"] = {"roi": top_region[0], "share_of_pairs": round(top_region[1], 4)}
    params["style"], params["table_kind"] = args.style, kind_in
    for k, v in (("summary", "median" if median else None), ("diagonal_null", self_null if self_fold else None),
                 ("mark", args.mark), ("min_regions", min_regions), ("size_s0_pct", args.size_s0 if args.size_scale == "log1p" else None),
                 ("cluster_on", args.cluster_on if how == "cluster" and args.cluster_on != "fold" else None),
                 ("cluster_metric", args.cluster_metric if how == "cluster" and args.cluster_metric != "euclidean"
                  else None), ("triangles", list(lower) if lower else None)):
        if v is not None:
            params[k] = v
    if not tools.is_dry_run():
        params["also_written"] = [f"{prefix}.tsv", f"{prefix}.caption.md"]
    if note:
        params["names_note"] = note
    inputs = {"files": [{"file": str(f)} for f in args.inputs],
              **{k: v for k, v in (("rows_file", rows_src), ("cols_file", cols_src)) if v}}
    if args.lower:
        inputs["lower"] = {"file": str(args.lower)}
    reading = ("dot area = share of the row label's neighbours; colour = fold over chance (the "
               "same both ways); grey = the label itself (no fold); empty ring with a "
               "slash = too few "
               "pairs for a fold")
    pooling = ("several regions: obs and exp summed over the regions, fold = (obs_ab + obs_ba) "
               "/ (exp_ab + exp_ba), share = obs / row_total of the sums")
    if heat:
        reading = ("cell fill = fold over chance; darker grey = the label itself (no fold); light grey with a "
                   "slash = too few pairs for a fold; light grey = no pair counted")
    params["layout"], params["vlim"] = ("plain" if plain else "full"), args.vlim
    if plain:
        params["row_share"], params["label_mode"] = row_share, args.label_mode
        reading = ("dot area = share of the row label's neighbours; colour = log2 fold over chance (the same both "
                   "ways); light grey = no fold; "
                   + ("empty ring with a slash = too few pairs for a fold" if rings else
                      "a cell with too few pairs for a reliable fold is drawn like any other (kind 'unsupported' "
                      "in the table)"))
    if self_fold and plain and not frame:
        reading += (f"; the diagonal = a label next to itself, against the null '{self_null}' of `coloc`"
                    if args.share_of == "all" else "")
    elif self_fold:
        reading += f"; framed = a label next to itself, against the null '{self_null}' of `coloc --self`"
    if args.mark:
        reading += ("; black dot = " if heat else "; black top right corner of a cell = ") + {"ci": "the 95% window interval excludes x1",
                                       "agree": f"at least {AGREE_MIN} regions, and two thirds of those with a fold, "
                                                "are on the median's side of x1"}[args.mark]
    if median:
        pooling = ("several regions: the median over the regions of each region's own fold, over the regions "
                   "where the cell is supported (n_supported); a cell supported in fewer than "
                   f"{min_regions} regions is drawn without a fold; share = the median of the regions' shares")
    notes = {"reading": reading, "pooling": pooling}
    if legend_pos == "lower-left":           # recorded only when asked for: other Records are as before
        params["legend_pos"] = "lower-left" if info.get("legend_corner") else "right"
        for k in ("legend_corner", "legend_fallback"):
            if info.get(k):
                notes[k] = info[k]
    paths = PL._finish(fig, prefix, args, inputs, params, notes, saver=_saver(args))
    extra = []
    if paths:
        ri, ci = {k: i for i, k in enumerate(rows)}, {k: j for j, k in enumerate(cols)}
        out = drawn.assign(row=drawn["a"].map(ri), col=drawn["b"].map(ci), label_a=drawn["a"].map(labels),
                           label_b=drawn["b"].map(labels), share_of=args.share_of, mode=mode, expect=expect,
                           share_a=drawn["a"].map(shares), share_b=drawn["b"].map(shares))
        order = {p: i for i, (p, _, _) in enumerate(specs)}
        out = out.assign(_p=out["panel"].map(order)).sort_values(["_p", "row", "col"]).drop(columns="_p")
        out = out.rename(columns={"share": "row_share"})
        front = ["panel", "band", "regions", "a", "b", "label_a", "label_b", "row", "col", "kind", "row_share",
                 "share_of", "obs", "row_total", "exp", "fold", "log2fold", "supported", "n_windows", "n_regions",
                 "ci_lo", "ci_hi", "share_a", "share_b", "mode", "expect"]
        # further columns, only when an option that makes them was used (the plain table is as it always was)
        if heat:
            out["kind"] = out["kind"].replace({"dot": "fold"})
        if self_fold:
            out["null"] = np.where(out["kind"] == "self fold", self_null, expect)
            front.append("null")
        if median:
            front += ["n_supported", "n_agree", "agree"]
        if args.mark:
            front.append("mark")
        if lower:                        # the cells below the diagonal are of the second table, and so is their mode
            front += ["triangle", "table"]
            if mode_l:
                out.loc[out["triangle"] == "lower", "mode"] = mode_l
        extra.append(str(write_tsv(out[front], f"{prefix}.tsv")))
        cap = Path(f"{prefix}.caption.md")
        cap.write_text(caption(cap_info) + "\n", encoding="utf-8")
        extra.append(str(cap))
        for e in extra:
            PL.echo(e)
    more = {k: v for k, v in (("style", args.style if heat else None), ("summary", "median" if median else None),
                              ("mark", args.mark), ("marks", info.get("marks")),
                              ("diagonal_null", self_null if self_fold else None),
                              ("legend_pos", params.get("legend_pos")),
                              ("legend_rotate", (info.get("legend_corner") or {}).get("rotate")),
                              ("legend_fallback", info.get("legend_fallback"))) if v is not None}
    written = getattr(args, "_written", None) or [{}]
    if written[-1].get("size_mm"):           # --trim: the size written
        size["size_mm"] = list(written[-1]["size_mm"])
    return PL._result(args, KIND, bands=bands, rois=rois, rows=rows, cols=cols, order=how, size_mm=size["size_mm"],
                      cell_mm=info["cell_mm"], size_max=None if heat else smax, cells=info["cells"],
                      labels_left_out=left_out, **more,
                      table=extra[0] if extra else None, captions=extra[1:], names_note=note,
                      dry_run=tools.is_dry_run())
