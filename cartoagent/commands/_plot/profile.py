"""`cartoagent plot profile`: lines, stacked areas or an s x d heatmap of a `cartoagent profile axis` table.

    cartoagent plot profile OUT.profile.tsv [-l L1,L2] [-k LAYER:K,K] [--top 8] [--others sum|drop]
        [--value frac|mass|per1k] [--smooth N] [--stacked] [--breaks S,S] [--groups GROUPS.tsv]
        [--label-mode members:name]
    cartoagent plot profile OUT.profile2d.tsv --heatmap [LAYER:]K
    cartoagent plot profile OUT.profile.genes.tsv

Input kinds (recognised by their columns): <out>.profile.tsv (one facet per layer: label curves along s, the
--top heaviest labels or the -k ones, the rest summed into a grey 'other' curve unless --others drop),
<out>.profile.genes.tsv (one facet: gene curves, per 1000 molecules of the bin) and <out>.profile2d.tsv (with
--heatmap: one label over s x d; d > 0 left of the axis in the y-up frame).

--groups FILE aggregates the labels of each layer to label groups first (cartoagent/groups.py): mass summed, the
fraction re-derived from the bin's labelled mass, per1k from the bin's molecules. Grouped curves take the group
colours, all groups are shown in group order (no 'other'), and --label-mode members:name labels them with the
member K ('10, 37 Macrophage').

Bins holding fewer than --min-count molecules are blanked (grey band); --smooth N is a centred rolling mean over N
bins for display only, and never fills a blanked bin. Plotting only draws: every value comes from the table.
Writes <prefix>.png/.pdf and <prefix>.plot.provenance.json; <prefix> is the input without .tsv (or -o), with
.genes for a genes table and .<layer>_K<k> for a heatmap.

Tables of `cartoagent profile edge` (<out>.edge.tsv, one or several; told by their columns region and of_label):

    cartoagent plot profile OUT.edge.tsv [MORE.edge.tsv ..] [--panels label|layer] [-k LAYER:K,K]
        [--value frac|frac-rel|log2|log2-rel|of-label|per-mm2|mass|per1k] [--lines A,B] [--median] [--share-y] [--ncol N]

A line is a region of a Sample. With one line the figure is the one above (a panel per layer, a line per label); with
several there is one small panel per label with a line per region or Sample (cartoagent-lite's edge_profile.panel_lines
and panels_figure), and --median adds the median of the lines at the distances where every line has enough units.
frac is the absolute share (of all labelled transcripts), frac-rel the relative one (after some labels were left out);
the axis says which, and what was left out. A bin below --min-count transcripts (cells) is a gap in that line, and with
log2 or log2-rel also a bin with less than one transcript (cell) of the label; a bin that is open at one end is not
drawn. The values drawn are also written to <prefix>.lines.tsv.
"""

import logging
import os
import re
import textwrap

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FC
from cartoagent import groups as G, lite as _lite, plotting as P
from cartoagent.commands import plot as PL
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

_ap = _lite.load("axis_profile", needs=("table_kind", "display_values", "smooth2d", "bin_frame", "choose_labels",
                                         "aggregate_profile", "BIN_KEEP"))
_ep = _lite.load("edge_profile", needs=("is_edge_table", "edge_lines", "panel_lines", "panels_figure", "lines_table",
                                         "median_words", "value_label", "label_words", "VALUES", "LOG_VALUES", "XLABEL",
                                         "log_drawn"))
log = logging.getLogger("cartoagent")

KIND = "profile"
VALUE_COLS = {"frac": "fraction", "mass": "mass", "per1k": "per1k"}
Y_LABELS = {"fraction": "fraction of labeled mass", "mass": "molecules (mass)", "per1k": "per 1000 molecules",
            "count": "molecules"}
X_LABEL = "position along the axis (µm)"
EDGE_VALUES = _ep.VALUES                     # --value -> column of an <out>.edge.tsv
PANEL_MM, NCOL = 26.0, 4                     # width of a label panel, panels per row
EDGE_ONLY = "needs a table of `cartoagent profile edge`"


