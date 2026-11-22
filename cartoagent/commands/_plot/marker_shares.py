"""`cartoagent plot marker-shares`: which label each layer gives to marker molecules, as 100% stacked bars.

    cartoagent plot marker-shares OUT.marker-shares.tsv [--layers L1,L2] [--groups G.tsv] [--dots roi|gene]
        [--match SETS.tsv] [--label-mode K:name|members:name] [--colors LAYER:TSV]

Input: the <out>.marker-shares.tsv of `cartoagent composition --gene-sets` (cartoagent/markershares.py). One bar
per gene set x layer, from the pooled rows: segments are the labels' shares of the set's marker molecules
(matching labels first, then the others in label order, labels below --min-fraction in every bar lumped as 'Other
labels', and 'No call', the unlabelled share, hatched at the end). Dots: the share in the matching labels of each
ROI or each marker gene (the table's --per rows). Right column: the pooled share in the matching labels, and,
when some molecules have no label, the same share of the labelled molecules ('x% of labelled').

Several layers: one block per set (its genes and n as the header), one bar per layer. One layer: one bar per set,
its genes above it. Which label matches a set is the user's decision, recorded in the gene-sets file (`match`);
--match re-reads it from a file. --groups aggregates the labels to label groups first (a group matches when one
of its labels does, unless --match names groups).
"""

import logging
import math

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FC
from cartoagent import groups as G, markershares as MS, plotting as P
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

KIND = "marker-shares"
OTHER = "Other labels"
OTHER_K = -2
HATCH_EDGE = "#9e9e9e"
MATCH_NAMES_MAX = 30     # longer lists of matching label names are shown as 'n labels'


def register(sub):
    p = sub.add_parser(
        KIND, help="100%% stacked bars: the labels each layer gives to marker molecules, with the matching share",
        description="Draw a `cartoagent composition --gene-sets` table: one 100%% stacked bar per gene set x layer "
                    "(pooled over ROIs and genes), the unlabelled share as a hatched 'No call' segment, dots for "
                    "the share in the matching labels of each ROI or marker gene, and a right column with the "
                    "pooled share in the matching labels (and of the labelled molecules when some have no label). "
                    "The matching labels are the user's decision, recorded in the gene-sets file.",
        **FC.help_example("plot marker-shares"))
    PL._common(p, KIND, in_help="<out>.marker-shares.tsv from `cartoagent composition --gene-sets` (several are "
                                "concatenated; set x layer pairs must not repeat)")
    p.set_defaults(label_mode=None)
    p.add_argument("--layers", help="comma list: the layers to show, in this order (default: all, table order)")
    p.add_argument("--sets", help="comma list: the gene sets to show, in this order (default: all, table order)")
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="aggregate each layer's labels to label groups (a groups file); colours and order from "
                        "the file, nothing lumped")
    p.add_argument("--dots", choices=("roi", "gene", "none"),
                   help="dots per ROI or per marker gene (must be the table's --per; default: the table's)")
    p.add_argument("--match", metavar="SETS.tsv",
                   help="take each set's matching labels from this gene-sets file's match column instead of the "
                        "table's `matching` column")
    p.add_argument("--min-fraction", type=float, default=0.01,
                   help="labels whose pooled share is below this in every bar (and that match no set) are lumped "
                        "as 'Other labels' (default 0.01; 0 keeps every label; label groups are never lumped)")
    p.add_argument("--highlight", metavar="NAME",
                   help="the ROI or gene whose dot is drawn as an open diamond (e.g. the one shown in a map)")
    p.add_argument("--highlight-label", help="legend text of the highlighted dot (default: the NAME)")
    p.add_argument("--max-genes", type=int, default=8,
                   help="gene names listed in a set's header before '+n' (default 8)")
    p.add_argument("--xlabel", help="x-axis label (default '%% of marker molecules', with the number of pooled ROIs)")
    p.add_argument("--legend-ncol", type=int, default=4, help="legend columns (default 4)")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- data

