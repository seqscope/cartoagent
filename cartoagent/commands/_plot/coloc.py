"""`cartoagent plot coloc`: the grid of one focus label's partners (rows) by regions (columns).

    cartoagent plot coloc OUT.calls.tsv [-d DS] [--rows K,K | --groups 'HEADER:K,K;HEADER:K,K'] [--cols ROI,ROI]
                          [--style calls|fold] [--col-labels 'ROI=TEXT,...'] [--col-rotation DEG]
                          [--na-color HEX] [--estimate-only hatch|grey|fill] [--na-label TEXT] [--transpose]
                          [--color-title TEXT] [--color-ticks fold|log2]
                          [--no-call fill|grey|hatch] [--no-call-color HEX] [--no-call-label TEXT]
                          [--mark-clear outline|dot|none] [--mark-color HEX] [--mark-width-pt PT]
                          [--mark-size-mm MM] [--mark-label TEXT]
                          [--print-width-mm MM] [--cell-mm W[xH]] [--font-size PT] [--title TEXT] -o OUT

Input: OUT.calls.tsv of `cartoagent coloc calls`. Nothing is computed here except counting the calls over the
regions that are shown (cartoagent.coloc.grid_table).
  cell fill        fold over chance (obs/exp) on a log2 colour scale, blue below x1 and red above, clipped at x0.25
                   and x4 (ticks x0.25 x0.5 x1 x2 x4)
  black frame      a clear call
  dot on grey      estimate only (too few windows, no hard-label row, too few pairs for the row to be supported, or
                   the focus label is rare in the region)
  white            not estimated (no row, or the partner is rare in the region)
  right of grid    regions with a clear call / testable regions, for the disk and for the ring, with an arrow for
                   the direction; black = replicated, grey = not
`--style fold` is the simple figure: the fold as the cell fill and nothing else (no frames, no dots, no count
columns, the colour bar under the grid). There a cell that is not estimated has the colour of --na-color, and a cell
that is an estimate only (a fold with too little support for a call) is drawn as --estimate-only says: hatch (the
default: its colour under white stripes), grey (as not estimated) or fill (as any other cell). With grey the key has
one entry for both kinds, "no call" (--na-label words it), and the caption counts and names the cells of each kind.
`--color-title` words the colour bar and `--color-ticks log2` labels it -2 .. 2 instead of x0.25 .. x4 (the same
colours; its title then says log2). `--no-call grey|hatch` sets apart the testable cells without a clear call
(drawn grey, or their colour under grey dots, with a key entry of their own); the default, fill, colours them by
their fold like the clear calls. `--mark-clear outline|dot` sets apart the clear calls without changing any fill:
a frame inside the cell, or a dot at its centre (black on a light fill, white on a dark one), with a key entry
(--mark-label) after the grey ones; the caption then says what the mark means and counts the cells of each group,
as with --no-call. Kinds of cell drawn alike with the same key text share one key entry (the caption
and the Record still count each kind). The calls stay in the tables and the caption. `--transpose` turns that figure: regions as rows, partners as columns (their colour chips
above the columns); the cells are drawn the same way, and the table and the caption say which way it is drawn.
`--trim` with `--print-width-mm` lays either style out again until what is drawn fills the width (cartoagent.trim).
`--style fold` has no `--legend-pos`: its column names are above the grid and its colour bar already sits under the
row names, at the left edge, so there is no empty corner that would make the figure smaller.
Writes OUT.coloc.pdf/.png, OUT.coloc.tsv (the cells and the counts it drew), OUT.coloc.caption.md and
OUT.coloc.plot.provenance.json. The earlier name `plot coexp` is an alias: it draws the same figure and writes
OUT.coexp.* as it always did, so that a notebook written with it stays up to date.

Layout ported from miniagent results/fig3/round5/script/items/figS3_nmj_cooccurrence.py (panel b); PROVENANCE.tsv.
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import coloc as CX, figure_commands as FC, plotting as P, tools, trim as T
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

KIND = "coloc"
ALIASES = ["coexp"]                        # the name before: the same figure, written as OUT.coexp.*
VL = 2.0                                   # colour limit in log2 fold: x0.25 .. x4
FOLD_TICKS = [-2, -1, 0, 1, 2]
FOLD_LABELS = ["≤×0.25", "×0.5", "×1", "×2", "≥×4"]
LOG2_LABELS = ["−2", "−1", "0", "1", "2"]   # --color-ticks log2: the same places, as log2 of the fold
COLOR_TICKS = ("fold", "log2")
NO_CALL = "no call"                        # --estimate-only grey: the one key entry of the two kinds of grey cell
CAPTIONS = ("full", "figure", "none")      # --caption
NAMED_CELLS = 30                           # the caption names at most this many grey cells of a kind
EST_BG = "#e6e6e6"
ABSENT_EC = "#bdbdbd"
DIM_TXT = "#8c8c8c"
MARGIN = 1.0                               # mm around the figure
CELL = (4.2, 2.9)                          # default cell, mm
STYLES = ("calls", "fold")
NA_COLOR = "#dddddd"                       # --style fold: a cell that is not estimated
ESTIMATE_ONLY = ("hatch", "grey", "fill")  # --style fold: how a fold with too little support is drawn
HATCH_MM = 0.8                             # distance between the white stripes of such a cell, mm
HATCH_EC = "#8c8c8c"                       # ... and its thin outline: white stripes do not show on a cell near x1
NO_CALL_MODES = ("fill", "grey", "hatch")  # --style fold: how a testable cell without a clear call is drawn
NO_CALL_KIND = {"fill": "no-call-fill", "grey": "no-call", "hatch": "no-call-hatch"}   # its kind (drawn_as)
NO_CALL_COLOR = "#ebebeb"                  # --no-call grey: lighter than NA_COLOR, darker than the x1 colour
NO_CALL_LABEL = "no clear call"            # its key entry: true of every such cell (not all are 'not significant')
NOT_TESTED = "not tested"                  # the --na-color entry next to it, for the two kinds of untestable cell
DOT_MM = 0.75                              # --no-call hatch: distance between the grey dots, mm
DOT_EC = "#4d4d4d"                         # ... and their colour
MARK_MODES = ("outline", "dot", "none")    # --style fold: how a clear call is set apart (none: not at all)
MARK_COLOR = "#000000"                     # --mark-clear outline: the frame
MARK_WIDTH_PT = 0.8                        # ... its line width, points
MARK_SIZE = 0.45                           # --mark-clear dot: diameter, as a share of the shorter side of a cell
MARK_LABEL = "clear call"                  # its key entry


def register(sub):
    p = sub.add_parser(
        KIND, aliases=ALIASES,
        help="co-localization grid of a focus label's partners by regions: fold over chance, clear calls and how "
             "many regions repeat them",
        description="Draw OUT.calls.tsv of `cartoagent coloc calls`: one row per partner of the focus label, one "
                    "column per region. Fill = fold over chance (observed / expected) on a log2 colour scale, "
                    "clipped at x0.25 and x4. Black frame = clear call; a small dot on grey = estimate only; white "
                    "= not estimated. Right of the grid, 'clear / testable' counts over the regions shown, for the "
                    "disk and for the ring, with an arrow for the direction: black = replicated, grey = not. Also "
                    "writes the .pdf, the table it drew (OUT.coloc.tsv) and a caption. `plot coexp` is the earlier "
                    "name of this command; it still works and writes OUT.coexp.* as before.",
        **FC.help_example("plot coloc"))
    PL._common(p, KIND, in_help="OUT.calls.tsv from `cartoagent coloc calls` (several: different focus labels or "
                                "different regions)",
               out_help="output prefix; writes <out>.coloc.pdf/.png/.tsv/.caption.md and "
                        "<out>.coloc.plot.provenance.json (default: the input without .calls.tsv)")
    for a in p._actions:                       # say which label mode gives the 'K name' of the other print figures
        if a.dest == "label_mode":
            a.help = ("how row labels are shown: K:name (default, '31:Smooth muscle'), members:name gives 'K "
                      "name' ('31 Smooth muscle', the default of `plot dotplot`), name, or K")
    p.add_argument("--focus", metavar="K", help="the focus label, when the table holds several")
    p.add_argument("--rows", metavar="K,K", help="partners to show, in this order (default: all, by id)")
    p.add_argument("--cols", metavar="ROI,ROI", help="regions to show, in this order (default: all, as in the "
                                                     "table); the counts on the right cover the regions shown")
    p.add_argument("--groups", metavar="'HEADER:K,K;HEADER:K,K'",
                   help="row groups with a header line each, e.g. 'replicated:31,5;not replicated:27,8'; sets the "
                        "rows and their order (do not give --rows as well)")
    p.add_argument("--cell-mm", default=None, metavar="W[xH]",
                   help="cell size in mm, width or WIDTHxHEIGHT [4.2x2.9]; with --print-width-mm or --width the "
                        "width follows from that and only the height is used")
    p.add_argument("--print-width-mm", type=float, metavar="MM",
                   help="lay the whole figure out at exactly this printed width, e.g. 89 or 120: the cells widen or "
                        "shrink to fit, and --font-size is in points at that width")
    p.add_argument("--style", choices=STYLES, default="calls",
                   help="calls = the fold with the calls drawn on it: frames, dots and the count columns "
                        "(default); fold = the fold alone as the cell fill, for a small figure (about half a page "
                        "wide with --print-width-mm 90): no frames, no dots, no count columns, the colour bar under "
                        "the grid. The colour alone carries no interval: the calls stay in OUT.calls.tsv, in the "
                        "table written beside the figure and in the caption")
    p.add_argument("--col-labels", metavar="'ROI=TEXT,...'",
                   help="show a region column under another text, e.g. 'infiltrate_01=R1,cortex_02=R2'; the "
                        "regions keep their names in the tables (the drawn table gets a column col_label)")
    p.add_argument("--col-rotation", type=float, default=None, metavar="DEG",
                   help="--style fold: angle of the column names, 0 (upright, read left to right) to 90 (turned, "
                        "read bottom to top), e.g. 45 (default: 0 when every name fits its column, else 90). With "
                        "--transpose these are the partner names")
    p.add_argument("--na-color", default=None, metavar="HEX",
                   help=f"--style fold: fill of a cell that is not estimated [{NA_COLOR}]")
    p.add_argument("--estimate-only", choices=ESTIMATE_ONLY, default=None,
                   help="--style fold: how a cell is drawn that has a fold but too little support for a call "
                        "(too few windows or pairs, no hard-label row, or a rare focus label): hatch = its colour "
                        "under white stripes (default), grey = the --na-color, as a cell that is not estimated, "
                        "fill = as any other cell (the figure then cannot tell it from a supported fold)")
    p.add_argument("--na-label", default=None, metavar="TEXT",
                   help="--style fold: the text of the key entry for the cells in the --na-color (default: 'not "
                        f"estimated'; with --estimate-only grey '{NO_CALL}', since the grey cells are then of two "
                        "kinds: without an estimate, and with an estimate that has too little support for a call; "
                        "the caption says how many cells are of each kind and which)")
    p.add_argument("--caption", choices=CAPTIONS, default=None,
                   help="what the caption written beside the figure (OUT.coloc.caption.md) reports: full = also "
                        "the calls behind the figure (how many cells are clear calls, testable or an estimate "
                        "only, the 95%% intervals, which partners are replicated), whether the figure draws them "
                        "or not (default); figure = only what the figure draws: with --style fold and no cell set "
                        "apart by its call, the fold and its scale, what the grey cells are and which, and that "
                        "no interval, call or test is shown; none = no caption file. The table beside the figure "
                        "keeps every column")
    p.add_argument("--no-call", choices=NO_CALL_MODES, default=None,
                   help="--style fold: how a testable cell without a clear call is drawn (its 95%% interval "
                        "includes ×1, or its fold is small, or the hard-label run has the other sign): fill = "
                        "coloured by its fold like a clear call (default; the figure then cannot tell them apart), "
                        "grey = in --no-call-color, hatch = its colour under grey dots. Grey and hatch give these "
                        "cells a key entry of their own (--no-call-label), and the caption counts the cells of "
                        "each group")
    p.add_argument("--no-call-color", default=None, metavar="HEX",
                   help=f"--style fold with --no-call grey: fill of a testable cell without a clear call "
                        f"[{NO_CALL_COLOR}, lighter than the --na-color]")
    p.add_argument("--no-call-label", default=None, metavar="TEXT",
                   help=f"--style fold with --no-call grey or hatch: the text of their key entry (default: "
                        f"'{NO_CALL_LABEL}', which is true of all of them; some have a 95%% interval that excludes ×1 "
                        "but a small fold or hard labels that disagree). Given the same text and colour as "
                        "--na-label and --na-color, the key has one entry for both, and the caption still counts "
                        "each kind of cell")
    p.add_argument("--mark-clear", choices=MARK_MODES, default=None,
                   help="--style fold: set apart the clear calls with a mark that leaves their fill as it is: "
                        "outline = a frame drawn inside the cell, dot = a small dot at the cell centre, black on a "
                        "light fill and white on a dark one, none = no mark (default). The mark goes on the clear "
                        "calls only, whatever --no-call and --estimate-only say: with --no-call fill every testable "
                        "cell is coloured by its fold and the frame tells the clear calls apart. It gets a key entry "
                        "(--mark-label), and the caption counts the cells of each group")
    p.add_argument("--mark-color", default=None, metavar="HEX",
                   help=f"--style fold with --mark-clear: colour of the mark [outline: {MARK_COLOR}; dot: black or "
                        "white by the fill's lightness, which a colour given here replaces]")
    p.add_argument("--mark-width-pt", type=float, default=None, metavar="PT",
                   help=f"--style fold with --mark-clear outline: line width of the frame in points [{MARK_WIDTH_PT}]")
    p.add_argument("--mark-size-mm", type=float, default=None, metavar="MM",
                   help=f"--style fold with --mark-clear dot: diameter of the dot in mm [{MARK_SIZE:g} of the shorter "
                        "side of a cell, about 1 mm at the default cell height]")
    p.add_argument("--mark-label", default=None, metavar="TEXT",
                   help=f"--style fold with --mark-clear outline or dot: the text of its key entry (default: "
                        f"'{MARK_LABEL}'), e.g. 'significant (clear call)'")
    p.add_argument("--color-title", metavar="TEXT",
                   help="--style fold: title of the colour bar, e.g. \"log₂ fold\" (default: 'fold over chance "
                        "(obs/exp)' and the radius, with 'log₂' in front when --color-ticks log2 is given). "
                        "Subscript and superscript digits are drawn as such in the figure's font (\"log₂ fold\"), "
                        "text between $ signs is drawn as a math formula, and \\n breaks the line")
    p.add_argument("--color-ticks", choices=COLOR_TICKS, default=None,
                   help="--style fold: how the colour bar is labelled: fold = ×0.25, ×0.5, ×1, ×2, ×4 (default); "
                        "log2 = −2, −1, 0, 1, 2, the log2 of the same folds at the same colours. The colours are "
                        "clipped at ×0.25 and ×4 either way")
    p.add_argument("--transpose", action="store_true",
                   help="--style fold: regions as rows and partners as columns (default: partners as rows). The "
                        "partner names, with their colour chips, go above the columns (--col-rotation turns them) "
                        "and the region names to the left; the cells are drawn as before. With --groups the "
                        "partners keep the order of the groups and the group headers are not drawn. The table "
                        "and the caption say which way the figure is drawn. E.g. --style fold --transpose "
                        "--col-rotation 45")
    p.add_argument("--min-estimated", type=int, default=0, metavar="N",
                   help="show only the partners that have a fold (clear, testable or estimate only) in at least N "
                        "of the regions shown, e.g. 1 to leave out the rows that are not estimated anywhere; the "
                        "caption says how many partners were left out [0: every partner]")
    p.set_defaults(func=run)


# ---------------------------------------------------------------------------------------------- helpers

def _split(spec):
    return [t.strip() for t in str(spec).split(",") if t.strip()] if spec else None


def _cell_size(spec):
    if not spec:
        return CELL
    try:
        parts = [float(v) for v in str(spec).lower().split("x")]
        w, h = (parts[0], parts[0] * CELL[1] / CELL[0]) if len(parts) == 1 else parts
    except ValueError:
        raise UserFixableError(f"--cell-mm '{spec}': give a width (4.2) or WIDTHxHEIGHT (4.2x2.9) in mm") from None
    if w <= 0 or h <= 0:
        raise UserFixableError("--cell-mm must be above 0")
    return w, h


def text_mm(s, fs, style="normal"):
    """Width of a text in mm at font size fs (points), in the figure's font."""
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    fam = plt.rcParams["font.sans-serif"][0]
    if not s:
        return 0.0
    try:
        w = TextPath((0, 0), str(s), size=fs, prop=FontProperties(family=fam, style=style)).get_extents().width
    except Exception:   # noqa: BLE001 - a glyph the font lacks: estimate
        w = 0.55 * fs * len(str(s))
    return float(w) * 25.4 / 72 * 1.04