def register(sub):
    p = sub.add_parser(
        KIND, help="lines / stacked areas of a `cartoagent profile axis` table along the axis; --heatmap for one "
                   "label over s x d",
        description="Draw a profile table of `cartoagent profile axis`: label curves per layer (one facet each) "
                    "along the axis, stacked areas (--stacked), gene curves (a .profile.genes.tsv), or one label "
                    "as an s x d heatmap (--heatmap, a .profile2d.tsv). Bins below --min-count molecules are "
                    "blanked; --smooth is for display only. --groups draws label groups (curves labelled with "
                    "their member K under --label-mode members:name). Tables of `cartoagent profile edge` (one or "
                    "several <out>.edge.tsv) are drawn by the distance from the edge: one small panel per label with a "
                    "line per region or Sample.",
        **FC.help_example("plot profile"))
    PL._common(p, KIND, in_help="<out>.profile.tsv, <out>.profile.genes.tsv or (with --heatmap) "
                                "<out>.profile2d.tsv from `cartoagent profile axis` (one file), or one or more "
                                "<out>.edge.tsv from `cartoagent profile edge`")
    p.set_defaults(label_mode=None)
    p.add_argument("--layers", "-l", help="comma list of layers to show, one facet each, in order (default: all)")
    p.add_argument("--keep", "-k", action="append", default=[], metavar="[LAYER:]K,K",
                   help="labels to show (K,K for every layer, LAYER:K,K for one; repeatable). "
                        "Default: the --top heaviest of each layer (grouped: every group)")
    p.add_argument("--top", type=int, default=8, help="labels per layer when -k gives none (default 8)")
    p.add_argument("--others", choices=("sum", "drop"), default="sum",
                   help="labels not shown: summed into a grey 'other' line/area (default) or dropped")
    p.add_argument("--value", choices=tuple(VALUE_COLS) + tuple(v for v in EDGE_VALUES if v not in VALUE_COLS),
                   default="frac",
                   help="y value: fraction of the bin's labeled mass (default), mass, or per 1000 molecules "
                        "of the bin (genes tables: per1k default, mass = count). `profile edge` tables only: frac = the "
                        "absolute share (of all labels), frac-rel = the relative share (after --exclude-labels or "
                        "--within), log2 and log2-rel = log2 of that share over the share at all distances together (a gap "
                        "where the bin holds less than one transcript of the label), "
                        "of-label = where the label's own transcripts lie, per-mm2 = transcripts per mm²")
    p.add_argument("--smooth", type=int, default=1,
                   help="centred rolling mean over N bins (display only; default 1 = none)")
    p.add_argument("--min-count", type=float, default=100.0,
                   help="blank bins (cells) with fewer molecules than this (default 100; a display guard, not a "
                        "tuned value)")
    p.add_argument("--stacked", action="store_true", help="stacked areas instead of lines")
    p.add_argument("--breaks", help="comma list of axis positions (um) drawn as vertical dashed lines (e.g. the "
                                    "--write-zones positions)")
    p.add_argument("--xlabel", default=None,
                   help=f"x axis label (default: '{X_LABEL}'; `profile edge` tables: '{_ep.XLABEL}')")
    p.add_argument("--facet-height", type=float, default=24.0, help="height of each facet in mm (default 24)")
    p.add_argument("--heatmap", metavar="[LAYER:]K",
                   help="profile2d table: one label's value as an s x d heatmap (d > 0 = left of the axis)")
    p.add_argument("--vmax", type=float, help="heatmap colour limit (default: 99th percentile)")
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="aggregate each layer's labels to label groups first (a groups file; see `cartoagent groups "
                        "draft`); with --heatmap, K is the group number")
    g = p.add_argument_group("tables of `profile edge`")
    g.add_argument("--panels", choices=("layer", "label"), default=None,
                   help="one panel per layer with a line per label, or one panel per label with a line per region or "
                        "Sample (default: label when the tables hold more than one region or Sample, else layer)")
    g.add_argument("--lines", metavar="NAME,NAME", help="regions or Samples to draw, in this order (default: all)")
    g.add_argument("--line-color", action="append", default=[], metavar="NAME=HEX",
                   help="colour of a region or Sample (repeatable; default: a palette)")
    g.add_argument("--median", action="store_true",
                   help="also draw the median of the lines as a thick pale line, at the distances where every line has "
                        "at least --min-count transcripts (cells); the lines then take the colour of the label")
    g.add_argument("--share-y", action="store_true", help="one y axis for all label panels")
    g.add_argument("--ncol", type=int, default=None,
                   help=f"label panels per row (default {NCOL}). --width is then the width of one panel (default "
                        f"{PANEL_MM:g} mm)")
    p.set_defaults(func=run_plot)


# ---------------------------------------------------------------- table helpers
# The kind of a table, the display values, the bins of a table, the labels shown and the grouping of a profile table
# are cartoagent-lite's (cartoagent_lite.axis_profile; docs/adr/0022-cartoagent-lite-is-the-base.md), kept once.