def read_table(paths):
    frames = []
    for path in paths:
        try:
            df = read_tsv(path)
        except FileNotFoundError:
            raise UserFixableError(f"input not found: {path}") from None
        per = MS.per_column(df)
        miss = [c for c in MS.columns(per) if c not in df.columns]
        if miss:
            raise UserFixableError(f"{path}: not a marker-shares table, missing columns {miss} "
                                   f"(expected {' '.join(MS.columns(per))})")
        frames.append(df)
    pers = {MS.per_column(f) for f in frames}
    if len(pers) > 1:
        raise UserFixableError("the inputs mix --per roi and --per gene tables")
    tab = pd.concat(frames, ignore_index=True)
    per = pers.pop()
    pooled = tab[tab[per].astype(str) == MS.POOLED]
    if pooled.duplicated(["set", "layer", "K"]).any():
        raise UserFixableError("set x layer pairs repeat across the inputs (one table per Sample: plot them apart)")
    tab[per] = tab[per].astype(str)
    return tab


def aggregate_groups(tab, groups):
    """Shares of label groups: labels mapped per layer (groups.lookup on K and name), masses summed per set,
    layer, unit and group; No call kept. A group matches when one of its labels matches. Adds `members`."""
    per = MS.per_column(tab)
    out = []
    for lid, g in tab.groupby("layer", sort=False):
        names = {int(k): str(n) for k, n in zip(g["K"], g["name"]) if int(k) >= 0}
        _, mp = groups.lookup(lid, names)
        mem = {}
        for k, grp in sorted(mp.items()):
            mem.setdefault(grp, []).append(str(k))
        lab = g[g["K"] >= 0].copy()
        lab["group"] = lab["K"].map(lambda k: mp[int(k)])
        lab["_m"] = MS.matching_mask(lab)
        lab["_h"] = MS.has_match(lab)
        firsts = {c: (c, "first") for c in ("coverage", "total_mass", "labeled_mass", "genes", "match", "sample",
                                             "dataset") if c in lab.columns}
        agg = lab.groupby(["set", per, "group"], sort=False).agg(
            mass=("mass", "sum"), fraction=("fraction", "sum"), n_molecules=("n_molecules", "sum"),
            m=("_m", "any"), h=("_h", "any"), **firsts).reset_index()
        agg["layer"] = lid
        agg["K"] = agg["group"].map(groups.index)
        agg["name"] = agg["group"]
        agg["color"] = agg["group"].map(groups.color)
        agg["matching"] = [bool(m) if h else None for m, h in zip(agg["m"], agg["h"])]
        agg["members"] = agg["group"].map(lambda grp: "" if grp != G.UNGROUPED and groups.is_background(grp)
                                          else ",".join(mem.get(grp, [])))
        nc = g[g["K"] < 0].copy()
        nc["members"] = ""
        out += [agg.drop(columns=["group", "m", "h"]), nc]
    res = pd.concat(out, ignore_index=True)
    res["groups"] = groups.source
    return res


def _csv(s):
    return [x.strip() for x in str(s).split(",") if x.strip()] if s else []


def _select(values, want, what):
    have = list(dict.fromkeys(values))
    if not want:
        return have
    bad = [w for w in want if w not in have]
    if bad:
        raise UserFixableError(f"{what} {bad} not in the table (have {have})")
    return want


# ---------------------------------------------------------------- figure

def _rich(ax, x, y, parts, size, ha="left", va="center", coords="data"):
    """Text made of pieces with their own style ([(text, {style/weight/color})]) placed at (x, y)."""
    from matplotlib.offsetbox import AnnotationBbox, HPacker, TextArea
    boxes = [TextArea(t, textprops=dict(fontsize=size, **props)) for t, props in parts if t]
    pk = HPacker(children=boxes, align="baseline", pad=0, sep=0)
    ab = AnnotationBbox(pk, (x, y), xycoords=coords, frameon=False, pad=0, annotation_clip=False,
                        box_alignment=({"left": 0.0, "right": 1.0, "center": 0.5}[ha],
                                       {"center": 0.5, "bottom": 0.0, "top": 1.0}[va]))
    ax.add_artist(ab)
    return ab


def _genes_text(genes, max_genes):
    genes = [g for g in str(genes or "").split(",") if g]
    if max_genes and len(genes) > max_genes:
        return ", ".join(genes[:max_genes]) + f", +{len(genes) - max_genes}"
    return ", ".join(genes)


def _match_names(labels):
    txt = " + ".join(labels)
    return txt if len(txt) <= MATCH_NAMES_MAX else f"{len(labels)} labels"