def fold_color(log2fold):
    import matplotlib.pyplot as plt
    v = -VL if log2fold == float("-inf") else float(log2fold)
    return plt.get_cmap(P.DIV_CMAP)((np.clip(v, -VL, VL) + VL) / (2 * VL))


def dataset_ai_names(pal, layer, names):
    """The labels (as text) whose shown name is the AI-generated name of the Catalog (source 'alias_ai' of
    cartoagent.names.resolve: a draft nobody approved), or None when no Dataset was given, so it cannot be told
    here. names: {K as text: the name shown}."""
    try:
        ds = pal.dataset()
        if ds is None:
            return None
        from cartoagent import layers as L
        src = L.resolve(ds, layer).name_sources
    except Exception:   # noqa: BLE001 - never fail a figure over the origin of a name
        return None
    out = set()
    for k, n in names.items():
        if k.isdigit() and int(k) in src:
            name, source, _ = src[int(k)]
            if source == "alias_ai" and str(name) == str(n):
                out.add(k)
    return out


def record_ai_names(tables, follow=2):
    """True when the Record of one of these tables (or of the tables it was made from, `follow` steps back) says
    that the run read AI-generated names of the Catalog (its `names` summary counts the source 'alias_ai'). The
    Record does not say which labels, so this is 'some names may be AI-generated'."""
    import json
    from cartoagent.commands import coloc as CC
    read = []
    for t in tables:
        t = Path(t)
        stem = t.name.split(".pairs.tsv")[0].split(".contacts.tsv")[0].split(".calls.tsv")[0]
        for c in (sorted(t.parent.glob("*.provenance.json")) if t.parent.is_dir() else []):
            try:
                rec = json.loads(c.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(rec, dict):
                continue
            own = c.name in (f"{stem}.{k}.provenance.json"
                             for k in ("coloc", "coexp", "coloc-calls", "coexp-calls"))
            if not own and not any(Path(str(o)).name == t.name for o in rec.get("outputs") or []):
                continue
            for layers in (rec.get("names") or {}).values():
                if isinstance(layers, dict) and any(isinstance(v, dict) and (v.get("source_counts") or {}).get(
                        "alias_ai") for v in layers.values()):
                    return True
            read += CC._record_files(c, rec)
            break
    return record_ai_names(read, follow - 1) if follow > 0 and read else False


def ai_names_note(args, shown, renamed, paths):
    """'draft names' when a label shown (and not renamed from a Names table here) carries the Catalog's
    AI-generated name, else None. With -d the origin of each name is known (dataset_ai_names, kept in
    args._ai_k); without, the Records of the tables are asked. Sets args._ai_names for the caption."""
    ai_k = getattr(args, "_ai_k", None)
    left = {k for k in shown if k.isdigit()} - set(renamed)
    hit = bool(left & ai_k) if ai_k is not None else bool(left) and record_ai_names(paths)
    args._ai_names = hit
    return "draft names" if hit else None


def _labels(args, cells, focus):
    """({partner: text}, {partner: hex or None}, focus text) from the table's names, -d, --names and --colors."""
    layer = str(cells["layer"].dropna().iloc[0]) if "layer" in cells.columns and cells["layer"].notna().any() else None
    names = {}
    if "partner_name" in cells.columns:
        names = dict(zip(cells["partner"].astype(str), cells["partner_name"].astype(str)))
    fname = str(cells["focus_name"].iloc[0]) if "focus_name" in cells.columns else focus
    names[focus] = fname
    colors, renamed = {}, set()
    ids = [k for k in names if k.isdigit()]
    has_colors = bool(getattr(args, "dataset", None) or args.colors)
    if layer and ids and (has_colors or getattr(args, "names", None)):
        pal = PL.Palette(args)
        if has_colors:
            tab = pal.table(layer, ks=[int(k) for k in ids], names={int(k): names[k] for k in ids})
            for k, n, h in zip(tab["K"], tab["name"], tab["hex"]):
                if str(int(k)) in names:
                    names[str(int(k))] = str(n)
                    colors[str(int(k))] = h
            args._ai_k = dataset_ai_names(pal, layer, names)
        overrides = pal.name_override(layer)      # the Names-table rows applied (recorded once by the Palette)
        if not has_colors:
            for k, n in overrides.items():
                if str(int(k)) in names:
                    names[str(int(k))] = str(n)
        renamed = {str(int(k)) for k in overrides}
    elif has_colors and not layer:
        log.warning("the calls table names no layer, so -d / --colors cannot give names or colour chips")

    def lab(k):
        n = names.get(k, k)
        if not k.isdigit():
            return str(k)
        return P.label_text(int(k), None if n == k else n, mode=args.label_mode if n != k else "K",
                            name_genes=args.name_genes)

    return {k: lab(k) for k in names}, colors, lab(focus), renamed


def parse_col_labels(spec, cols):
    """--col-labels 'ROI=TEXT,...' -> {roi: text} for the regions shown."""
    out = {}
    for item in [t for t in str(spec or "").split(",") if t.strip()]:
        roi, eq, text = item.partition("=")
        if not eq or not roi.strip() or not text.strip():
            raise UserFixableError(f"--col-labels '{item.strip()}': give ROI=TEXT, e.g. '{cols[0]}=R1'")
        out[roi.strip()] = text.strip()
    bad = [r for r in out if r not in cols]
    if bad:
        raise UserFixableError(f"--col-labels: no region {', '.join(bad)} among the columns ({', '.join(cols)})")
    return out


def key_bar(fs, labels=None):
    """(left offset, width) in mm of the colour bar of the key at font size fs: wide enough that neighbouring tick
    labels do not touch, and far enough from the left edge that the first one stays inside the figure."""
    tick_w = [text_mm(t, fs) for t in labels or FOLD_LABELS]
    step = max((a + b) / 2 for a, b in zip(tick_w, tick_w[1:])) + 0.9
    return max(2.8, tick_w[0] / 2 + 0.3), max(26.0, step * (len(tick_w) - 1))


def _band_text(label):
    """'15' -> '15 µm disk'; 'ring:15-30' -> '15–30 µm ring'."""
    s = str(label)
    if s.startswith("ring:"):
        return s[5:].replace("-", "–") + " µm ring"
    return f"{s} µm disk"


# ---------------------------------------------------------------------------------------------- drawing

def draw(cells, summ, row_groups, cols, labels, colors, focus_text, args):
    """The figure and its size in mm. Everything is placed in mm from the top-left corner."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Ellipse, Rectangle
    fs = args.font_size
    fss = max(fs - 0.5, 4.0)
    line = fss * 25.4 / 72 * 1.25                        # one text line, mm
    radius = str(cells["radius"].dropna().iloc[0]) if cells["radius"].notna().any() else ""
    ring = str(cells["ring"].dropna().iloc[0]) if "ring" in cells.columns and cells["ring"].notna().any() else None
    shown = [p for _, ps in row_groups for p in ps]
    chip = 1.5 if colors else 0.0
    lab_w = max([text_mm(labels.get(p, p), fss) for p in shown]
                + [text_mm(h, fss, "italic") - chip - 0.9 for h, _ in row_groups if h]) + chip + (0.9 if chip else 0) \
        + 1.6
    col_text = getattr(args, "_col_labels", None) or {}
    head_h = max(text_mm(col_text.get(c, c), fss) for c in cols) + 1.2
    disk_head, ring_head = _band_text(radius), (_band_text(ring) if ring else None)
    col1_w = max([text_mm(disk_head, fss)] + [text_mm(t, fss) for t in summ["disk_text"]]) + 2.5
    col2_w = (max([text_mm(ring_head, fss)] + [text_mm(str(t), fss) for t in summ["ring_text"]]) + 0.5) if ring else 0
    sum_w = max(col1_w + col2_w, text_mm("clear / testable", fss) + 0.5)
    cw, ch = _cell_size(args.cell_mm)
    ncol = len(cols)
    fixed = 2 * MARGIN + lab_w + 1.6 + sum_w
    if args.print_width_mm:
        if args.print_width_mm <= 0:
            raise UserFixableError("--print-width-mm must be above 0")
        cw = (args.print_width_mm - fixed) / ncol
        if cw < 1.5:
            raise UserFixableError(f"--print-width-mm {args.print_width_mm:g}: the labels and the count columns "
                                   f"take {fixed:.0f} mm, which leaves {max(cw, 0):.1f} mm per region: make the "
                                   "figure wider, show fewer regions (--cols) or use a smaller --font-size")
    elif args.width:
        cw = args.width / ncol
    head_extra = line * 2 + 0.8                        # 'clear / testable' above the two column heads
    title = PL.title_of(args, f"neighbours of {focus_text}")      # '' with a blank --title: no line for it
    top = MARGIN + (line + 1.0 if title else 0)
    gy = top + max(head_h, head_extra)
    grp_h = line + 0.5
    grid_h = sum((grp_h if h else 0) + len(ps) * ch for h, ps in row_groups)
    W = fixed + ncol * cw
    # the key: colour bar (left), the three kinds of cell (right of it, or under it when the figure is narrow),
    # and one line about the counts (two when it does not fit)
    bar_title = f"fold over chance (obs/exp), {_band_text(radius)}"
    # the bar and the sample cells grow with the font, so that the tick labels never touch or leave the figure
    bar_x, bar_w = key_bar(fss)
    gh = max(1.8, 0.68 * line)
    gw, dy = gh * 1.45, line + 0.3
    kinds = ["clear call", "estimate only: too few windows or pairs, no hard-label row, or a rare label",
             "not estimated"]
    left_w = max(text_mm(bar_title, fss), bar_x + bar_w + text_mm(FOLD_LABELS[-1], fss) / 2)
    right_w = gw + 0.8 + max(text_mm(k, fss) for k in kinds)
    left_h = line + 1.2 + 1.5 + 0.8 + line
    side = True
    if args.print_width_mm:
        side = 2 * MARGIN + left_w + 4.0 + right_w <= W
    else:
        W = max(W, 2 * MARGIN + left_w + 4.0 + right_w)
    notes = ["right: regions with a clear call / testable regions; ↑ above chance, ↓ below; black = replicated"]
    if text_mm(notes[0], fss) > W - 2 * MARGIN:
        notes = ["right: regions with a clear call / testable regions;", "↑ above chance, ↓ below; black = replicated"]
    key_h = (max(left_h, 3 * dy) if side else left_h + 0.8 + 3 * dy) + 1.2 + len(notes) * dy
    H = gy + grid_h + 2.0 + key_h + MARGIN
    fig = plt.figure(figsize=P.mm(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    gx = MARGIN + lab_w
    C = cells.set_index(["partner", "roi"])
    Srow = summ.set_index("partner")
    sx = gx + ncol * cw + 1.6
    if title:
        ax.text(MARGIN, MARGIN + line * 0.5, title, fontsize=fs, va="center", ha="left", fontweight="bold",
                gid="title:0")
    for j, c in enumerate(cols):
        ax.text(gx + (j + 0.5) * cw, gy - 1.0, col_text.get(c, c), fontsize=fss, rotation=90, ha="center",
                va="bottom")
    ax.text(sx, gy - 1.0 - line, "clear / testable", fontsize=fss, va="baseline")
    ax.text(sx, gy - 1.0, disk_head, fontsize=fss, va="baseline")
    if ring:
        ax.text(sx + col1_w, gy - 1.0, ring_head, fontsize=fss, va="baseline")
    yy = gy
    px, py = 0.06 * cw, 0.08 * ch                       # gap around a cell
    for header, parts in row_groups:
        if header:
            ax.text(MARGIN, yy + grp_h / 2, header, fontsize=fss, va="center", style="italic")
            yy += grp_h
        for i, p in enumerate(parts):
            y0 = yy + i * ch
            yc = y0 + ch / 2
            for j, roi in enumerate(cols):
                x0 = gx + j * cw
                r = C.loc[(p, roi)] if (p, roi) in C.index else None
                status = None if r is None else r["status"]
                l2 = None if r is None or pd.isna(r["log2fold"]) else float(r["log2fold"])
                box = (x0 + px, y0 + py), cw - 2 * px, ch - 2 * py
                if status in (None, "not estimated") or l2 is None:
                    ax.add_patch(Rectangle(*box, fc="white", ec=ABSENT_EC, lw=0.3))
                elif status == "estimate only":
                    ax.add_patch(Rectangle(*box, fc=EST_BG, ec="none"))
                    d = 0.56 * min(cw, ch)
                    ax.add_patch(Ellipse((x0 + cw / 2, yc), d, d, fc=fold_color(l2), ec="none"))
                else:
                    ax.add_patch(Rectangle(*box, fc=fold_color(l2), ec="none"))
                    if status == "clear":
                        ax.add_patch(Rectangle((x0 + 0.14 * cw, y0 + 0.16 * ch), 0.72 * cw, 0.68 * ch, fill=False,
                                               ec="black", lw=0.7))
            tx = MARGIN
            if colors:
                ax.add_patch(Rectangle((tx + 0.2, yc - chip / 2), chip, chip, fc=colors.get(p, P.MISSING_COLOR),
                                       ec=P.INK, lw=0.25))
                tx += chip + 0.9
            ax.text(tx, yc, labels.get(p, p), fontsize=fss, va="center")
            if p in Srow.index:
                s = Srow.loc[p]
                ax.text(sx, yc, s["disk_text"], fontsize=fss, va="center",
                        color="black" if bool(s["replicated"]) else DIM_TXT)
                if ring:
                    ax.text(sx + col1_w, yc, str(s["ring_text"]), fontsize=fss, va="center",
                            color="black" if bool(s["ring_replicated"]) else DIM_TXT)
        yy += len(parts) * ch
    ky = yy + 2.0
    kx = MARGIN + bar_x
    ax.text(MARGIN, ky + line * 0.5, bar_title, fontsize=fss, va="center")
    cax = fig.add_axes([kx / W, 1 - (ky + line + 1.2 + 1.5) / H, bar_w / W, 1.5 / H])
    sm = plt.cm.ScalarMappable(norm=plt.Normalize(-VL, VL), cmap=plt.get_cmap(P.DIV_CMAP))
    cb = fig.colorbar(sm, cax=cax, orientation="horizontal", ticks=FOLD_TICKS)
    cb.ax.set_xticklabels(FOLD_LABELS, fontsize=fss)
    cb.ax.tick_params(length=1.2, width=0.4, pad=0.8)
    cb.outline.set_linewidth(0.4)
    gxk, y1 = (MARGIN + left_w + 4.0, ky + dy * 0.5) if side else (MARGIN, ky + left_h + 0.8 + dy * 0.5)
    ax.add_patch(Rectangle((gxk, y1 - gh / 2), gw, gh, fc=fold_color(1.2), ec="none"))
    ax.add_patch(Rectangle((gxk + 0.1 * gw, y1 - gh / 2 + 0.12 * gh), 0.8 * gw, 0.76 * gh, fill=False, ec="black",
                           lw=0.7))
    ax.add_patch(Rectangle((gxk, y1 + dy - gh / 2), gw, gh, fc=EST_BG, ec="none"))
    ax.add_patch(Ellipse((gxk + gw / 2, y1 + dy), 0.56 * gh, 0.56 * gh, fc=fold_color(1.2), ec="none"))
    ax.add_patch(Rectangle((gxk, y1 + 2 * dy - gh / 2), gw, gh, fc="white", ec=ABSENT_EC, lw=0.3))
    for i, k in enumerate(kinds):
        ax.text(gxk + gw + 0.8, y1 + i * dy, k, fontsize=fss, va="center")
    ny = ky + (max(left_h, 3 * dy) if side else left_h + 0.8 + 3 * dy) + 1.2
    for i, s in enumerate(notes):
        ax.text(MARGIN, ny + (i + 0.5) * dy, s, fontsize=fss, va="center")
    return fig, W, H, {"cell_mm": [round(cw, 3), round(ch, 3)], "radius": radius, "ring": ring}


def fold_kind(status, log2fold, estimate_only="hatch", no_call=None):
    """How `--style fold` draws a cell: 'fold' (the fill is the fold), 'hatch' (the fold under white stripes: an
    estimate only), or 'na' (the na colour: not estimated, or an estimate only with --estimate-only grey). With
    --no-call given, a testable cell without a clear call is 'no-call' (grey: the --no-call-color),
    'no-call-hatch' (the fold under grey dots) or 'no-call-fill' (the fold, as a clear call)."""
    if status in (None, "not estimated") or log2fold is None or pd.isna(log2fold):
        return "na"
    if status == "estimate only":
        return {"hatch": "hatch", "grey": "na", "fill": "fold"}[estimate_only]
    if status == "testable" and no_call:
        return NO_CALL_KIND[no_call]
    return "fold"


def interval_includes_1(row):
    """A testable cell without a clear call: True when its 95% interval includes x1, False when it excludes x1 (the
    fold is small or the hard-label run has the other sign), None when the calls table cannot tell (an earlier
    table without the columns). From the `reason` that `coloc calls` wrote, else from ci_lo, ci_hi and log2fold
    by the rule of cartoagent.coloc.make_calls (the interval must exclude x1 on the side of the fold)."""
    reason = row.get("reason")
    if isinstance(reason, str) and reason.strip():
        toks = [t.strip() for t in reason.split(";")]
        if "ci_includes_1" in toks:
            return True
        if any(t.startswith("|log2|<") or t == "hard_sign_differs" for t in toks):
            return False
    lo, hi, l2 = (row.get(c) for c in ("ci_lo", "ci_hi", "log2fold"))
    if any(v is None or pd.isna(v) for v in (lo, hi, l2)):
        return None
    return not (float(lo) > 1 if float(l2) > 0 else float(hi) < 1)


def call_groups(cells, n_cells):
    """The cells of the figure by call: {'clear call', 'no clear call', 'no clear call, interval includes ×1',
    'no clear call, interval excludes ×1', 'not estimated', 'estimate only'}: counts; the two kinds of 'no clear
    call' are None when the calls table cannot tell them apart. n_cells: the cells drawn (a pair without a row
    in a region is not estimated)."""
    st = cells["status"]
    nc = cells[st == "testable"]
    inc = [interval_includes_1(r) for _, r in nc.iterrows()]
    known = all(v is not None for v in inc)
    out = {"clear call": int((st == "clear").sum()), "no clear call": len(nc),
           "no clear call, interval includes ×1": sum(1 for v in inc if v) if known else None,
           "no clear call, interval excludes ×1": sum(1 for v in inc if v is False) if known else None,
           "estimate only": int((st == "estimate only").sum())}
    out["not estimated"] = n_cells - out["clear call"] - out["no clear call"] - out["estimate only"]
    return out


def min_log2_text(cells):
    """The |log2 fold| a clear call needs, as the `reason` column of the calls table states it ('0.5'), or None."""
    import re
    if "reason" not in cells.columns:
        return None
    for r in cells["reason"].dropna().astype(str):
        m = re.search(r"\|log2\|<([0-9.eE+-]+)", r)
        if m:
            return m.group(1)
    return None


REASON_TEXT = {"no_row": "no row", "unsupported": "too few pairs", "no_hard_row": "no hard-label row"}


def reason_text(reason):
    """The `reason` of a row of the calls table in plain words: 'few_windows(6);no_hard_row' -> 'only 6 windows, no
    hard-label row' ('' when the table gives none)."""
    out = []
    for t in ("" if reason is None or pd.isna(reason) else str(reason)).split(";"):
        name, _, arg = t.strip().partition("(")
        arg = arg.rstrip(")").lstrip("<")
        try:
            if name in REASON_TEXT:
                out.append(REASON_TEXT[name])
            elif name == "few_windows":
                out.append(f"only {int(arg)} windows")
            elif name in ("partner_rare", "focus_rare"):
                out.append(f"{'partner' if name == 'partner_rare' else 'focus label'} under "
                           f"{float(arg) * 100:g}% of the region")
        except ValueError:
            continue
    return ", ".join(out)