BIN_KEEP = _ap.BIN_KEEP
_smooth = _ap.smooth
display_values = _ap.display_values
smooth2d = _ap.smooth2d
_bin_frame = _ap.bin_frame


def _user(fn):
    """fn with lite's AxisProfileError turned into UserFixableError (exit 4), same sentence."""
    def wrapped(*a, **k):
        try:
            return fn(*a, **k)
        except _ap.AxisProfileError as e:
            raise UserFixableError(str(e)) from None
    return wrapped


table_kind = _user(_ap.table_kind)
aggregate_profile = _user(_ap.aggregate_profile)


def _prefix(args, inp, suffix=""):
    base = str(args.out) if args.out else re.sub(r"\.tsv(\.gz)?$", "", str(inp))
    if not base.endswith((".profile", ".profile2d", ".genes")):
        base += ".profile"
    return base + suffix


def _choose_labels(d, layer, keep, top, grouped=False):
    return _ap.choose_labels(d, layer, keep, top, grouped, note=log.warning)


def _members(d):
    """{K: [member K]} of a grouped table (empty for background groups: they show their name alone)."""
    if "members" not in d.columns:
        return {}
    out = {}
    for k, m, bg in zip(d["K"], d["members"], d.get("background", pd.Series(False, index=d.index))):
        out[int(k)] = [] if bool(bg) else [x for x in str(m).split(",") if x and x != "nan"]
    return out


def _palette_table(pal, layer, ks, d, grouped=False):
    """Colour/name table: --colors / input `color` column / Dataset; names from the table fill in
    where an explicit --colors table has none (name == K). Grouped tables: group colours and names, no --names."""
    explicit = layer in pal.tables
    names = {int(k): str(n) for k, n in zip(d.K, d.name)}
    hexes = None if explicit else ({int(k): c for k, c in zip(d.K, d.color)} if d["color"].notna().all() else None)
    t = pal.table(layer, ks, names=None if explicit else names, hexes=hexes, relabel=not grouped)
    if explicit:
        t["name"] = [names.get(int(k), n) if str(n) == str(int(k)) else n for k, n in zip(t["K"], t["name"])]
    return t


def _halo(c):
    """A thin dark outline for very light line colours (e.g. pale yellow) on white."""
    from matplotlib import patheffects as pe
    import matplotlib.colors as mc
    try:
        r, g, b = mc.to_rgb(c)
    except ValueError:
        return None
    if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.75:
        return [pe.Stroke(linewidth=1.6, foreground="#555555"), pe.Normal()]
    return None


# ---------------------------------------------------------------- run

def run_plot(args):
    PL._start(args)
    inp = args.inputs[0]
    for path in args.inputs:
        if not os.path.exists(path):
            raise UserFixableError(f"input not found: {path}")
    frames = [read_tsv(path) for path in args.inputs]
    if all(_ep.is_edge_table(d) for d in frames):
        return _edge(args, frames)
    if len(args.inputs) != 1:
        raise UserFixableError("cartoagent plot profile takes one table (or several <out>.edge.tsv of `cartoagent "
                               "profile edge`)")
    _edge_options_only(args)
    df = frames[0]
    if args.xlabel is None:
        args.xlabel = X_LABEL
    kind = table_kind(df)
    grouped = False
    if args.groups:
        if kind == "genes":
            raise UserFixableError("--groups applies to label profiles, not to a genes table")
        df = aggregate_profile(df, G.load_groups(args.groups))
        grouped = True
        log.info("aggregated the profile table to the groups of %s", args.groups)
    if args.label_mode is None:
        args.label_mode = "name" if grouped else "K:name"
    if args.heatmap:
        if kind != "profile2d":
            raise UserFixableError("--heatmap needs a <out>.profile2d.tsv (run `cartoagent profile axis --depth-bin UM`)")
        return _heatmap(args, df, inp, grouped)
    if kind == "profile2d":
        raise UserFixableError("a profile2d table is plotted with --heatmap [LAYER:]K")
    return _facets(args, df, inp, kind, grouped)


