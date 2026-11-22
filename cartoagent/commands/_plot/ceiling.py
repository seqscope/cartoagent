"""`cartoagent plot ceiling`: the marker ceiling of one-label-per-unit annotations next to a layer's actual share.

    cartoagent plot ceiling OUT.ceiling.tsv [--unit cells|bin6[,bin6]]

Input: OUT.ceiling.tsv of `cartoagent marker-ceiling` (cartoagent/ceiling.py). Left: one dumbbell per marker
class (all classes pooled first): the ceiling for the first --unit (cells red, square bins grey) and for the
second (open), and the layer's actual per-molecule share (black diamond), with the first unit's and the layer's
values as text.
Right: the ceiling of all marker classes against unit area (square bins as a line, cells as a red dot, log
area), with the layer's actual share as a dashed line.
"""

import logging

import numpy as np

from cartoagent import figure_commands as FC
from cartoagent import ceiling as CE, plotting as P
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

KIND = "ceiling"
C_MAIN, C_SECOND, C_LAYER = "#e41a1c", "#9e9e9e", "#000000"


def register(sub):
    p = sub.add_parser(
        KIND, help="marker ceiling per class (dumbbells) and against unit area, with the layer's actual share",
        description="Draw a `cartoagent marker-ceiling` table. The ceiling is the largest share of marker molecules "
                    "in the matching class that any annotation giving one label per unit (cell or square bin) can "
                    "reach, given the marker classes; the layer's actual share is its own per-molecule labels. "
                    "Left: a dumbbell per class; right: the ceiling of all classes against unit area, the layer as "
                    "a dashed line.",
        **FC.help_example("plot ceiling"))
    PL._common(p, KIND, in_help="OUT.ceiling.tsv from `cartoagent marker-ceiling`")
    p.add_argument("--unit", default=None, metavar="UNIT[,UNIT]",
                   help="the unit(s) of the dumbbells: cells or bin<side> (e.g. bin6); the first is drawn filled "
                        "(cells red, bins grey) and given as text, the second open. Default: cells,bin6 (those "
                        "present), else the first two units of the table")
    p.add_argument("--layer-label", help="the layer's name in the figure (default: its id)")
    p.set_defaults(func=run)


def read_table(path):
    try:
        df = read_tsv(path)
    except FileNotFoundError:
        raise UserFixableError(f"input not found: {path}") from None
    need = CE.COLUMNS + ["kind", "layer"]
    miss = [c for c in need if c not in df.columns]
    if miss:
        raise UserFixableError(f"{path}: not a ceiling table, missing columns {miss} (expected {' '.join(need)})")
    df["unit"] = df["unit"].astype(str)
    return df


def pick_units(df, spec):
    have = list(dict.fromkeys(df.loc[df["kind"] == "oracle", "unit"]))
    if not have:
        raise UserFixableError("the table has no oracle units")
    if spec:
        want = [u.strip() for u in str(spec).split(",") if u.strip()]
        bad = [u for u in want if u not in have]
        if bad:
            raise UserFixableError(f"--unit {bad} not in the table (have {', '.join(have)})")
        return want[:2]
    pref = [u for u in (CE.CELLS, "bin6") if u in have]
    return pref if pref else have[:2]


def _style(u, main):
    """Marker style of a unit: cells filled red; square bins grey, filled for the first --unit, open otherwise."""
    if u == CE.CELLS:
        return {"ms": 3.8, "mfc": C_MAIN, "mec": "white", "mew": 0.4}
    if main:
        return {"ms": 3.6, "mfc": C_SECOND, "mec": "white", "mew": 0.4}
    return {"ms": 3.4, "mfc": "white", "mec": C_SECOND, "mew": 0.8}


def _area_ticks(areas, min_gap=0.2):
    """(ticks, labels) on a log axis: the areas, dropping one that lies within min_gap decades of the previous
    kept tick (the last area is kept and replaces a too-close previous one)."""
    keep = []
    for a in sorted(set(areas)):
        if keep and np.log10(a / keep[-1]) < min_gap:
            if a == max(areas):
                keep[-1] = a
            continue
        keep.append(a)
    return keep, [f"{t:g}" for t in keep]