def grey_cells(cells, partners, rois):
    """The cells that `--estimate-only grey` draws in the na colour, in two lists of (partner, region, reason in
    plain words): those without an estimate (no row, or the partner is rare in the region) and those that are an
    estimate only (a fold with too little support for a call). Partner by partner, in the order given."""
    C = cells.drop_duplicates(["partner", "roi"]).set_index(["partner", "roi"])
    none, only = [], []
    for p in partners:
        for roi in rois:
            if (p, roi) not in C.index:
                none.append((p, roi, "no row"))
                continue
            r = C.loc[(p, roi)]
            kind = fold_kind(r["status"], r["log2fold"], "grey")
            if kind == "na":
                why = reason_text(r.get("reason"))
                (only if r["status"] == "estimate only" else none).append((p, roi, why))
    return none, only


def _plain(text):
    """A colour bar title as plain text, to measure its width: subscripts and superscripts as digits, no $."""
    return "".join({**PL._SUB, **PL._SUP}.get(ch, ch) for ch in str(text)
                   if ch not in "$\\{}_^").replace("mathregular", "")


def _stripes(ax, box, color="white", step=HATCH_MM, lw=0.45):
    """White stripes at 45 degrees over the rectangle patch `box`, cut at its edge, and a thin grey outline: the
    stripes alone cannot be seen on the almost white cell of a fold near x1."""
    from matplotlib.patches import Rectangle
    x0, y0 = box.get_xy()
    w, h = box.get_width(), box.get_height()
    ax.add_patch(Rectangle((x0, y0), w, h, fill=False, ec=HATCH_EC, lw=0.35, zorder=2.6))
    k = -h
    while k < w:
        ln, = ax.plot([x0 + k, x0 + k + h], [y0 + h, y0], color=color, lw=lw, solid_capstyle="butt", zorder=2.5)
        ln.set_clip_path(box)
        k += step