def _facets(args, df, inp, kind, grouped, edge=None):
    """One panel per layer (or one of gene curves), a line or an area per label. edge: what the bins of one region of a
    `profile edge` table change ({'column', 'ylabel': {layer: text}, 'params', 'inputs'}); None for the other tables."""
    pal = PL.Palette(args)
    breaks = [float(b) for b in PL._csv(args.breaks)] if args.breaks else []
    keep = PL.parse_keep(args.keep)
    if kind == "genes":
        facets = [("genes", df)]
        value = {"frac": "per1k", "mass": "count", "per1k": "per1k"}[args.value]
        if args.value == "frac":
            log.info("genes table: plotting per1k (molecules per 1000 in the bin)")
    else:
        df["K"] = df["K"].astype(int)
        layers = PL._csv(args.layers) or list(dict.fromkeys(df.layer))
        bad = [x for x in layers if x not in set(df.layer)]
        if bad:
            raise UserFixableError(f"layer(s) {bad} not in the table (have {sorted(set(df.layer))})")
        facets = [(lay, df[df.layer == lay]) for lay in layers]
        value = VALUE_COLS[args.value] if edge is None else edge["column"]
    log2 = value in _ep.LOG_VALUES
    if log2:
        facets = [(lay, d.assign(**{value: _ep.log_drawn(d[value], d["mass"])})) for lay, d in facets]
    ylab = Y_LABELS[value] if edge is None else " / ".join(dict.fromkeys(edge["ylabel"][lay] for lay, _ in facets))
    if args.smooth > 1:
        ylab += f" (rolling mean, {args.smooth} bins)"
    width = args.width or 70.0
    fh = args.facet_height
    gap = 7.0
    n = len(facets)
    top_pad = 6.0 if args.title else 2.0
    fig = P.figure(width + 95, n * fh + (n - 1) * gap + 10 + top_pad)
    shown, specs, axes = {}, [], []
    for i, (lay, d) in enumerate(facets):
        y0 = 9 + (n - 1 - i) * (fh + gap)
        ax = P.add_axes_mm(fig, 14, y0, width, fh)
        axes.append(ax)
        if kind == "genes":
            genes = list(dict.fromkeys(d.gene))
            if keep:
                log.warning("-k does not apply to a genes table; all genes are shown")
            bins = d.groupby("bin")[["s_start", "s_mid", "s_end", "bin_count"]].first().sort_index()
            series = [(gname, d[d.gene == gname].set_index("bin")[value].reindex(bins.index).to_numpy(float))
                      for gname in genes]
            colors = dict(zip(genes, P.colmod.palette(max(len(genes), 1))))
            labels = [(gname, gname, colors[gname]) for gname, _ in series]
            cov_txt = ""
        else:
            ks = _choose_labels(d, lay, keep, args.top, grouped)
            shown[lay] = ks
            bins = _bin_frame(d)
            table = _palette_table(pal, lay, ks, d, grouped)
            cmap = P.color_map(table)
            members = _members(d)
            piv = d.pivot_table(index="bin", columns="K", values=value, aggfunc="sum").reindex(bins.index) \
                if edge is None else d.set_index(["bin", "K"])[value].unstack("K").reindex(bins.index)   # empty stays so
            series = [(k, piv[k].to_numpy(float) if k in piv.columns else np.zeros(len(bins))) for k in ks]
            labels = [(k, PL._lab(args, k, P.name_map(table).get(k), members=members.get(k) if grouped else None),
                       cmap.get(k, P.colmod.MISSING_HEX)) for k in ks]
            rest = [k for k in piv.columns if k not in ks]
            if args.others == "sum" and rest and value not in NO_SUM:
                series.append(("other", piv[rest].sum(axis=1, min_count=1).to_numpy(float)))
                labels.append(("other", f"other {'groups' if grouped else 'labels'} ({len(rest)})", P.OTHER_COLOR))
            cov = bins["coverage"].to_numpy(float)
            ok = bins["bin_count"].to_numpy(float) >= args.min_count
            cov_txt = (f"  ·  coverage {np.nanmin(cov[ok]):.0%}-{np.nanmax(cov[ok]):.0%}" if ok.any() else "")
        if not series:
            raise UserFixableError(f"{lay}: nothing to draw (none of the -k labels is in the table"
                                   f"{' and --others drop' if args.others == 'drop' else ''})")
        entries = [(lab, c) for _, lab, c in labels]
        x = bins["s_mid"].to_numpy(float)
        ok = bins["bin_count"].to_numpy(float) >= args.min_count
        ys = [display_values(v, ok, args.smooth) for _, v in series]   # display only; blanked bins stay blank
        if args.stacked:
            # steps over the bin edges, so the first and last bins are as wide as the others
            xe = np.c_[bins["s_start"].to_numpy(float), bins["s_end"].to_numpy(float)].ravel()
            ax.stackplot(xe, np.repeat(np.nan_to_num(np.vstack(ys)), 2, axis=1), colors=[c for _, _, c in labels],
                         lw=0.2, edgecolor="white")
            if value in ("fraction", "fraction_rel"):
                ax.set_ylim(0, 1)
        else:
            for v, (k, lab, c) in zip(ys, labels):
                ax.plot(x, v, color=c, lw=1.0 if k != "other" else 0.8, ls="-" if k != "other" else "--",
                        path_effects=_halo(c))
            if log2:
                ax.axhline(0, color=P.MUTED, lw=0.4, zorder=0)
            else:
                ax.set_ylim(bottom=0)
        ax.set_xlim(float(bins["s_start"].min()), float(bins["s_end"].max()))
        if edge is not None and ax.get_xlim()[0] < 0 < ax.get_xlim()[1]:
            ax.axvline(0, color=P.INK, lw=0.5, ls=(0, (3, 2)), zorder=0 if not args.stacked else 3)
        for b in breaks:
            ax.axvline(b, color=P.MUTED, lw=0.5, ls=(0, (3, 2)), zorder=0)
        if (~ok).any():
            for s0, s1 in zip(bins["s_start"][~ok], bins["s_end"][~ok]):
                ax.axvspan(s0, s1, color=P.MASK_COLOR, lw=0, zorder=-1)
        ax.set_title(f"{lay}{cov_txt}", loc="left", fontsize=P.plt.rcParams["font.size"])
        ax.set_ylabel((ylab if edge is None else textwrap.fill(ylab, max(20, int(fh * 1.1))))
                      if n == 1 or i == n // 2 else "")
        if i == n - 1:
            ax.set_xlabel(args.xlabel)
        else:
            ax.tick_params(labelbottom=True)
        specs.append({"entries": entries, "y": y0 + fh})
    if args.title:
        P.fig_title(fig, args.title, axes)
    for spec in specs:
        P.place_legends(fig, [{"entries": spec["entries"], "ncol": 1 if len(spec["entries"]) <= 9 else 2}],
                        14 + width + 4, spec["y"])
    prefix = _prefix(args, inp)
    if kind == "genes" and not prefix.endswith(".genes"):
        prefix += ".genes"
    PL._finish(fig, prefix, args, {"tables": [inp] if edge is None else edge["inputs"]},
               {"kind": kind, "value": value, "shown": shown, "others": args.others, "smooth_bins": args.smooth,
                "min_count": args.min_count, "stacked": args.stacked, "breaks": breaks, "label_mode": args.label_mode,
                "groups": args.groups, **(edge["params"] if edge is not None else {})},
               {"color_sources": pal.sources})
    return PL._result(args, KIND, table_kind=kind, value=value, shown=shown, grouped=grouped,
                      **({"panels": "layer", "lines": edge["params"]["lines"]} if edge is not None else {}))


# ---------------------------------------------------------------- tables of `profile edge`

NO_SUM = ("log2_vs_all", "log2_vs_all_rel", "of_label")     # values that do not add up over labels: no 'other' line


def _edge_options_only(args):
    """Exit 4 when an option of the `profile edge` tables is given with another table."""
    given = [f for f, on in (("--panels label", args.panels == "label"), ("--lines", args.lines),
                             ("--line-color", args.line_color), ("--median", args.median), ("--share-y", args.share_y),
                             ("--ncol", args.ncol is not None), (f"--value {args.value}", args.value not in VALUE_COLS))
             if on]
    if given:
        raise UserFixableError(f"{given[0]} {EDGE_ONLY}")


def _edge_groups(df, path):
    """The bins of `profile edge` tables with the labels of each line summed to label groups."""
    groups = G.load_groups(path)
    parts = []
    for ln, d in df.groupby("line", sort=False):
        a = aggregate_profile(d, groups)
        parts.append(a.assign(line=ln, region=d["region"].iloc[0], units=d["units"].iloc[0],
                              share_of=d["share_of"].iloc[0]))
    log.info("aggregated the profile table to the groups of %s", path)
    return pd.concat(parts, ignore_index=True)


def _relative_text(args, d):
    """What the relative share of one layer is a share of, with the names of the labels when they are few."""
    text = str(d["share_of_rel"].iloc[0])
    left = " without " in text
    first = d.drop_duplicates("K").set_index("K")
    ks = [int(k) for k in first.index[first["kept"].astype(float) == (0 if left else 1)]]
    if not 0 < len(ks) <= 2:
        return text
    names = {k: PL._lab(args, k, first["name"].get(k)) for k in ks}
    named = f"{text.split(' ')[0]} {'without' if left else 'of'} {_ep.label_words(ks, names)}"
    return named if len(named) <= 60 else text


def _edge(args, frames):
    """`plot profile` on one or several <out>.edge.tsv."""
    if args.heatmap:
        raise UserFixableError("--heatmap needs a <out>.profile2d.tsv (run `cartoagent profile axis --depth-bin UM`)")
    if args.ncol is not None and args.ncol < 1:
        raise UserFixableError("--ncol must be 1 or more")
    try:
        df, have = _ep.edge_lines(list(zip(frames, args.inputs)))
    except _ep.EdgeProfileError as e:
        raise UserFixableError(str(e)) from None
    lines = PL._csv(args.lines) or have
    bad = [ln for ln in lines if ln not in have]
    if bad:
        raise UserFixableError(f"--lines {', '.join(bad)}: not in the tables (there are: {', '.join(have)})")
    df = df[df["line"].isin(lines)].reset_index(drop=True)
    df["K"] = df["K"].astype(int)
    panels = args.panels or ("label" if len(lines) > 1 else "layer")
    if panels == "layer" and len(lines) > 1:
        raise UserFixableError(f"--panels layer draws one region or Sample; pick one with --lines (there are: "
                               f"{', '.join(lines)})")
    column = EDGE_VALUES[args.value]
    if column not in df.columns or not df[column].notna().any():
        raise UserFixableError(f"--value {args.value}: the table has no relative shares (run `cartoagent profile edge` "
                               "with --exclude-labels or --within)" if column.endswith("_rel") else
                               f"--value {args.value}: the table has no values of {column}")
    if args.stacked and (panels == "label" or column in NO_SUM):
        raise UserFixableError("--stacked draws the shares or amounts of one region, one panel per layer")
    if panels == "label" and args.smooth < 1:
        raise UserFixableError("--smooth must be 1 or more")
    layers = PL._csv(args.layers) or [lay for lay in dict.fromkeys(df["layer"])
                                      if df.loc[df["layer"] == lay, column].notna().any()]
    bad = [x for x in layers if x not in set(df["layer"])]
    if bad:
        raise UserFixableError(f"layer(s) {bad} not in the table (have {sorted(set(df['layer']))})")
    units = list(dict.fromkeys(df["units"]))
    if len(units) > 1 and {"cells"} & set(units):
        raise UserFixableError(f"the tables count different things ({', '.join(units)}): draw them apart")
    grouped = bool(args.groups)
    if args.label_mode is None:
        args.label_mode = "name" if grouped else "K:name"
    rel = column.endswith("_rel")
    of, ylabel = {}, {}                          # per layer: what the drawn shares are a share of, and the y axis
    for lay in layers:
        d = df[df["layer"] == lay]
        of[lay] = sorted(set(d["share_of_rel" if rel else "share_of"].dropna().astype(str)))
        if not of[lay]:
            raise UserFixableError(f"--value {args.value}: layer {lay} has no relative shares in the table")
        if len(of[lay]) > 1:
            log.warning("%s: the lines are shares of different things (%s): do not compare their heights", lay,
                        "; ".join(of[lay]))
        text = " / ".join(of[lay]) if len(of[lay]) > 1 or not rel else _relative_text(args, d)
        ylabel[lay] = _ep.value_label(column, units[0], text, text)
    if grouped:
        if args.value not in VALUE_COLS:
            raise UserFixableError(f"--groups sums labels: --value {args.value} cannot be drawn for groups (frac, mass "
                                   "or per1k)")
        df = _edge_groups(df, args.groups)
    if args.xlabel is None:
        args.xlabel = _ep.XLABEL
    thing = "cells" if units[0] == "cells" else "transcripts"
    params = {"panels": panels, "lines": lines, "median": bool(args.median and len(lines) > 1), "share_y": args.share_y,
              "share_of": of, "units": units}
    fin = np.isfinite(df["s_start"].to_numpy(float)) & np.isfinite(df["s_end"].to_numpy(float))
    if not fin.any():
        raise UserFixableError("every bin is open at one end: there is no line to draw")
    if (~fin).any():
        log.info("%d open-ended bin(s) are in the table and not drawn",
                 len(df.loc[~fin, ["s_start", "s_end"]].drop_duplicates()))
    if panels == "label":
        return _label_panels(args, df, column, layers, lines, ylabel, params, grouped, thing)
    df = df[fin & (df["kept"] == 1).to_numpy() if rel else fin].copy()    # a label left out has no relative share
    b = df.drop_duplicates(["layer", "bin"])
    params["blank_bins"] = {lines[0]: int((b["bin_count"] < args.min_count).groupby(b["layer"]).sum().max())}
    _say_blank(params["blank_bins"], args.min_count, thing)
    args.layers = ",".join(layers)
    return _facets(args, df, args.inputs[0], "profile", grouped,
                   {"column": column, "ylabel": ylabel, "params": params, "inputs": list(args.inputs)})


def _say_blank(blank, min_count, thing):
    if any(blank.values()):
        log.info("--min-count %g %s: bins left blank: %s", min_count, thing,
                 ", ".join(f"{ln} {n}" for ln, n in blank.items() if n))


def _line_colors(args, lines):
    """{line: hex} of --line-color, the rest from a palette; {} for a single line without a colour of its own (it takes
    the colour of the label)."""
    given = {}
    for spec in args.line_color:
        name, sep, col = str(spec).rpartition("=")
        if not sep or name not in lines:
            raise UserFixableError(f"--line-color needs NAME=HEX with NAME one of {', '.join(lines)}; got '{spec}'")
        given[name] = P.colmod.rgb_to_hex(P.colmod.hex_to_rgb(col))
    if len(lines) == 1:
        return given
    return {ln: given.get(ln, c) for ln, c in zip(lines, P.colmod.palette(len(lines)))}


def _label_panels(args, df, column, layers, lines, ylabel, params, grouped, thing):
    """One small panel per label with a line per region or Sample: the figure and <prefix>.lines.tsv."""
    median = params["median"]
    if args.median and not median:
        log.info("--median: there is one line, so no median is drawn")
    if median and args.line_color:
        raise UserFixableError("--line-color does not go with --median: the lines then take the colour of the label")
    colors = _line_colors(args, lines)
    try:
        panels, info = _ep.panel_lines(df, column, args.min_count, PL.parse_keep(args.keep), args.top, lines, median,
                                       layers, grouped, note=log.warning)
    except _ep.EdgeProfileError as e:
        raise UserFixableError(str(e)) from None
    if not panels:
        raise UserFixableError("nothing to draw (none of the -k labels is in the table)")
    pal = PL.Palette(args)
    titles = []
    for lay in layers:
        d = df[df["layer"] == lay]
        mine = [p for p in panels if p["layer"] == lay]
        table = _palette_table(pal, lay, [p["K"] for p in mine], d, grouped)
        cmap, names, members = P.color_map(table), P.name_map(table), _members(d)
        for p in mine:
            p["color"] = cmap.get(p["K"], P.colmod.MISSING_HEX)
            p["name"] = names.get(p["K"], p["name"])
            titles.append(PL._lab(args, p["K"], p["name"], members=members.get(p["K"]) if grouped else None)
                          + (f" ({lay})" if len(layers) > 1 else ""))
    if args.smooth > 1:                    # display only; a blank bin stays blank
        for p in panels:
            p["series"] = [(ln, x, display_values(y, np.isfinite(y), args.smooth)) for ln, x, y in p["series"]]
            if p["median"] is not None:
                x, m = p["median"]
                p["median"] = (x, display_values(m, np.isfinite(m), args.smooth))
    ylab = " / ".join(dict.fromkeys(ylabel[lay] for lay in layers))
    if args.smooth > 1:
        ylab += f" (rolling mean, {args.smooth} bins)"
    breaks = [float(b) for b in PL._csv(args.breaks)] if args.breaks else []
    fig, _ = _ep.panels_figure(panels, colors, args.xlabel, ylab, titles, width=args.width or PANEL_MM,
                               height=args.facet_height, ncol=args.ncol or NCOL, share_y=args.share_y,
                               zero_line=column in _ep.LOG_VALUES, breaks=breaks,
                               median_label=_ep.median_words(df) if median else None, title=args.title or None)
    _say_blank(info["blank"], args.min_count, thing)

    def save(fig, prefix):
        return P.save_figure(fig, prefix, dpi=args.dpi) + [str(write_tsv(_ep.lines_table(panels), f"{prefix}.lines.tsv"))]
    PL._finish(fig, _prefix(args, args.inputs[0]), args, {"tables": list(args.inputs)},
               {"kind": "profile", "value": column, "shown": info["shown"], "smooth_bins": args.smooth,
                "min_count": args.min_count, "breaks": breaks, "label_mode": args.label_mode, "groups": args.groups,
                **params, "line_colors": colors, "blank_bins": info["blank"], "open_bins": info["open_bins"]},
               {"color_sources": pal.sources}, saver=save)
    return PL._result(args, KIND, table_kind="profile", value=column, shown=info["shown"], grouped=grouped,
                      panels="label", lines=lines, median=median)


def _heatmap(args, df, inp, grouped=False):
    spec = args.heatmap
    layer, _, k = str(spec).rpartition(":")
    try:
        k = int(k)
    except ValueError:
        raise UserFixableError(f"--heatmap needs [LAYER:]K with integer K, got '{spec}'")
    df["K"] = df["K"].astype(int)
    if not layer:
        have = sorted(set(df.loc[df.K == k, "layer"]))
        if len(have) > 1:
            raise AmbiguousError(f"label {k} exists in layers {have}; use --heatmap LAYER:{k}", choices=have)
        if not have:
            raise UserFixableError(f"label {k} not in {inp}")
        layer = have[0]
    d = df[(df.layer == layer) & (df.K == k)]
    if d.empty:
        raise UserFixableError(f"no rows for {layer}:{k} in {inp} (layers: {sorted(set(df.layer))})")
    value = VALUE_COLS[args.value]
    # edges of every bin of the table (cells without molecules stay blank)
    s_edges = np.unique(np.r_[df["s_start"].to_numpy(float), df["s_end"].to_numpy(float)])
    d_edges = np.unique(np.r_[df["d_start"].to_numpy(float), df["d_end"].to_numpy(float)])
    M_ = np.full((len(d_edges) - 1, len(s_edges) - 1), np.nan)
    si = np.searchsorted(s_edges, d["s_start"].to_numpy(float))
    di = np.searchsorted(d_edges, d["d_start"].to_numpy(float))
    v = d[value].to_numpy(float)
    ok = d["bin_count"].to_numpy(float) >= args.min_count
    M_[di[ok], si[ok]] = v[ok]
    M_ = smooth2d(M_, args.smooth)   # display only; blank cells (no molecules / < --min-count) stay blank
    pal = PL.Palette(args)
    table = _palette_table(pal, layer, [k], d, grouped)
    members = _members(d)
    name = PL._lab(args, k, P.name_map(table).get(k), members=members.get(k) if grouped else None)
    width = args.width or 70.0
    h = max(12.0, width * (d_edges[-1] - d_edges[0]) / (s_edges[-1] - s_edges[0]))
    h = min(h, 45.0)
    fig = P.figure(width + 30, h + 16)
    ax = P.add_axes_mm(fig, 14, 9, width, h)
    vmax = args.vmax or (np.nanpercentile(M_, 99) if np.isfinite(M_).any() else 1.0)
    im = ax.pcolormesh(s_edges, d_edges, np.ma.masked_invalid(M_), cmap=P.cmap(P.SEQ_CMAP), vmin=0,
                       vmax=vmax if vmax > 0 else None, shading="flat", rasterized=True)
    ax.axhline(0, color=P.MUTED, lw=0.4, ls=(0, (2, 2)))
    ax.set_xlabel(args.xlabel)
    ax.set_ylabel("d (µm; > 0 left of axis)")
    ax.set_title(PL.title_of(args, f"{layer} {name}"), loc="left")
    for b in ([float(x) for x in PL._csv(args.breaks)] if args.breaks else []):
        ax.axvline(b, color=P.INK, lw=0.5, ls=(0, (3, 2)))
    cax = P.add_axes_mm(fig, 14 + width + 3, 9, 2.5, min(h, 20))
    cb = fig.colorbar(im, cax=cax)
    cb.set_label({"fraction": "fraction", "mass": "mass", "per1k": "per 1000"}[value])
    cb.outline.set_linewidth(0.4)
    prefix = _prefix(args, inp, f".{layer}_K{k}")
    PL._finish(fig, prefix, args, {"tables": [inp]},
               {"kind": "profile2d", "layer": layer, "K": k, "value": value, "min_count": args.min_count,
                "smooth_bins": args.smooth, "vmax": float(vmax), "groups": args.groups,
                "label_mode": args.label_mode}, {"color_sources": pal.sources})
    return PL._result(args, KIND, table_kind="profile2d", value=value, layer=layer, K=k, grouped=grouped)