def _legend_text(u):
    if u == CE.CELLS:
        return "Segmented cells,\nbest label per cell"
    return "Square bins,\nbest label per bin"


def draw(df, units, args):
    import matplotlib.pyplot as plt
    from matplotlib.legend_handler import HandlerTuple
    from matplotlib.lines import Line2D

    fs = args.font_size
    small = max(fs - 0.5, 5)
    layer = str(df.loc[df["kind"] == "actual", "layer"].iloc[0])
    llab = args.layer_label or layer
    classes = [CE.ALL] + [c for c in dict.fromkeys(df["class"]) if c != CE.ALL]
    pct = {(r["class"], r["unit"] if r["kind"] == "oracle" else "actual"): 100 * float(r["share"])
           for _, r in df.iterrows()}
    n = len(classes)
    row = 5.0
    h = max(38.0, row * (n + 1))
    lw = args.width or 48.0
    fig = plt.figure(figsize=P.mm(lw + 130, h + 16))
    ax = P.add_axes_mm(fig, 42, 11, lw, h)
    main = units[0]
    second = units[1] if len(units) > 1 else None
    for y, c in enumerate(classes):
        a, l = pct.get((c, main), np.nan), pct.get((c, "actual"), np.nan)
        b = pct.get((c, second), np.nan) if second else np.nan
        vals = [v for v in (a, b, l) if np.isfinite(v)]
        if vals:
            ax.plot([min(vals), max(vals)], [y, y], color="#cccccc", lw=1.2, zorder=1, solid_capstyle="butt")
        if np.isfinite(b):
            ax.plot(b, y, "o", zorder=2, **_style(second, main=False))
        if np.isfinite(a):
            ax.plot(a, y, "o", zorder=3, **_style(main, main=True))
        if np.isfinite(l):
            ax.plot(l, y, "D", ms=3.4, mfc=C_LAYER, mec="white", mew=0.4, zorder=4)
        ax.text(102, y, f"{a:.1f} / {l:.1f}", va="center", ha="left", fontsize=small)
    ax.text(102, -0.95, f"{main} / {llab}", va="center",
            ha="left", fontsize=small, color="#333333")
    ax.set_ylim(n - 0.5, -1.3)
    ax.set_yticks(range(n), ["All marker classes"] + classes[1:], fontsize=fs)
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.axhline(0.5, color="#dddddd", lw=0.5)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.tick_params(axis="y", length=0)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.set_xlabel("% of marker molecules in the matching class", fontsize=small)
    # right: all classes against unit area
    bx = P.add_axes_mm(fig, 42 + lw + 30, 11, 34, h)
    allm = df[df["class"] == CE.ALL]
    bins = allm[(allm["kind"] == "oracle") & allm["unit"].str.startswith("bin")].sort_values("unit_area_um2")
    ys = []
    if len(bins):
        bx.plot(bins["unit_area_um2"], 100 * bins["share"], "-o", color=C_SECOND, ms=2.8, mfc="white", mew=0.8,
                lw=0.8)
        ys += list(100 * bins["share"])
        lab_idx = sorted({0, len(bins) // 2, len(bins) - 1})
        for i in lab_idx:
            r = bins.iloc[i]
            side = r["unit"][3:]
            first = i == 0
            bx.annotate(f"{side} µm bins" if first else f"{side} µm", (r["unit_area_um2"], 100 * r["share"]),
                        xytext=(3, 3), textcoords="offset points", ha="left", va="bottom", fontsize=small - 0.5,
                        color=P.MUTED)
    cells = allm[(allm["kind"] == "oracle") & (allm["unit"] == CE.CELLS)]
    if len(cells) and np.isfinite(cells["unit_area_um2"].iloc[0]):
        cx, cy = float(cells["unit_area_um2"].iloc[0]), 100 * float(cells["share"].iloc[0])
        bx.plot(cx, cy, "o", ms=3.8, mfc=C_MAIN, mec="white", mew=0.4, zorder=3)
        # the bin labels sit above the bin line: the cell label goes below the point, or left of it when the
        # point lies above the line
        line = (np.interp(np.log(cx), np.log(bins["unit_area_um2"].to_numpy(float)), 100 * bins["share"].to_numpy())
                if len(bins) else -np.inf)
        below = cy <= line
        bx.annotate("segmented\ncells", (cx, cy), xytext=(0, -5) if below else (-5, 0), textcoords="offset points",
                    ha="center" if below else "right", va="top" if below else "center", fontsize=small - 0.5,
                    color=C_MAIN)
        ys.append(cy)
    elif len(cells):
        log.info("cell area unknown: segmented cells left out of the unit-area panel")
    act = allm[allm["kind"] == "actual"]
    if len(act):
        ly = 100 * float(act["share"].iloc[0])
        bx.axhline(ly, color=C_LAYER, lw=0.8, ls="--")
        bx.text(0.98, ly, llab, transform=bx.get_yaxis_transform(), fontsize=small - 0.5, va="bottom", ha="right")
        ys.append(ly)
    bx.set_xscale("log")
    xs = [float(v) for v in bins["unit_area_um2"]] + ([cx] if len(cells) and np.isfinite(
        cells["unit_area_um2"].iloc[0]) else [])
    if xs:
        bx.set_xlim(min(xs) / 1.6, max(xs) * 1.6)
        bx.set_xticks(*_area_ticks([float(v) for v in bins["unit_area_um2"]] or xs))
    bx.minorticks_off()
    if ys:
        lo, hi = 10 * np.floor(min(ys) / 10 - 0.25), 10 * np.ceil(max(ys) / 10 + 0.25)
        bx.set_ylim(max(0, lo), min(100, hi))
    bx.set_ylabel("% in matching class\n(all marker classes)", fontsize=small)
    bx.set_xlabel("Unit area (µm²)", fontsize=small)
    for sp in ("top", "right"):
        bx.spines[sp].set_visible(False)
    handles, labels = [], []
    if CE.CELLS in units or len(cells):
        handles.append(Line2D([], [], marker="o", ls="none", **_style(CE.CELLS, True)))
        labels.append(_legend_text(CE.CELLS))
    if any(u != CE.CELLS for u in units) or len(bins):
        hb = [Line2D([], [], marker="o", ls="none", **_style(main, True))] if main != CE.CELLS else []
        hb += [Line2D([], [], marker="o", ls="none", **_style("bin", False)),
               Line2D([], [], ls="-", lw=0.8, color=C_SECOND)]
        handles.append(tuple(hb))
        labels.append(_legend_text("bin"))
    handles.append((Line2D([], [], marker="D", ls="none", ms=3.4, mfc=C_LAYER, mec="white"),
                    Line2D([], [], ls="--", lw=0.8, color=C_LAYER)))
    labels.append(f"{llab},\nper molecule")
    fig.legend(handles, labels, handler_map={tuple: HandlerTuple(ndivide=None, pad=0.6)}, loc="center left",
               bbox_to_anchor=(P.mm(42 + lw + 30 + 34 + 6) / fig.get_size_inches()[0], (11 + h / 2) / (h + 16)),
               ncol=1, frameon=False, handletextpad=0.4, borderaxespad=0, labelspacing=0.9, handlelength=2.2,
               fontsize=small)
    if args.title:
        ax.set_title(args.title, loc="left", fontsize=fs + 0.5, pad=8)
    return fig, layer


def run(args):
    PL._start(args)
    if len(args.inputs) != 1:
        raise UserFixableError("plot ceiling takes one OUT.ceiling.tsv")
    df = read_table(args.inputs[0])
    units = pick_units(df, args.unit)
    fig, layer = draw(df, units, args)
    prefix = PL._out_prefix(args, KIND, args.inputs[0])
    params = {"units": units, "layer": layer, "layer_label": args.layer_label}
    allm = df[df["class"] == CE.ALL]
    notes = {"all_classes": {(r["unit"] if r["kind"] == "oracle" else "actual"): float(r["share"])
                             for _, r in allm.iterrows()}}
    PL._finish(fig, prefix, args, {"table": str(args.inputs[0])}, params, notes)
    return PL._result(args, KIND, units=units, layer=layer, all_classes=notes["all_classes"])