def _dots(ax, box, color=DOT_EC, step=DOT_MM):
    """Grey dots in a grid over the rectangle patch `box`, cut at its edge: `--no-call hatch`, a mark unlike the
    white stripes of an estimate only."""
    x0, y0 = box.get_xy()
    w, h = box.get_width(), box.get_height()
    nx, ny = max(1, int(w / step)), max(1, int(h / step))
    xs = [x0 + (i + 0.5) * w / nx for i in range(nx)]
    ys = [y0 + (j + 0.5) * h / ny for j in range(ny)]
    ln, = ax.plot([x for x in xs for _ in ys], [y for _ in xs for y in ys], ls="none", marker="o", ms=1.0,
                  mew=0, color=color, zorder=2.5, gid="no-call-dots")
    ln.set_clip_path(box)


def mark_ink(fill):
    """The colour of a dot on a cell of this fill: black on a light fill, white on a dark one, whichever contrasts
    more by the fill's relative luminance (WCAG 2: the two contrasts are equal at 0.179)."""
    from matplotlib.colors import to_rgb

    def lin(v):
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in to_rgb(fill))
    return "#000000" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 else "#ffffff"


def _mark(ax, box, mode, color, width_pt, size_mm, gid):
    """The mark of a clear call on the rectangle patch `box`: a frame drawn inside it (its line does not reach out
    of the box, so the frames of neighbouring cells never touch and the cell keeps its size), or a dot at its
    centre. Returns the patch."""
    from matplotlib.patches import Ellipse, Rectangle
    x0, y0 = box.get_xy()
    w, h = box.get_width(), box.get_height()
    if mode == "outline":
        t = min(width_pt * 25.4 / 72, 0.45 * min(w, h))          # the line, mm: drawn on the middle of its width
        patch = Rectangle((x0 + t / 2, y0 + t / 2), w - t, h - t, fill=False, ec=color or MARK_COLOR, lw=width_pt,
                          joinstyle="miter", zorder=2.7, gid=gid, snap=False)   # snapped, a pixel of fill shows
    else:
        patch = Ellipse((x0 + w / 2, y0 + h / 2), size_mm, size_mm, ec="none",
                        fc=color or mark_ink(box.get_facecolor()), zorder=2.7, gid=gid)
    ax.add_patch(patch)
    return patch


KEY_LOOK_TEXT = {"stripes": "the fold under white stripes", "dots": "the fold under grey dots"}
KEY_OPTIONS = {"na": ("--na-label", "--na-color"), "no-call": ("--no-call-label", "--no-call-color"),
               "no-call-hatch": ("--no-call-label", "--no-call"), "hatch": (None, "--estimate-only")}


def merge_key(key, look):
    """The key of `--style fold` with one line per distinct (fill colour, pattern, text), in the order of `key`:
    key is [(kind, text)], look(kind) gives (fill colour, pattern or None). Returns [(kinds, text)]. Two lines that
    look alike but read differently stay apart (a warning says so); one text on two looks is a UserFixableError."""
    from matplotlib.colors import to_hex
    norm = {k: (to_hex(look(k)[0]), look(k)[1]) for k, _ in key}
    out, warned = [], False
    for k, text in key:
        same = next((i for i, (ks, t) in enumerate(out) if t == text and norm[ks[0]] == norm[k]), None)
        if same is not None:
            out[same] = (out[same][0] + (k,), text)
            continue
        for ks, t in out:
            a, b = ks[0], k
            if t == text:
                labels = " and ".join(dict.fromkeys(o for o in (KEY_OPTIONS[a][0], KEY_OPTIONS[b][0]) if o))
                looks = " or ".join(dict.fromkeys((KEY_OPTIONS[a][1], KEY_OPTIONS[b][1])))
                desc = lambda k_: KEY_LOOK_TEXT.get(norm[k_][1]) or f"filled {norm[k_][0]}"   # noqa: E731
                raise UserFixableError(
                    f"two key entries read '{text}' but their cells are drawn differently ({desc(a)}, {desc(b)}): "
                    + (f"give {labels} different texts, or " if labels else "")
                    + f"draw them alike with {looks}")
            if norm[ks[0]] == norm[k] and not warned:
                warned = True
                log.warning("two key entries look the same (%s) but read '%s' and '%s': a reader cannot tell "
                            "those cells apart; give them one text to draw one entry, or change %s",
                            KEY_LOOK_TEXT.get(norm[k][1]) or f"filled {norm[k][0]}", t, text,
                            " or ".join(dict.fromkeys((KEY_OPTIONS[a][1], KEY_OPTIONS[b][1]))))
        out.append(((k,), text))
    return out


