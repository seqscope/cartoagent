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
"""

import logging
import os
import re

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FC
from cartoagent import groups as G, plotting as P
from cartoagent.commands import plot as PL
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.profile import PROFILE_COLS
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

KIND = "profile"
VALUE_COLS = {"frac": "fraction", "mass": "mass", "per1k": "per1k"}
Y_LABELS = {"fraction": "fraction of labeled mass", "mass": "molecules (mass)", "per1k": "per 1000 molecules",
            "count": "molecules"}


def register(sub):
    p = sub.add_parser(
        KIND, help="lines / stacked areas of a `cartoagent profile axis` table along the axis; --heatmap for one "
                   "label over s x d",
        description="Draw a profile table of `cartoagent profile axis`: label curves per layer (one facet each) "
                    "along the axis, stacked areas (--stacked), gene curves (a .profile.genes.tsv), or one label "
                    "as an s x d heatmap (--heatmap, a .profile2d.tsv). Bins below --min-count molecules are "
                    "blanked; --smooth is for display only. --groups draws label groups (curves labelled with "
                    "their member K under --label-mode members:name).",
        **FC.help_example("plot profile"))
    PL._common(p, KIND, in_help="<out>.profile.tsv, <out>.profile.genes.tsv or (with --heatmap) "
                                "<out>.profile2d.tsv from `cartoagent profile axis` (one file)")
    p.set_defaults(label_mode=None)
    p.add_argument("--layers", "-l", help="comma list of layers to show, one facet each, in order (default: all)")
    p.add_argument("--keep", "-k", action="append", default=[], metavar="[LAYER:]K,K",
                   help="labels to show (K,K for every layer, LAYER:K,K for one; repeatable). "
                        "Default: the --top heaviest of each layer (grouped: every group)")
    p.add_argument("--top", type=int, default=8, help="labels per layer when -k gives none (default 8)")
    p.add_argument("--others", choices=("sum", "drop"), default="sum",
                   help="labels not shown: summed into a grey 'other' line/area (default) or dropped")
    p.add_argument("--value", choices=tuple(VALUE_COLS), default="frac",
                   help="y value: fraction of the bin's labeled mass (default), mass, or per 1000 molecules "
                        "of the bin (genes tables: per1k default, mass = count)")
    p.add_argument("--smooth", type=int, default=1,
                   help="centred rolling mean over N bins (display only; default 1 = none)")
    p.add_argument("--min-count", type=float, default=100.0,
                   help="blank bins (cells) with fewer molecules than this (default 100; a display guard, not a "
                        "tuned value)")
    p.add_argument("--stacked", action="store_true", help="stacked areas instead of lines")
    p.add_argument("--breaks", help="comma list of axis positions (um) drawn as vertical dashed lines (e.g. the "
                                    "--write-zones positions)")
    p.add_argument("--xlabel", default="position along the axis (µm)", help="x axis label")
    p.add_argument("--facet-height", type=float, default=24.0, help="height of each facet in mm (default 24)")
    p.add_argument("--heatmap", metavar="[LAYER:]K",
                   help="profile2d table: one label's value as an s x d heatmap (d > 0 = left of the axis)")
    p.add_argument("--vmax", type=float, help="heatmap colour limit (default: 99th percentile)")
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="aggregate each layer's labels to label groups first (a groups file; see `cartoagent groups "
                        "draft`); with --heatmap, K is the group number")
    p.set_defaults(func=run_plot)


# ---------------------------------------------------------------- table helpers

def table_kind(df):
    """'genes', 'profile2d' or 'profile' from the columns; UserFixableError for anything else."""
    if "gene" in df.columns:
        return "genes"
    if "dbin" in df.columns:
        return "profile2d"
    miss = [c for c in PROFILE_COLS if c not in df.columns]
    if miss:
        raise UserFixableError(f"not a profile table: missing columns {miss} (expected {' '.join(PROFILE_COLS)})")
    return "profile"


def _prefix(args, inp, suffix=""):
    base = str(args.out) if args.out else re.sub(r"\.tsv(\.gz)?$", "", str(inp))
    if not base.endswith((".profile", ".profile2d", ".genes")):
        base += ".profile"
    return base + suffix


def _smooth(v, n):
    if n <= 1:
        return v
    return pd.Series(v).rolling(n, center=True, min_periods=1).mean().to_numpy()


def display_values(v, ok, n):
    """Values drawn for one series: bins failing --min-count (ok False) are NaN, the centred rolling
    mean over n bins uses the remaining bins only and never fills a blanked bin."""
    v = np.where(ok, np.asarray(v, dtype=float), np.nan)
    return np.where(ok, _smooth(v, n), np.nan) if n > 1 else v


def smooth2d(M, n):
    """Rolling mean over n s-columns of a (d x s) matrix; NaN cells (blank) stay NaN."""
    if n <= 1:
        return M
    valid = np.isfinite(M)
    out = pd.DataFrame(M).T.rolling(n, center=True, min_periods=1).mean().T.to_numpy().copy()
    out[~valid] = np.nan
    return out


def _bin_frame(d):
    """One row per bin: s_start s_mid s_end bin_count coverage (first row of each bin)."""
    cols = [c for c in ("s_start", "s_mid", "s_end", "bin_count", "coverage") if c in d.columns]
    return d.groupby("bin")[cols].first().sort_index()


def _choose_labels(d, layer, keep, top, grouped=False):
    tot = d.groupby("K")["mass"].sum().sort_values(ascending=False)
    want = keep.get(layer, []) + [k for k in keep.get("*", []) if k not in keep.get(layer, [])]
    if want:
        absent = [k for k in want if k not in tot.index]
        if absent:
            log.warning("%s: label(s) %s not in the table", layer, absent)
        return [k for k in want if k in tot.index]
    if grouped:   # every group, in group order (no lumping)
        return sorted(int(k) for k in tot.index)
    return [int(k) for k in tot.index[:top] if tot[k] > 0]


BIN_KEEP = ("s_start", "s_mid", "s_end", "dbin", "d_start", "d_mid", "d_end", "coverage", "bin_molecules",
            "bin_count", "labeled_mass", "weight", "sample", "dataset")


def aggregate_profile(df, groups):
    """A profile or profile2d table (label level) -> group level per (layer, bin[, dbin]): mass and n_molecules
    summed; fraction = mass / the bin's labelled mass; per1k = 1000 * mass / bin_count; coverage and the bin columns
    kept. K = group K (groups.index), name = group, color = group colour, plus `members` ('K,K'), `background` and
    `groups` (the file)."""
    if "groups" in df.columns and df["groups"].notna().any():
        raise UserFixableError("this profile table is already grouped (has a `groups` column)")
    names = {lid: dict(zip(g["K"].astype(int), g["name"].astype(str))) for lid, g in df.groupby("layer", sort=False)}
    keys = ["layer", "bin"] + (["dbin"] if "dbin" in df.columns else [])
    parts = []
    for lid, g in df.groupby("layer", sort=False):
        mp = groups.resolve(lid, names[lid])
        g = g.assign(group=g["K"].astype(int).map(lambda k: mp.get(int(k), G.UNGROUPED)))
        mem = {}
        for k, grp in sorted(mp.items()):
            mem.setdefault(grp, []).append(str(int(k)))
        carry = [c for c in BIN_KEEP if c in g.columns and c not in keys]
        agg = g.groupby(keys + ["group"], sort=False).agg(
            mass=("mass", "sum"), n_molecules=("n_molecules", "sum"), **{c: (c, "first") for c in carry})
        agg = agg.reset_index()
        lab = agg.groupby(keys)["mass"].transform("sum")
        bc = agg["bin_count"] if "bin_count" in agg.columns else np.nan
        with np.errstate(invalid="ignore", divide="ignore"):
            agg["fraction"] = np.where(lab > 0, agg["mass"] / lab, np.nan)
            agg["per1k"] = 1000.0 * agg["mass"] / bc
        agg["K"] = agg["group"].map(groups.index)
        agg["name"] = agg["group"]
        agg["color"] = agg["group"].map(groups.color)
        agg["members"] = agg["group"].map(lambda grp: ",".join(mem.get(grp, [])))
        agg["background"] = agg["group"].map(groups.is_background)
        parts.append(agg.drop(columns="group"))
    out = pd.concat(parts, ignore_index=True)
    out["groups"] = groups.source
    first = [c for c in (["layer", "bin", "s_start", "s_mid", "s_end", "dbin", "d_start", "d_mid", "d_end", "K",
                          "name", "color", "mass", "fraction", "per1k", "n_molecules", "coverage"]) if c in out.columns]
    out = out[first + [c for c in out.columns if c not in first]]
    return out.sort_values(keys + ["K"], kind="stable").reset_index(drop=True)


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
    if len(args.inputs) != 1:
        raise UserFixableError("cartoagent plot profile takes one table")
    inp = args.inputs[0]
    if not os.path.exists(inp):
        raise UserFixableError(f"input not found: {inp}")
    df = read_tsv(inp)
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
        value = VALUE_COLS[args.value]
    ylab = Y_LABELS[value]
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
            piv = d.pivot_table(index="bin", columns="K", values=value, aggfunc="sum").reindex(bins.index)
            series = [(k, piv[k].to_numpy(float) if k in piv.columns else np.zeros(len(bins))) for k in ks]
            labels = [(k, PL._lab(args, k, P.name_map(table).get(k), members=members.get(k) if grouped else None),
                       cmap.get(k, P.colmod.MISSING_HEX)) for k in ks]
            rest = [k for k in piv.columns if k not in ks]
            if args.others == "sum" and rest:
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
            if value == "fraction":
                ax.set_ylim(0, 1)
        else:
            for v, (k, lab, c) in zip(ys, labels):
                ax.plot(x, v, color=c, lw=1.0 if k != "other" else 0.8, ls="-" if k != "other" else "--",
                        path_effects=_halo(c))
            ax.set_ylim(bottom=0)
        ax.set_xlim(float(bins["s_start"].min()), float(bins["s_end"].max()))
        for b in breaks:
            ax.axvline(b, color=P.MUTED, lw=0.5, ls=(0, (3, 2)), zorder=0)
        if (~ok).any():
            for s0, s1 in zip(bins["s_start"][~ok], bins["s_end"][~ok]):
                ax.axvspan(s0, s1, color=P.MASK_COLOR, lw=0, zorder=-1)
        ax.set_title(f"{lay}{cov_txt}", loc="left", fontsize=P.plt.rcParams["font.size"])
        ax.set_ylabel(ylab if n == 1 or i == n // 2 else "")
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
    PL._finish(fig, prefix, args, {"tables": [inp]},
               {"kind": kind, "value": value, "shown": shown, "others": args.others, "smooth_bins": args.smooth,
                "min_count": args.min_count, "stacked": args.stacked, "breaks": breaks, "label_mode": args.label_mode,
                "groups": args.groups},
               {"color_sources": pal.sources})
    return PL._result(args, KIND, table_kind=kind, value=value, shown=shown, grouped=grouped)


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