def _layer_palette(pal, tab, lid, grouped):
    """{K: (label text, hex)} for a layer: --colors, else the table's colours, else the Dataset's."""
    g = tab[(tab["layer"] == lid) & (tab["K"] >= 0)].drop_duplicates("K")
    names = {int(k): str(n) for k, n in zip(g["K"], g["name"])}
    hexes = {int(k): str(c) for k, c in zip(g["K"], g["color"]) if isinstance(c, str) and c.startswith("#")}
    t = pal.table(lid, list(names), names=names, hexes=hexes or None, relabel=not grouped)
    return {int(k): (str(n), str(h)) for k, n, h in zip(t["K"], t["name"], t["hex"])}


def build_rows(tab, layers, sets, per, min_fraction, grouped):
    """[{set, layer, segments [(K, frac)], dots [(unit, share)], match, of_labelled, matching_K, n}] from the
    pooled and per-unit rows, plus the set of K kept per layer (not lumped)."""
    summ = MS.match_summary(tab)
    pooled = tab[tab[per] == MS.POOLED]
    keep = {lid: set() for lid in layers}
    for (s, lid), g in pooled[pooled["set"].isin(sets) & pooled["layer"].isin(layers)].groupby(["set", "layer"]):
        lab = g[g["K"] >= 0]
        big = lab["fraction"] >= min_fraction if not grouped else lab["fraction"] > 0
        keep[lid] |= set(lab.loc[big | MS.matching_mask(lab), "K"].astype(int))
    rows = []
    for s in sets:
        for lid in layers:
            g = pooled[(pooled["set"] == s) & (pooled["layer"] == lid)]
            if not len(g):
                log.warning("set %s has no rows for layer %s", s, lid)
                continue
            m = MS.matching_mask(g)
            lab = g[g["K"] >= 0]
            match_k = [int(k) for k in g.loc[m, "K"]]
            others = [int(k) for k in lab["K"] if int(k) not in match_k and int(k) in keep[lid]]
            segs = [(k, float(lab.loc[lab["K"] == k, "fraction"].sum())) for k in sorted(match_k) + others]
            lumped = float(lab.loc[~lab["K"].isin(match_k + others), "fraction"].sum())
            if lumped > 0:
                segs.append((OTHER_K, lumped))
            segs.append((MS.NO_CALL_K, float(g.loc[g["K"] == MS.NO_CALL_K, "fraction"].sum())))
            sm = summ[(summ["set"] == s) & (summ["layer"] == lid)]
            ps = sm[sm[per] == MS.POOLED].iloc[0]
            dots = [(str(r[per]), float(r["match_share"])) for _, r in sm[sm[per] != MS.POOLED].iterrows()
                    if np.isfinite(r["match_share"]) and r["total_mass"] > 0]
            rows.append({"set": s, "layer": lid, "segments": segs, "dots": dots,
                         "match": float(ps["match_share"]), "of_labelled": float(ps["match_share_of_labelled"]),
                         "matching_K": sorted(match_k), "n": float(ps["total_mass"]),
                         "genes": str(g["genes"].iloc[0]) if "genes" in g.columns else ""})
    return rows, keep