def draw_fold(cells, summ, row_groups, cols, labels, colors, focus_text, args):
    """`--style fold`: the fold over chance as the cell fill and nothing else; the colour bar and at most two key
    lines under the grid. Everything is placed in mm from the top-left corner. Returns (fig, W, H, info).
    args.transpose: regions as rows and partners as columns (their chips above the columns, group headers not
    drawn); below, 'rows' and 'columns' are those of the figure as drawn."""
    import math
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    fs = args.font_size
    fss = max(fs - 0.5, 4.0)
    line = fss * 25.4 / 72 * 1.25
    radius = str(cells["radius"].dropna().iloc[0]) if cells["radius"].notna().any() else ""
    ring = str(cells["ring"].dropna().iloc[0]) if "ring" in cells.columns and cells["ring"].notna().any() else None
    na = args.na_color or NA_COLOR
    est = args.estimate_only or ESTIMATE_ONLY[0]
    nc = getattr(args, "no_call", None)                     # None: not given (drawn as fill, nothing recorded)
    nc_color = getattr(args, "no_call_color", None) or NO_CALL_COLOR
    nc_label = getattr(args, "no_call_label", None)
    mark = getattr(args, "mark_clear", None)
    mark = None if mark == "none" else mark                 # None: no mark (nothing recorded)
    mark_color = getattr(args, "mark_color", None)
    mark_w = getattr(args, "mark_width_pt", None) or MARK_WIDTH_PT
    mark_label = getattr(args, "mark_label", None)
    shown = [p for _, ps in row_groups for p in ps]
    col_text = getattr(args, "_col_labels", None) or {}
    tr = bool(getattr(args, "transpose", False))
    if tr:                          # rows: the regions; columns: the partners, a chip above each
        r_groups, r_text = [(None, list(cols))], {c: col_text.get(c, c) for c in cols}
        c_keys, ctxt = shown, [labels.get(p, p) for p in shown]
        chip, c_chip = 0.0, (1.5 if colors else 0.0)
    else:
        r_groups, r_text = row_groups, labels
        c_keys, ctxt = cols, [col_text.get(c, c) for c in cols]
        chip, c_chip = (1.5 if colors else 0.0), 0.0
    r_keys = [k for _, ks in r_groups for k in ks]
    lab_w = max([text_mm(r_text.get(p, p), fss) for p in r_keys]
                + [text_mm(h, fss, "italic") - chip - 0.9 for h, _ in r_groups if h]) + chip + (0.9 if chip else 0) \
        + 1.6
    cw_txt = [text_mm(t, fss) for t in ctxt]
    ncol = len(c_keys)
    cw, ch = _cell_size(args.cell_mm)
    if args.print_width_mm is not None and args.print_width_mm <= 0:
        raise UserFixableError("--print-width-mm must be above 0")
    rot = args.col_rotation
    if rot is not None and not 0.0 <= rot <= 90.0:
        raise UserFixableError(f"--col-rotation takes an angle from 0 to 90 degrees, got {rot:g}")

    def width(rot):
        """(cell width, the room right of the grid that slanted names need) for an angle."""
        over, w = 0.0, cw
        for _ in range(4):
            fixed = 2 * MARGIN + lab_w + over
            if args.print_width_mm:
                w = (args.print_width_mm - fixed) / ncol
            elif args.width:
                w = args.width / ncol
            if w <= 0 or rot in (0.0, 90.0):
                break
            c = math.cos(math.radians(rot))
            over = max(0.0, max((j + 0.5) * w + t * c + 0.4 for j, t in enumerate(cw_txt)) - ncol * w)
        return w, over

    if rot is None:                 # upright when every name fits its column, else turned
        rot = 0.0 if max(cw_txt) <= width(0.0)[0] - 0.6 else 90.0
    cw, over = width(rot)
    fixed = 2 * MARGIN + lab_w + over
    if args.print_width_mm and cw < 1.5:
        raise UserFixableError(f"--print-width-mm {args.print_width_mm:g}: the row names take {fixed:.0f} mm, "
                               f"which leaves {max(cw, 0):.1f} mm per {'partner' if tr else 'region'}: make the "
                               f"figure wider, show fewer {'partners (--rows)' if tr else 'regions (--cols)'}, use "
                               + ("--col-labels for shorter region names" if tr else "--label-mode K")
                               + " or a smaller --font-size")
    if rot == 0.0 and max(cw_txt) > cw - 0.2:
        log.warning("--col-rotation 0: the column names are wider than the %.1f mm columns and run into each "
                    "other; use %s for shorter names, or --col-rotation 45 or 90", cw,
                    "--label-mode K" if tr else "--col-labels")
    sin, cos = math.sin(math.radians(rot)), math.cos(math.radians(rot))
    c_chip_h = (c_chip + 0.6) if c_chip else 0.0          # the chips between the column names and the grid
    head_h = (line if rot == 0.0 else max(cw_txt) * sin + 0.72 * line * cos) + 1.2 + c_chip_h
    title = f"neighbours of {focus_text}" if args.title is None else str(args.title).strip()
    grp_h = line + 0.5
    grid_h = sum((grp_h if h else 0) + len(ps) * ch for h, ps in r_groups)
    W = fixed + ncol * cw
    # ---- the key: the colour bar under the grid, then one line per kind of cell that is not a plain fold
    kinds_here = [fold_kind(s_, l_, est, nc) for s_, l_ in zip(cells["status"], cells["log2fold"])]
    n_cells = len(shown) * len(cols)
    count = {k: kinds_here.count(k) for k in ("fold", "hatch", "na") + ((NO_CALL_KIND[nc],) if nc else ())}
    count["na"] += n_cells - len(kinds_here)                 # a pair without a row in a region
    est_n = int((cells["status"] == "estimate only").sum())
    key = []
    na_label = getattr(args, "na_label", None)
    if na_label is not None and not str(na_label).strip():
        raise UserFixableError("--na-label needs a text, e.g. --na-label 'not estimated'")
    if nc_label is not None and not str(nc_label).strip():
        raise UserFixableError(f"--no-call-label needs a text, e.g. --no-call-label '{NO_CALL_LABEL}'")
    if mark_label is not None and not str(mark_label).strip():
        raise UserFixableError(f"--mark-label needs a text, e.g. --mark-label '{MARK_LABEL}'")
    two_kinds = est == "grey" and bool(est_n)                # grey cells with and without an estimate
    nc_key = nc in ("grey", "hatch") and bool(count[NO_CALL_KIND[nc]])
    if nc_key:                                               # the testable cells without a clear call
        key.append((NO_CALL_KIND[nc], str(nc_label).strip() if nc_label else NO_CALL_LABEL))
    if count["hatch"]:
        key.append(("hatch", "estimate only: too little support for a call"))
    if count["na"]:                                          # beside "no clear call", "no call" would read alike
        key.append(("na", str(na_label).strip() if na_label else (NOT_TESTED if nc_key else NO_CALL) if two_kinds
                    else "not estimated"))

    def look(k):                    # (fill, pattern) of the key sample of a kind, as its cells are drawn
        return (na if k == "na" else nc_color if k == "no-call" else fold_color(1.2),
                {"hatch": "stripes", "no-call-hatch": "dots"}.get(k))
    key = merge_key(key, look)      # one line per distinct (fill, pattern, text)
    n_clear = int(((cells["status"] == "clear") & cells["log2fold"].notna()).sum())
    if mark and n_clear:            # the mark: an entry of its own after the grey ones, never merged with another
        key.append((("mark",), str(mark_label).strip() if mark_label else MARK_LABEL))
    ticks = getattr(args, "color_ticks", None) or COLOR_TICKS[0]
    tick_labels = LOG2_LABELS if ticks == "log2" else FOLD_LABELS
    color_title = getattr(args, "color_title", None)
    bar_title = f"fold over chance (obs/exp), {_band_text(radius)}"
    if color_title is not None:                              # as given; a blank one leaves the line out
        bar_lines = [s_.strip() for s_ in str(color_title).replace("\\n", "\n").split("\n") if s_.strip()]
    else:                                                    # with log2 ticks the title says log2 as well
        bar_lines = ["log₂ " + bar_title if ticks == "log2" else bar_title]
    bar_x, bar_w = key_bar(fss, tick_labels)
    left_w = max([text_mm(_plain(s_), fss) for s_ in bar_lines]
                 + [bar_x + bar_w + text_mm(tick_labels[-1], fss) / 2])
    bar_top = len(bar_lines) * line                          # the title lines above the colour bar
    left_h = bar_top + 1.2 + 1.5 + 0.8 + line
    gh = max(1.8, 0.68 * line)
    gw, dy = gh * 1.45, line + 0.3
    if not args.print_width_mm:
        W = max(W, 2 * MARGIN + left_w, 2 * MARGIN + min(text_mm(title, fs) * 1.08, 120.0))
    room = W - 2 * MARGIN
    # a title wider than the figure goes on several lines; a blank one (--title '') takes no room
    line_t = line                       # as the one title line of the calls style
    title_lines = PL.wrap_mm(title, room / 1.02, fs, "bold").split("\n") if title else []
    gy = MARGIN + (len(title_lines) * line_t + 1.0 if title_lines else 0.0) + head_h
    side = bool(key) and left_w + 4.0 + gw + 0.8 + max(text_mm(k[1], fss) for k in key) <= room
    key_room = (room - left_w - 4.0 if side else room) - gw - 0.8
    key_lines = [(k, PL.wrap_mm(text, key_room, fss).split("\n")) for k, text in key]
    key_h = sum(len(ls) for _, ls in key_lines) * dy
    H = gy + grid_h + 1.6 + (max(left_h, key_h) if side else left_h + (0.8 + key_h if key else 0)) + MARGIN
    fig = plt.figure(figsize=P.mm(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    gx = MARGIN + lab_w
    for i, s_ in enumerate(title_lines):
        ax.text(MARGIN, MARGIN + (i + 0.5) * line_t, s_, fontsize=fs, va="center", ha="left", fontweight="bold",
                gid=f"title:{i}")
    for j, t in enumerate(ctxt):
        xc = gx + (j + 0.5) * cw
        if c_chip:
            ax.add_patch(Rectangle((xc - c_chip / 2, gy - 0.5 - c_chip), c_chip, c_chip,
                                   fc=colors.get(c_keys[j], P.MISSING_COLOR), ec=P.INK, lw=0.25,
                                   gid=f"col-chip:{c_keys[j]}"))
        if rot in (0.0, 90.0):
            ax.text(xc, gy - 1.0 - c_chip_h, t, fontsize=fss, rotation=rot, ha="center", va="bottom",
                    gid=f"col:{c_keys[j]}")
        else:
            ax.text(xc - 0.3, gy - 0.9 - c_chip_h, t, fontsize=fss, rotation=rot, rotation_mode="anchor", ha="left",
                    va="bottom", gid=f"col:{c_keys[j]}")
    C = cells.set_index(["partner", "roi"])
    px, py = 0.06 * cw, 0.08 * ch
    yy = gy
    marked = 0
    if mark == "dot" and getattr(args, "mark_size_mm", None) and args.mark_size_mm > min(cw - 2 * px, ch - 2 * py):
        log.warning("--mark-size-mm %g: the dot is larger than the %.1f x %.1f mm cells and covers their colour; "
                    "give a smaller size, or leave it out (%g of the shorter side of a cell)", args.mark_size_mm,
                    cw - 2 * px, ch - 2 * py, MARK_SIZE)
    for header, parts in r_groups:
        if header:
            ax.text(MARGIN, yy + grp_h / 2, header, fontsize=fss, va="center", style="italic")
            yy += grp_h
        for i, rk in enumerate(parts):
            y0 = yy + i * ch
            yc = y0 + ch / 2
            for j, ck in enumerate(c_keys):
                x0 = gx + j * cw
                p, roi = (ck, rk) if tr else (rk, ck)
                r = C.loc[(p, roi)] if (p, roi) in C.index else None
                l2 = None if r is None or pd.isna(r["log2fold"]) else float(r["log2fold"])
                kind = fold_kind(None if r is None else r["status"], l2, est, nc)
                box = Rectangle((x0 + px, y0 + py), cw - 2 * px, ch - 2 * py, ec="none",
                                fc=na if kind == "na" else nc_color if kind == "no-call" else fold_color(l2),
                                gid=f"cell:{p}:{roi}:{kind}")
                ax.add_patch(box)
                if kind == "hatch":
                    _stripes(ax, box)
                elif kind == "no-call-hatch":
                    _dots(ax, box)
                if mark and kind != "na" and r["status"] == "clear":
                    d = getattr(args, "mark_size_mm", None) or MARK_SIZE * min(cw, ch)
                    _mark(ax, box, mark, mark_color, mark_w, d, f"mark:{p}:{roi}")
                    marked += 1
            tx = MARGIN
            if chip:
                ax.add_patch(Rectangle((tx + 0.2, yc - chip / 2), chip, chip, fc=colors.get(rk, P.MISSING_COLOR),
                                       ec=P.INK, lw=0.25))
                tx += chip + 0.9
            ax.text(tx, yc, r_text.get(rk, rk), fontsize=fss, va="center", gid=f"row:{rk}")
        yy += len(parts) * ch
    ky = yy + 1.6
    for i, s_ in enumerate(bar_lines):
        ax.text(MARGIN, ky + (i + 0.5) * line, PL.math_text(s_), fontsize=fss, va="center", gid=f"bar-title:{i}")
    cax = fig.add_axes([(MARGIN + bar_x) / W, 1 - (ky + bar_top + 1.2 + 1.5) / H, bar_w / W, 1.5 / H])
    sm = plt.cm.ScalarMappable(norm=plt.Normalize(-VL, VL), cmap=plt.get_cmap(P.DIV_CMAP))
    cb = fig.colorbar(sm, cax=cax, orientation="horizontal", ticks=FOLD_TICKS)
    cb.ax.set_xticklabels(tick_labels, fontsize=fss)
    cb.ax.tick_params(length=1.2, width=0.4, pad=0.8)
    cb.outline.set_linewidth(0.4)
    kx, y1 = (MARGIN + left_w + 4.0, ky + dy * 0.5) if side else (MARGIN, ky + left_h + 0.8 + dy * 0.5)
    for ks, lines_ in key_lines:
        k, gid = ks[0], "+".join(ks)                         # a merged line: its kinds look alike
        if k == "mark":             # an empty box framed as a clear call, or a coloured one with the dot
            box = Rectangle((kx, y1 - gh / 2), gw, gh, ec="none", fc="white" if mark == "outline" else fold_color(1.2),
                            gid="key:mark")
            ax.add_patch(box)
            _mark(ax, box, mark, mark_color, mark_w, getattr(args, "mark_size_mm", None) or MARK_SIZE * gh,
                  "key-mark")
            for s_ in lines_:
                ax.text(kx + gw + 0.8, y1, s_, fontsize=fss, va="center", gid="key-text:mark")
                y1 += dy
            continue
        box = Rectangle((kx, y1 - gh / 2), gw, gh, ec="none", fc=look(k)[0], gid=f"key:{gid}")
        ax.add_patch(box)
        if k == "hatch":
            _stripes(ax, box)
        elif k == "no-call-hatch":
            _dots(ax, box)
        for s_ in lines_:
            ax.text(kx + gw + 0.8, y1, s_, fontsize=fss, va="center", gid=f"key-text:{gid}")
            y1 += dy
    info = {"cell_mm": [round(cw, 3), round(ch, 3)], "radius": radius, "ring": ring, "style": "fold",
            "col_rotation": rot, "na_color": na, "estimate_only": est, "cells": count,
            "key": [text for _, text in key]}
    if any(len(ks) > 1 for ks, _ in key):    # merged lines: which kinds of cell each key line stands for

        def kinds_of(k):
            if k == "na":
                return ({"not estimated": count["na"] - est_n, "estimate only": est_n} if two_kinds
                        else {"not estimated": count["na"]})
            if k == "mark":
                return {"clear call": marked}
            return {"estimate only": count["hatch"]} if k == "hatch" else {"no clear call": count[k]}
        info["key_lines"] = [{"text": text, "kinds": {n: c for k in ks for n, c in kinds_of(k).items() if c}}
                             for ks, text in key]
    if two_kinds:                   # the grey cells of each kind: the figure draws them alike
        info["grey_cells"] = {"not estimated": count["na"] - est_n, "estimate only": est_n}
    if nc:                          # the cells of each group: the figure draws them in up to four ways
        info["no_call"] = nc
    if nc or mark:
        info["cell_groups"] = call_groups(cells, n_cells)
    if mark:                        # the clear calls marked
        info["mark_clear"], info["mark_count"] = mark, marked
    for name, v in (("na_label", na_label), ("color_title", color_title),
                    ("color_ticks", getattr(args, "color_ticks", None)),
                    ("no_call_color", getattr(args, "no_call_color", None)), ("no_call_label", nc_label),
                    ("mark_color", mark_color if mark else None),
                    ("mark_width_pt", getattr(args, "mark_width_pt", None) if mark == "outline" else None),
                    ("mark_size_mm", getattr(args, "mark_size_mm", None) if mark == "dot" else None),
                    ("mark_label", mark_label if mark else None)):
        if v is not None:
            info[name] = v
    if tr:
        info["transposed"] = True
    return fig, W, H, info


def _saver(args, size):
    """Exact size in mm (no tight box), so that --print-width-mm is the width of the files."""
    from cartoagent import figures as F

    def save(fig, prefix):
        return F.save_exact(fig, prefix, dpi=args.dpi, formats=("pdf", "png"))
    return save


def names_note(args, cells, renamed, calls_paths):
    """'draft names' when the figure shows a draft name, else None. As in the other plot commands: a draft row
    of a Names table applied with --draft-names (plot.Palette). Besides: names that a run with --draft-names wrote
    into the calls table (its Record or that of its pairs tables says so), and the Catalog's AI-generated names
    (ai_names_note), unless every label shown was renamed from a Names table here."""
    note = PL._names_note(args)
    if note:
        return note
    shown = {str(v) for v in pd.concat([cells["partner"], cells["focus"]]).astype(str) if str(v).isdigit()}
    if shown and shown <= renamed:
        return None
    from cartoagent.commands import coloc as CC
    return CC.source_names_note(calls_paths) or ai_names_note(args, shown, renamed, calls_paths)


NAMES_DRAFT = " Label names are draft names, not yet approved by the user."
NAMES_AI = (" Label names are draft names: the Catalog's AI-generated names, which nobody has checked or "
            "approved.")


def names_sentence(note, ai=False):
    """The caption's sentence about draft names ('' without a note)."""
    return (NAMES_AI if ai else NAMES_DRAFT) if note else ""


def _cell_list(found, name):
    """'A × R1 (only 6 windows), B × R2' for a list of grey_cells, at most NAMED_CELLS of them."""
    out = [name(p, roi) + (f" ({why})" if why else "") for p, roi, why in found[:NAMED_CELLS]]
    more = len(found) - len(out)
    return ", ".join(out) + (f", and {more} more (the table beside this figure has them)" if more > 0 else "")


def _no_call_text(cells, info):
    """--no-call given: the caption's sentences on the groups of cells (how many, how each is drawn) and the rule of
    a clear call, as `coloc calls` makes it (cartoagent.coloc.make_calls); '' otherwise."""
    g, mark = info.get("cell_groups"), info.get("mark_clear")
    nc = info.get("no_call") or ("fill" if mark else None)     # --mark-clear alone: as --no-call fill
    if not g or not nc:
        return ""
    n = g["no clear call"]
    entry = (str(info.get("no_call_label") or NO_CALL_LABEL).strip() if nc in ("grey", "hatch") and n
             else None)
    color = info.get("no_call_color") or NO_CALL_COLOR
    shade = "light grey" if color.lower() == NO_CALL_COLOR else f"the colour {color}"
    how = {"grey": f"drawn in {shade}", "hatch": "coloured by their fold under grey dots",
           "fill": "coloured by their fold"}[nc] + (f' ("{entry}" in the key)' if entry else "")
    inc, exc = g["no clear call, interval includes ×1"], g["no clear call, interval excludes ×1"]
    if not n:
        split = ""
    elif inc is None:
        split = (" (whether their 95% interval includes ×1 is not told apart: the calls table lacks the columns "
                 "that say it)")
    else:
        split = (f": {inc} whose 95% interval includes ×1 and {exc} whose interval excludes ×1 but whose fold is "
                 "small or whose hard-label run has the other sign")
    total = sum(v for k, v in g.items() if k in ("clear call", "no clear call", "not estimated", "estimate only"))
    groups = (f"Cells by call ({total} in all): {g['clear call']} clear "
              f"call{'' if g['clear call'] == 1 else 's'}, coloured by their fold; {n} testable "
              f"cell{'' if n == 1 else 's'} without a clear call, {how}{split}; {g['not estimated']} not "
              f"estimated; {g['estimate only']} estimate only.")
    x = min_log2_text(cells)
    rule = ("A clear call is a testable cell (both labels common enough in the region, enough windows, the row "
            "supported, and a hard-label row) whose 95% window interval excludes ×1, whose fold is large enough"
            + (f" (|log₂ fold| ≥ {x})" if x else "") + " and whose hard-label run has the same sign.")
    fill = (f" The {n} testable cell{'s' if n != 1 else ''} without a clear call {'are' if n != 1 else 'is'} "
            "coloured by {} estimate like the clear calls: the figure does not tell them apart."
            .format("their" if n != 1 else "its")) if nc == "fill" and n and not mark else ""
    return " ".join(t for t in (groups, _mark_text(info), rule) if t) + fill


def _mark_text(info):
    """--mark-clear outline|dot: the caption's sentence on what the mark means and how many cells carry it."""
    mark = info.get("mark_clear")
    if not mark:
        return ""
    n, color = info.get("mark_count", 0), info.get("mark_color")
    label = str(info.get("mark_label") or MARK_LABEL).strip()
    if mark == "outline":
        what = ("A black frame" if (color or MARK_COLOR).lower() in ("#000000", "black", "k")
                else f"A frame in the colour {color}") + " inside the cell"
    else:
        what = ("A dot at the centre of the cell, black on a light fill and white on a dark one," if not color
                else f"A dot in the colour {color} at the centre of the cell")
    if not n:
        return f"{what} would mark a clear call; no cell of the figure is one."
    return (f"{what} marks " + (f"each of the {n} clear calls" if n != 1 else "the one clear call")
            + f' ("{label}" in the key).')


KIND_TEXT = {"no clear call": "testable without a clear call", "not estimated": "not estimated",
             "estimate only": "estimate only"}


def _merged_key_text(info):
    """The caption's sentence for each key line that stands for several kinds of cell drawn alike ('' when every
    kind has a line of its own)."""
    out = []
    for e in info.get("key_lines") or []:
        if len(e["kinds"]) < 2:
            continue
        parts = [f"{n} {KIND_TEXT.get(k, k)}" for k, n in e["kinds"].items()]
        many = {2: "two", 3: "three"}.get(len(parts), str(len(parts)))
        out.append(f"One key entry (\"{e['text']}\") stands for {sum(e['kinds'].values())} cells of {many} kinds, "
                   f"which the figure draws alike: {', '.join(parts[:-1])} and {parts[-1]}.")
    return " ".join(out)


def calls_drawn(cells, info):
    """Whether a `--style fold` figure sets any cell apart by its call: a mark on the clear calls, the cells
    without a clear call in grey or under dots, or an estimate only in grey or under stripes."""
    n_est = int((cells["status"] == "estimate only").sum())
    return bool(info.get("mark_clear") or info.get("no_call") in ("grey", "hatch")
                or (n_est and info["estimate_only"] in ("grey", "hatch")))


def _grey_only_text(cells, summ, info, cols, cell_name):
    """--caption figure, no call drawn: what the grey cells are, how many, and which."""
    name = cell_name or (lambda p, roi: f"{p} × {roi}")
    none, _ = grey_cells(cells, list(dict.fromkeys(summ["partner"].astype(str))), cols)
    none = [(p, roi, "" if why == "no row" else why) for p, roi, why in none]
    if not none:
        return ""
    grey = "Grey" if info["na_color"].lower() == NA_COLOR else f"The colour {info['na_color']}"
    entry = info["key"][-1] if info.get("key") else "not estimated"
    return (f"{grey} (\"{entry}\" in the key): no fold (the pair has no row in the table, or the partner is too "
            f"rare in the region for a fold to be reported); {len(none)} cell{'s' if len(none) != 1 else ''}: "
            f"{_cell_list(none, name)}.")


def _caption_fold(cells, summ, info, focus_text, cols, note, kind, calls_file, ai=False, cell_name=None,
                  mode="full"):
    """The caption of `--style fold`: what the colour is, that it carries no interval, and where the calls are.
    cell_name(partner, region) gives a cell's name as the figure shows it (row × column). mode 'figure': only what
    the figure draws (no calls, intervals or replication unless the figure sets cells apart by their call)."""
    figure = mode == "figure"
    plain = figure and not calls_drawn(cells, info)
    first = cells.iloc[0]
    share = CX.table_share(cells)
    mt = first.get("min_testable")
    mt = CX.CALL_MIN_TESTABLE if mt is None or pd.isna(mt) else int(mt)
    n_rep = int(summ["replicated"].astype(bool).sum())
    c = info["cells"]
    n_est = int((cells["status"] == "estimate only").sum())
    n_na = c["na"] - (n_est if info["estimate_only"] == "grey" else 0)        # the cells that are not estimated
    grey = "Grey" if info["na_color"].lower() == NA_COLOR else f"The colour {info['na_color']}"
    est = {"hatch": "White stripes over the colour, with a thin grey outline: estimate only, a fold with too "
                    "little support for a call (too few windows or pairs, no hard-label row, or the focus label is "
                    f"rare in the region); {c['hatch']} cells.",
           "grey": "",
           "fill": "Cells that are an estimate only (a fold with too little support for a call) are filled like "
                   "the others: the figure does not tell them apart."}[info["estimate_only"]]
    if not int((cells["status"] == "estimate only").sum()):
        est = ""
    not_est = f"{grey}: not estimated (no row, or the partner is rare in the region); {n_na} cells." if n_na else ""
    if info.get("grey_cells"):      # --estimate-only grey: one key entry, two kinds of cell; say which is which
        name = cell_name or (lambda p, roi: f"{p} × {roi}")
        none, only = grey_cells(cells, list(dict.fromkeys(summ["partner"].astype(str))), cols)
        entry = info["key"][-2 if info.get("mark_count") else -1]     # the grey entry: the mark's comes after it
        not_est = (f"Of these, {len(none)} {'is' if len(none) == 1 else 'are'} not estimated (no row, or the "
                   f"partner is rare in the region): {_cell_list(none, name)}." if none else "")
        est = (f"{grey} (\"{entry}\" in the key): {len(none) + len(only)} cells of two kinds, which the figure "
               f"draws alike. {not_est} " if none else f"{grey} (\"{entry}\" in the key): ") \
            + (f"{len(only)} {'is' if len(only) == 1 else 'are'} an estimate only, a fold with too little support "
               "for a call (too few windows or pairs, no hard-label row, or the focus label is rare in the "
               f"region): {_cell_list(only, name)}."
               + (" The table beside this figure tells the two kinds apart (column status)." if none else ""))
        not_est = ""
    return " ".join(t for t in (
        f"Neighbours of {focus_text} in {len(cols)} regions. "
        + ("Rows are regions, columns partner labels (the figure is drawn transposed)." if info.get("transposed")
           else "Rows are partner labels, columns regions.") + " Colour: fold "
        f"over chance (observed / expected number of pairs of the two labels in different 2 µm pixels within the "
        f"{_band_text(info['radius'])}; `cartoagent {kind}`, soft labels, null fitted inside windows), on a log2 "
        "scale clipped at ×0.25 and ×4, blue below ×1 and red above."
        + (" The colour bar is labelled with the log2 of the fold: −2 is ×0.25, 0 is ×1 and 2 is ×4."
           if info.get("color_ticks") == "log2" else ""),
        "The figure shows the fold alone: no interval, call or test is shown." if plain else
        "The colour is the fold alone and carries no interval: a strong colour is not by itself a clear call. The "
        f"call of every cell (clear, testable, estimate only, not estimated) is in {Path(calls_file).name} and in "
        "the table written beside this figure (columns status and call), with the counts over the regions.",
        _grey_only_text(cells, summ, info, cols, cell_name) if plain else _no_call_text(cells, info),
        "" if plain else not_est,
        "" if plain else est,
        "" if plain else _merged_key_text(info),
        "" if figure else
        f"By those calls, {n_rep} of {len(summ)} partners are replicated in the {_band_text(info['radius'])}: a "
        f"clear call in the same direction in at least {CX.share_text(share)} of at least {mt} testable regions, "
        f"and none in the opposite direction. The thresholds are in the Record of `cartoagent {kind} calls`. "
        "Windows are neighbouring tiles, so the intervals are approximate.") if t) + names_sentence(note, ai)


def _caption(cells, summ, info, focus_text, cols, note=None, kind=KIND, ai=False):
    first = cells.iloc[0]
    share = CX.table_share(cells)
    mt = first.get("min_testable")
    mt = CX.CALL_MIN_TESTABLE if mt is None or pd.isna(mt) else int(mt)
    n_rep = int(summ["replicated"].astype(bool).sum())
    ring = f" and in the {_band_text(info['ring'])}" if info["ring"] else ""
    return (
        f"Neighbours of {focus_text} in {len(cols)} regions. Rows are partner labels, columns regions. Colour: fold "
        f"over chance (observed / expected number of pairs of the two labels in different 2 µm pixels within the "
        f"{_band_text(info['radius'])}; `cartoagent {kind}`, soft labels, null fitted inside windows), on a log2 "
        "scale clipped at ×0.25 and ×4. Black frame: clear call (the 95% window interval excludes ×1, the fold is "
        "large enough, the hard-label run has the same sign, and there are enough windows). Dot on grey: estimate "
        "only (too few windows, no hard-label row, the row is not supported, or the focus label is rare in the "
        "region). White: not estimated (no row, or the partner is rare in the region). Right: regions with a clear "
        f"call / testable regions in the {_band_text(info['radius'])}{ring} (for the ring a call means its 95% "
        f"interval excludes ×1); black = replicated: a call in the same direction in at least "
        f"{CX.share_text(share)} of at "
        f"least {mt} testable regions, and none in the opposite direction. {n_rep} of {len(summ)} partners are "
        f"replicated in the disk. The thresholds are in the Record of `cartoagent {kind} calls`. Windows are "
        "neighbouring tiles, so the intervals are approximate."
        + names_sentence(note, ai))


def run(args):
    PL._start(args)
    from cartoagent.commands import coloc as CC
    kind = ALIASES[0] if CC._old_name(args, "plot_command") else KIND
    try:
        frames = [pd.read_csv(f, sep="\t", dtype={"focus": str, "partner": str, "roi": str, "radius": str})
                  for f in args.inputs]
    except FileNotFoundError as e:
        raise UserFixableError(f"no such calls table: {e.filename}") from e
    calls = pd.concat(frames, ignore_index=True)
    miss = [c for c in ("focus", "partner", "roi", "status", "log2fold", "testable", "call") if c not in calls.columns]
    if miss:
        raise UserFixableError(f"{args.inputs[0]}: not a table of `cartoagent coloc calls` (no column "
                               f"{', '.join(miss)}); a pairs table goes through `cartoagent coloc calls` first")
    for c in ("ring", "ring_call"):
        if c not in calls.columns:
            calls[c] = None
    calls["ring_call"] = calls["ring_call"].astype(object).fillna("")
    try:
        groups = CX.parse_groups(args.groups) if args.groups else None
        cells, summ, row_groups, cols, focus = CX.grid_table(calls, focus=args.focus, rows=_split(args.rows),
                                                             cols=_split(args.cols), groups=groups)
        hidden = []
        if args.min_estimated:               # leave out the partners with a fold in too few of the regions shown
            if args.min_estimated < 0 or args.min_estimated > len(cols):
                raise UserFixableError(f"--min-estimated takes a number of regions, 0 to {len(cols)} (the regions "
                                       "shown)")
            has = cells[cells["status"].isin(["clear", "testable", "estimate only"]) & cells["log2fold"].notna()]
            n_est = has.groupby("partner")["roi"].nunique()
            keep = [(h, [q for q in ps if n_est.get(q, 0) >= args.min_estimated]) for h, ps in row_groups]
            hidden = [q for _, ps in row_groups for q in ps if n_est.get(q, 0) < args.min_estimated]
            keep = [(h, ps) for h, ps in keep if ps]
            if not keep:
                raise UserFixableError(f"--min-estimated {args.min_estimated}: no partner has a fold in that many "
                                       "of the regions shown")
            if hidden:
                log.info("%d of %d partners have a fold in fewer than %d of the regions shown and are not drawn "
                         "(--min-estimated)", len(hidden), len(hidden) + sum(len(ps) for _, ps in keep),
                         args.min_estimated)
                if groups:
                    cells, summ, row_groups, cols, focus = CX.grid_table(calls, focus=args.focus, cols=cols,
                                                                         groups=keep)
                else:
                    cells, summ, row_groups, cols, focus = CX.grid_table(calls, focus=args.focus, cols=cols,
                                                                         rows=keep[0][1])
    except CX.ColocInputError as e:
        raise UserFixableError(str(e)) from e
    fold = args.style == "fold"
    if not fold:
        given = [o for o, v in (("--na-color", args.na_color), ("--estimate-only", args.estimate_only),
                                ("--col-rotation", args.col_rotation), ("--transpose", args.transpose or None),
                                ("--na-label", args.na_label), ("--color-title", args.color_title),
                                ("--color-ticks", args.color_ticks), ("--no-call", args.no_call),
                                ("--no-call-color", args.no_call_color), ("--no-call-label", args.no_call_label),
                                ("--mark-clear", args.mark_clear), ("--mark-color", args.mark_color),
                                ("--mark-width-pt", args.mark_width_pt), ("--mark-size-mm", args.mark_size_mm),
                                ("--mark-label", args.mark_label))
                 if v is not None]
        if given:
            log.warning("%s: used by --style fold only; --style calls draws its cells as before", ", ".join(given))
    else:
        if args.no_call_color is not None and args.no_call != "grey":
            log.warning("--no-call-color: used with --no-call grey only; the testable cells without a clear call "
                        "are %s", "under grey dots" if args.no_call == "hatch" else "coloured by their fold")
        if args.no_call_label is not None and args.no_call not in ("grey", "hatch"):
            log.warning("--no-call-label: used with --no-call grey or hatch only; with fill the testable cells "
                        "without a clear call are coloured by their fold and have no key entry")
        mark_opts = [o for o, v in (("--mark-color", args.mark_color), ("--mark-width-pt", args.mark_width_pt),
                                    ("--mark-size-mm", args.mark_size_mm), ("--mark-label", args.mark_label))
                     if v is not None]
        if mark_opts and args.mark_clear in (None, "none"):
            log.warning("%s: used with --mark-clear outline or dot only; the clear calls are not marked",
                        ", ".join(mark_opts))
        elif args.mark_clear == "outline" and args.mark_size_mm is not None:
            log.warning("--mark-size-mm: used with --mark-clear dot only; the frame has --mark-width-pt")
        elif args.mark_clear == "dot" and args.mark_width_pt is not None:
            log.warning("--mark-width-pt: used with --mark-clear outline only; the dot has --mark-size-mm")
        for opt, v in (("--mark-width-pt", args.mark_width_pt), ("--mark-size-mm", args.mark_size_mm)):
            if v is not None and not v > 0:
                raise UserFixableError(f"{opt} must be above 0, got {v:g}")
    from matplotlib.colors import is_color_like
    for opt, v, eg in (("--na-color", args.na_color, NA_COLOR), ("--no-call-color", args.no_call_color,
                                                                  NO_CALL_COLOR),
                       ("--mark-color", args.mark_color, MARK_COLOR)):
        if v and not is_color_like(v):
            raise UserFixableError(f"{opt} '{v}': give a colour as #RRGGBB, e.g. {eg}")
    args._col_labels = parse_col_labels(args.col_labels, cols)
    labels, colors, focus_text, renamed = _labels(args, cells, focus)
    note = names_note(args, cells, renamed, args.inputs)
    ai = note == "draft names" and bool(getattr(args, "_ai_names", None))
    if fold and args.transpose and any(h for h, _ in row_groups):
        log.warning("--transpose: the partners are columns, in the order of --groups; the group headers are not "
                    "drawn (the table written beside the figure has the group of each partner)")
    # --trim with --print-width-mm: laid out again, wider, until what is drawn fills the width (cartoagent.trim)
    fig, W, H, info = T.relayout(args, lambda a: (draw_fold if fold else draw)(
        cells, summ, row_groups, cols, labels, colors, focus_text, a))
    prefix = PL._out_prefix(args, kind, str(args.inputs[0]).replace(".calls.tsv", ".tsv"))
    size = {"size_mm": [round(W, 2), round(H, 2)]}
    params = {"focus": focus, "rows": [p for _, ps in row_groups for p in ps], "cols": cols,
              "groups": [[h, ps] for h, ps in row_groups if h], "print_width_mm": args.print_width_mm,
              "font_size": args.font_size, **info, **size}
    if args._col_labels:
        params["col_labels"] = args._col_labels
    if args.min_estimated:
        params["min_estimated"], params["partners_not_shown"] = args.min_estimated, hidden
    if not tools.is_dry_run():               # the Record names the two text files written next to the figure
        params["also_written"] = [f"{prefix}.tsv"] + ([] if args.caption == "none" else [f"{prefix}.caption.md"])
    if args.caption:                         # recorded only when given
        params["caption"] = args.caption
    if note:                                 # also for names the calls table brought (the Report checks this)
        params["names_note"] = note
    reading = "black frame = clear; dot on grey = estimate only; white = not estimated"
    if fold:
        reading = ("fill = fold over chance, without its interval; " + {
            "hatch": "white stripes and a grey outline = estimate only; the --na-color (grey) = not estimated; ",
            "grey": "the --na-color (grey) = not estimated or estimate only"
                    + (" ({} and {} cells)".format(*info["grey_cells"].values()) if info.get("grey_cells") else "")
                    + "; ",
            "fill": "an estimate only is filled like any other cell; the --na-color (grey) = not estimated; "}[
                info["estimate_only"]]
            + ({"grey": "the --no-call-color (light grey) = testable without a clear call; ",
                "hatch": "grey dots over the colour = testable without a clear call; ",
                "fill": "a testable cell without a clear call is filled like a clear call; "}[info["no_call"]]
               if info.get("no_call") else "")
            + ({"outline": "a frame inside the cell = clear call; ",
                "dot": "a dot at the centre of the cell = clear call; "}[info["mark_clear"]]
               if info.get("mark_clear") else "")
            + "the calls are in the calls table and in the table beside the figure")
    paths = PL._finish(fig, prefix, args, {"table": str(args.inputs[0])}, params, {"reading": reading},
                       saver=_saver(args, size))
    extra = []
    if paths:
        drawn = cells.assign(part="cell", label=cells["partner"].map(labels))
        if args._col_labels:
            drawn["col_label"] = drawn["roi"].map(lambda r: args._col_labels.get(r, r))
        if fold:
            drawn["drawn_as"] = [fold_kind(s_, l_, info["estimate_only"], info.get("no_call"))
                                 for s_, l_ in zip(drawn["status"], drawn["log2fold"])]
            if info.get("mark_clear"):       # the mark on the cell, as drawn: on the clear calls with a fold
                drawn["mark"] = [info["mark_clear"] if s_ == "clear" and not pd.isna(l_) else ""
                                 for s_, l_ in zip(drawn["status"], drawn["log2fold"])]
        if info.get("transposed"):       # as drawn: a region per row, a partner per column
            drawn["row"], drawn["col"] = drawn["col"], drawn["row"]
            drawn["drawn"] = "transposed: rows are regions, columns partners"
        counts = summ.assign(part="counts", label=summ["partner"].astype(str).map(labels))
        table = pd.concat([drawn, counts], ignore_index=True)
        front = ["part", "focus", "partner", "label", "group", "row", "roi", "col"]
        table = table[front + [c for c in table.columns if c not in front]]
        extra.append(str(write_tsv(table, f"{prefix}.tsv")))
        def cell_name(p, roi):               # row × column, as the figure names them
            a, b = labels.get(p, p), args._col_labels.get(roi, roi)
            return f"{b} × {a}" if info.get("transposed") else f"{a} × {b}"
        text = (_caption_fold(cells, summ, info, focus_text, cols, note, kind, args.inputs[0], ai, cell_name,
                              args.caption or "full") if fold
                else _caption(cells, summ, info, focus_text, cols, note, kind, ai))
        if hidden:
            text += (f" {len(hidden)} more partner{'s have' if len(hidden) > 1 else ' has'} a fold in fewer than "
                     f"{args.min_estimated} of the regions shown and {'are' if len(hidden) > 1 else 'is'} not drawn; "
                     + ("the table the figure was drawn from has them." if args.caption == "figure"
                        else "the calls table has them."))
        if args.caption != "none":
            cap = Path(f"{prefix}.caption.md")
            cap.write_text(text + "\n", encoding="utf-8")
            extra.append(str(cap))
        for e in extra:
            PL.echo(e)
    status = {k: int(v) for k, v in cells["status"].value_counts().items()}
    written = getattr(args, "_written", None) or [{}]
    more = {"transposed": True} if info.get("transposed") else {}
    if info.get("grey_cells"):
        more["grey_cells"] = info["grey_cells"]
    if info.get("cell_groups"):
        more["cell_groups"] = info["cell_groups"]
    if args.caption:
        more["caption"] = args.caption
    for k in ("mark_clear", "mark_count", "mark_color", "mark_width_pt", "mark_size_mm", "mark_label"):
        if k in info:
            more[k] = info[k]
    return PL._result(args, kind, focus=focus, rows=params["rows"], cols=cols, **more,
                      size_mm=written[-1].get("size_mm") or size["size_mm"],
                      status_counts=status, table=extra[0] if extra else None, captions=extra[1:],
                      replicated=[str(p) for p in summ[summ["replicated"].astype(bool)]["partner"]],
                      names_note=note, dry_run=tools.is_dry_run())
