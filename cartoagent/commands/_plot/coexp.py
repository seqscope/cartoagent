"""`cartoagent plot coexp`: the grid of one focus label's partners (rows) by regions (columns).

    cartoagent plot coexp OUT.calls.tsv [-d DS] [--rows K,K | --groups 'HEADER:K,K;HEADER:K,K'] [--cols ROI,ROI]
                          [--print-width-mm MM] [--cell-mm W[xH]] [--font-size PT] [--title TEXT] -o OUT

Input: OUT.calls.tsv of `cartoagent coexp calls`. Nothing is computed here except counting the calls over the
regions that are shown (cartoagent.coexp.grid_table).
  cell fill        fold over chance (obs/exp) on a log2 colour scale, blue below x1 and red above, clipped at x0.25
                   and x4 (ticks x0.25 x0.5 x1 x2 x4)
  black frame      a clear call
  dot on grey      estimate only (too few windows, no hard-label row, too few pairs for the row to be supported, or
                   the focus label is rare in the region)
  white            not estimated (no row, or the partner is rare in the region)
  right of grid    regions with a clear call / testable regions, for the disk and for the ring, with an arrow for
                   the direction; black = replicated, grey = not
Writes OUT.coexp.pdf/.png, OUT.coexp.tsv (the cells and the counts it drew), OUT.coexp.caption.md and
OUT.coexp.plot.provenance.json.

Layout ported from miniagent results/fig3/round5/script/items/figS3_nmj_cooccurrence.py (panel b); PROVENANCE.tsv.
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import coexp as CX, figure_commands as FC, plotting as P, tools
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

KIND = "coexp"
VL = 2.0                                   # colour limit in log2 fold: x0.25 .. x4
FOLD_TICKS = [-2, -1, 0, 1, 2]
FOLD_LABELS = ["≤×0.25", "×0.5", "×1", "×2", "≥×4"]
EST_BG = "#e6e6e6"
ABSENT_EC = "#bdbdbd"
DIM_TXT = "#8c8c8c"
MARGIN = 1.0                               # mm around the figure
CELL = (4.2, 2.9)                          # default cell, mm


def register(sub):
    p = sub.add_parser(
        KIND, help="grid of a focus label's partners by regions: fold over chance, clear calls and how many "
                   "regions repeat them",
        description="Draw OUT.calls.tsv of `cartoagent coexp calls`: one row per partner of the focus label, one "
                    "column per region. Fill = fold over chance (observed / expected) on a log2 colour scale, "
                    "clipped at x0.25 and x4. Black frame = clear call; a small dot on grey = estimate only; white "
                    "= not estimated. Right of the grid, 'clear / testable' counts over the regions shown, for the "
                    "disk and for the ring, with an arrow for the direction: black = replicated, grey = not. Also "
                    "writes the .pdf, the table it drew (OUT.coexp.tsv) and a caption.",
        **FC.help_example("plot coexp"))
    PL._common(p, KIND, in_help="OUT.calls.tsv from `cartoagent coexp calls`",
               out_help="output prefix; writes <out>.coexp.pdf/.png/.tsv/.caption.md and "
                        "<out>.coexp.plot.provenance.json (default: the input without .calls.tsv)")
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


def key_bar(fs):
    """(left offset, width) in mm of the colour bar of the key at font size fs: wide enough that neighbouring tick
    labels do not touch, and far enough from the left edge that the first one stays inside the figure."""
    tick_w = [text_mm(t, fs) for t in FOLD_LABELS]
    step = max((a + b) / 2 for a, b in zip(tick_w, tick_w[1:])) + 0.9
    return max(2.8, tick_w[0] / 2 + 0.3), max(26.0, step * (len(FOLD_LABELS) - 1))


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
    head_h = max(text_mm(c, fss) for c in cols) + 1.2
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
    top = MARGIN + (line + 1.0 if args.title is not False and (args.title or focus_text) else 0)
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
    title = args.title if args.title else f"neighbours of {focus_text}"
    ax.text(MARGIN, MARGIN + line * 0.5, title, fontsize=fs, va="center", ha="left", fontweight="bold")
    for j, c in enumerate(cols):
        ax.text(gx + (j + 0.5) * cw, gy - 1.0, c, fontsize=fss, rotation=90, ha="center", va="bottom")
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


def _saver(args, size):
    """Exact size in mm (no tight box), so that --print-width-mm is the width of the files."""
    from cartoagent import figures as F

    def save(fig, prefix):
        return F.save_exact(fig, prefix, dpi=args.dpi, formats=("pdf", "png"))
    return save


def names_note(args, cells, renamed, calls_paths):
    """'draft names' when the figure shows a draft name, else None. As in the other plot commands: a draft row
    of a Names table applied with --draft-names (plot.Palette). Besides: names that a run with --draft-names wrote
    into the calls table (its Record or that of its pairs tables says so), unless every label shown was renamed
    from a Names table here."""
    note = PL._names_note(args)
    if note:
        return note
    shown = {str(v) for v in pd.concat([cells["partner"], cells["focus"]]).astype(str) if str(v).isdigit()}
    if shown and shown <= renamed:
        return None
    from cartoagent.commands import coexp as CC
    return CC.source_names_note(calls_paths)


def _caption(cells, summ, info, focus_text, cols, note=None):
    first = cells.iloc[0]
    share = CX.table_share(cells)
    mt = first.get("min_testable")
    mt = CX.CALL_MIN_TESTABLE if mt is None or pd.isna(mt) else int(mt)
    n_rep = int(summ["replicated"].astype(bool).sum())
    ring = f" and in the {_band_text(info['ring'])}" if info["ring"] else ""
    return (
        f"Neighbours of {focus_text} in {len(cols)} regions. Rows are partner labels, columns regions. Colour: fold "
        f"over chance (observed / expected number of pairs of the two labels in different 2 µm pixels within the "
        f"{_band_text(info['radius'])}; `cartoagent coexp`, soft labels, null fitted inside windows), on a log2 "
        "scale clipped at ×0.25 and ×4. Black frame: clear call (the 95% window interval excludes ×1, the fold is "
        "large enough, the hard-label run has the same sign, and there are enough windows). Dot on grey: estimate "
        "only (too few windows, no hard-label row, the row is not supported, or the focus label is rare in the "
        "region). White: not estimated (no row, or the partner is rare in the region). Right: regions with a clear "
        f"call / testable regions in the {_band_text(info['radius'])}{ring} (for the ring a call means its 95% "
        f"interval excludes ×1); black = replicated: a call in the same direction in at least "
        f"{CX.share_text(share)} of at "
        f"least {mt} testable regions, and none in the opposite direction. {n_rep} of {len(summ)} partners are "
        "replicated in the disk. The thresholds are in the Record of `cartoagent coexp calls`. Windows are "
        "neighbouring tiles, so the intervals are approximate."
        + (" Label names are draft names, not yet approved by the user." if note else ""))


def run(args):
    PL._start(args)
    try:
        frames = [pd.read_csv(f, sep="\t", dtype={"focus": str, "partner": str, "roi": str, "radius": str})
                  for f in args.inputs]
    except FileNotFoundError as e:
        raise UserFixableError(f"no such calls table: {e.filename}") from e
    calls = pd.concat(frames, ignore_index=True)
    miss = [c for c in ("focus", "partner", "roi", "status", "log2fold", "testable", "call") if c not in calls.columns]
    if miss:
        raise UserFixableError(f"{args.inputs[0]}: not a table of `cartoagent coexp calls` (no column "
                               f"{', '.join(miss)}); a pairs table goes through `cartoagent coexp calls` first")
    for c in ("ring", "ring_call"):
        if c not in calls.columns:
            calls[c] = None
    calls["ring_call"] = calls["ring_call"].astype(object).fillna("")
    try:
        groups = CX.parse_groups(args.groups) if args.groups else None
        cells, summ, row_groups, cols, focus = CX.grid_table(calls, focus=args.focus, rows=_split(args.rows),
                                                             cols=_split(args.cols), groups=groups)
    except CX.CoexpInputError as e:
        raise UserFixableError(str(e)) from e
    labels, colors, focus_text, renamed = _labels(args, cells, focus)
    note = names_note(args, cells, renamed, args.inputs)
    fig, W, H, info = draw(cells, summ, row_groups, cols, labels, colors, focus_text, args)
    prefix = PL._out_prefix(args, KIND, str(args.inputs[0]).replace(".calls.tsv", ".tsv"))
    size = {"size_mm": [round(W, 2), round(H, 2)]}
    params = {"focus": focus, "rows": [p for _, ps in row_groups for p in ps], "cols": cols,
              "groups": [[h, ps] for h, ps in row_groups if h], "print_width_mm": args.print_width_mm,
              "font_size": args.font_size, **info, **size}
    if not tools.is_dry_run():               # the Record names the two text files written next to the figure
        params["also_written"] = [f"{prefix}.tsv", f"{prefix}.caption.md"]
    if note:                                 # also for names the calls table brought (the Report checks this)
        params["names_note"] = note
    paths = PL._finish(fig, prefix, args, {"table": str(args.inputs[0])}, params,
                       {"reading": "black frame = clear; dot on grey = estimate only; white = not estimated"},
                       saver=_saver(args, size))
    extra = []
    if paths:
        drawn = cells.assign(part="cell", label=cells["partner"].map(labels))
        counts = summ.assign(part="counts", label=summ["partner"].astype(str).map(labels))
        table = pd.concat([drawn, counts], ignore_index=True)
        front = ["part", "focus", "partner", "label", "group", "row", "roi", "col"]
        table = table[front + [c for c in table.columns if c not in front]]
        extra.append(str(write_tsv(table, f"{prefix}.tsv")))
        cap = Path(f"{prefix}.caption.md")
        cap.write_text(_caption(cells, summ, info, focus_text, cols, note) + "\n", encoding="utf-8")
        extra.append(str(cap))
        for e in extra:
            PL.echo(e)
    status = {k: int(v) for k, v in cells["status"].value_counts().items()}
    return PL._result(args, KIND, focus=focus, rows=params["rows"], cols=cols, size_mm=size["size_mm"],
                      status_counts=status, table=extra[0] if extra else None, captions=extra[1:],
                      replicated=[str(p) for p in summ[summ["replicated"].astype(bool)]["partner"]],
                      names_note=note, dry_run=tools.is_dry_run())