def draw(rows, layers, sets, per, colors, args, mode, n_units):
    """The figure (see module doc). colors: {layer: {K: (label, hex)}}."""
    import matplotlib.pyplot as plt
    from matplotlib import transforms
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    fs = args.font_size
    small = max(fs - 0.5, 5)
    multi = len(layers) > 1
    bar_mm = args.width or 90.0
    row_mm, head_mm, bar_frac = 4.4, 3.4, 0.62
    # vertical layout in mm from the top: blocks of bars
    ypos, heads, ticks = {}, [], []
    y = 0.0
    if multi:
        y += head_mm * 0.6                     # room for the one '% in matching label' header above the first set
        for s in sets:
            sr = [r for r in rows if r["set"] == s]
            if not sr:
                continue
            y += head_mm
            heads.append((y - 0.6, s, sr[0]))
            for r in sr:
                y += row_mm
                ypos[(s, r["layer"])] = y - row_mm / 2
                ticks.append((y - row_mm / 2, r["layer"]))
            y += 1.6
    else:
        y += head_mm * 0.6
        for s in sets:
            sr = [r for r in rows if r["set"] == s]
            if not sr:
                continue
            y += head_mm
            heads.append((y - 0.6, s, sr[0]))
            y += row_mm
            ypos[(s, sr[0]["layer"])] = y - row_mm / 2
            ticks.append((y - row_mm / 2, s))
    total = y
    fig = plt.figure(figsize=P.mm(bar_mm + 90, total + 30))
    ax = P.add_axes_mm(fig, 40, 26, bar_mm, total)
    ax.set_xlim(0, 100)
    ax.set_ylim(total, 0)
    bh = row_mm * bar_frac
    with plt.rc_context({"hatch.linewidth": 0.4, "hatch.color": HATCH_EDGE}):
        for r in rows:
            yc = ypos.get((r["set"], r["layer"]))
            if yc is None:
                continue
            left = 0.0
            for k, w in r["segments"]:
                w = 100 * w
                if w <= 0:
                    continue
                if k == MS.NO_CALL_K:
                    ax.barh(yc, w, left=left, height=bh, color="white", edgecolor=HATCH_EDGE, linewidth=0.4,
                            hatch="////", zorder=2)
                else:
                    hx = P.OTHER_COLOR if k == OTHER_K else colors[r["layer"]].get(k, ("", P.colmod.MISSING_HEX))[1]
                    ax.barh(yc, w, left=left, height=bh, color=hx, edgecolor="none", linewidth=0, zorder=2)
                left += w
            for unit, v in r["dots"]:
                hl = args.highlight is not None and unit == args.highlight
                if hl:
                    ax.plot(100 * v, yc, marker="D", ms=3.2, mfc="white", mec="black", mew=0.6, ls="none", zorder=5)
                elif per == "gene":
                    ax.plot(100 * v, yc, marker="o", ms=2.6, mfc="black", mec="white", mew=0.4, ls="none", zorder=4)
                else:
                    ax.plot(100 * v, yc, marker="o", ms=2.6, mfc="black", mec="black", mew=0.4, ls="none", zorder=4)
            if np.isfinite(r["match"]):
                parts = [(f"{100 * r['match']:.1f}%", {"weight": "bold"})]
                if np.isfinite(r["of_labelled"]) and abs(r["of_labelled"] - r["match"]) >= 0.0005:
                    parts.append((f"  ({100 * r['of_labelled']:.1f}% of labelled)", {}))
                if not multi and r["matching_K"]:
                    parts.append(("  " + _match_names([colors[r["layer"]].get(k, (str(k), ""))[0]
                                                       for k in r["matching_K"]]), {}))
                _rich(ax, 103, yc, parts, fs)
            else:
                ax.text(103, yc, "no match given", va="center", ha="left", fontsize=small, color=P.MUTED)
    any_match = any(np.isfinite(r["match"]) for r in rows)
    for yh, s, r in heads:
        genes = _genes_text(r["genes"], args.max_genes)
        if multi:
            parts = [(f"{s} markers (", {}), (genes, {"style": "italic"}), (f"; n = {r['n']:,.0f})", {})]
            _rich(ax, 0, yh, parts, fs, va="bottom")
        else:
            parts = [(genes, {"style": "italic", "color": "#333333"}), (f"  (n = {r['n']:,.0f})", {"color": "#333333"})]
            _rich(ax, 0, yh, parts, small, va="bottom")
    if any_match:                              # one column header, on its own line (a long set title never meets it)
        ax.text(103, 0.2, "% in matching label", ha="left", va="bottom", fontsize=small, color="#333333")
    ax.set_yticks([t for t, _ in ticks], [lab for _, lab in ticks], fontweight="bold", fontsize=fs)
    ax.tick_params(axis="y", length=0)
    ax.set_xticks([0, 25, 50, 75, 100])
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    xl = args.xlabel or ("% of marker molecules" + (f" ({n_units} {'ROIs' if per == 'roi' else 'genes'} pooled)"
                                                    if per == "roi" and n_units > 1 else ""))
    ax.set_xlabel(xl, fontsize=small)
    # legend: the labels drawn, Other labels, No call, dots
    seen, handles = set(), []
    for lid in layers:
        for r in rows:
            if r["layer"] != lid:
                continue
            for k, w in r["segments"]:
                if k < 0 or w <= 0 or (lid, k) in seen:
                    continue
                seen.add((lid, k))
    for lid in layers:
        for k in sorted(k for (l2, k) in seen if l2 == lid):
            lab, hx = colors[lid].get(k, (str(k), P.colmod.MISSING_HEX))
            handles.append(Patch(fc=hx, ec="none", label=(f"{lid} {lab}" if multi and not mode["grouped"] else lab)))
    if mode["grouped"] and multi:   # one entry per group, not per layer
        uniq = {}
        for h in handles:
            uniq.setdefault(h.get_label(), h)
        handles = list(uniq.values())
    if any(k == OTHER_K for r in rows for k, w in r["segments"] if w > 0):
        handles.append(Patch(fc=P.OTHER_COLOR, ec="none", label=OTHER))
    if any(k == MS.NO_CALL_K for r in rows for k, w in r["segments"] if w > 0):
        handles.append(Patch(fc="white", ec=HATCH_EDGE, lw=0.4, hatch="////", label="No call (not labelled)"))
    if any(r["dots"] for r in rows):
        if per == "gene":
            handles.append(Line2D([], [], marker="o", ls="none", mfc="black", mec="white", mew=0.4, ms=2.8,
                                  label="Each marker gene"))
        else:
            handles.append(Line2D([], [], marker="o", ls="none", mfc="black", mec="black", ms=2.6, label="Each ROI"))
        if args.highlight and any(u == args.highlight for r in rows for u, _ in r["dots"]):
            handles.append(Line2D([], [], marker="D", ls="none", mfc="white", mec="black", mew=0.6, ms=3.2,
                                  label=args.highlight_label or args.highlight))
    with plt.rc_context({"hatch.linewidth": 0.4, "hatch.color": HATCH_EDGE}):
        off = transforms.offset_copy(ax.transAxes, fig=fig, y=-8.0 * P.MM, units="inches")
        ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0, 0), bbox_transform=off,
                  ncol=max(1, min(args.legend_ncol, math.ceil(len(handles) / 2))), frameon=False, fontsize=small,
                  handlelength=1.1, handleheight=0.9, columnspacing=1.0, handletextpad=0.4)
    if args.title:
        ax.set_title(args.title, loc="left", fontsize=fs + 0.5, pad=10)
    return fig


def run(args):
    PL._start(args)
    tab = read_table(args.inputs)
    if args.match:
        tab = MS.recompute_matching(tab, MS.read_gene_sets(args.match))
    grouped = "groups" in tab.columns and tab["groups"].notna().any()
    if args.groups:
        if grouped:
            raise UserFixableError("the table is already grouped (composition --groups): drop --groups")
        tab = aggregate_groups(tab, G.load_groups(args.groups))
        if args.match:   # group names in the match file
            tab = MS.recompute_matching(tab, MS.read_gene_sets(args.match))
        grouped = True
    if args.label_mode is None:
        args.label_mode = "name" if grouped else "K:name"
    per = MS.per_column(tab)
    dots = args.dots or per
    if dots not in ("none", per):
        raise UserFixableError(f"--dots {dots}: the table has rows per {per} (rerun composition with --per {dots})")
    if dots == "none":
        tab = tab[tab[per] == MS.POOLED]
    layers = _select(tab["layer"].astype(str), _csv(args.layers), "layers")
    sets = _select(tab["set"].astype(str), _csv(args.sets), "sets")
    tab = tab[tab["layer"].isin(layers) & tab["set"].isin(sets)].copy()
    pal = PL.Palette(args)
    members = PL.table_members(tab) if grouped else {}
    colors = {}
    # label groups over several layers: one legend entry per group, so names only (members differ by layer)
    shared_names = grouped and len(layers) > 1
    for lid in layers:
        base = _layer_palette(pal, tab, lid, grouped)
        mem = members.get(lid, {})
        colors[lid] = {k: (n if shared_names else PL._lab(args, k, n, members=mem.get(k)), h)
                       for k, (n, h) in base.items()}
    rows, keep = build_rows(tab, layers, sets, per, 0.0 if grouped else args.min_fraction, grouped)
    if not rows:
        raise UserFixableError("nothing to draw: no set x layer rows")
    n_units = tab.loc[tab[per] != MS.POOLED, per].nunique()
    fig = draw(rows, layers, sets, per, colors, args, {"grouped": grouped}, n_units)
    prefix = PL._out_prefix(args, KIND, args.inputs[0])
    params = {"layers": layers, "sets": sets, "per": per, "dots": dots, "groups": args.groups, "match": args.match,
              "min_fraction": args.min_fraction, "highlight": args.highlight, "label_mode": args.label_mode}
    notes = {"rows": [{"set": r["set"], "layer": r["layer"], "n": r["n"], "match_share": r["match"],
                       "match_share_of_labelled": r["of_labelled"], "matching_K": r["matching_K"]} for r in rows]}
    PL._finish(fig, prefix, args, {"tables": [str(p) for p in args.inputs]}, params, notes)
    return PL._result(args, KIND, rows=notes["rows"])
