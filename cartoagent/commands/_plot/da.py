"""`cartoagent plot da`: strip plots of per-Sample Factor shares by group, from `cartoagent da samples`.

    cartoagent plot da OUT.da.tsv [--factors K,K | --top 12] [--contrast A_vs_B] [--pairs] [--ncol 4] [-o PREFIX]

Input: <out>.da.tsv (or <out>.da.shares.tsv) of `da samples`; the per-Sample shares are read from the
<out>.da.shares.tsv beside it. One small panel per Factor: one dot per Sample (its share of the Sample's mass, in %),
groups along x in the order of the analysis with n under each, a bar at each group median, and the contrast's
log2 fold of medians and q printed above (read from the table: plotting computes no statistics). Factors: --factors,
else the --top Factors of the contrast by q (descriptive runs: flagged first), then by |log2 fold|. --pairs joins
the two Samples of each pair (the --pair-by field) with a grey line. Writes <prefix>.da.pdf/.png, a
<prefix>.da.caption.md that describes what is drawn, and <prefix>.da.plot.provenance.json.
"""

import json
import logging
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FC
from cartoagent import plotting as P
from cartoagent.cli import echo
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

KIND = "da"
# categorical slots in fixed order (dataviz reference palette, light mode); groups are also labelled on the axis
GROUP_COLORS = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300")
PANEL_W_PER_GROUP = 9.0   # mm
PANEL_H = 30.0            # mm


def register(sub):
    p = sub.add_parser(
        KIND, help="strip plots of per-Sample Factor shares by group (from `da samples`)",
        description="Draw a `cartoagent da samples` result: one panel per Factor with one dot per Sample (its "
                    "share of the Sample's mass), groups in the analysis order with n, a bar at each group "
                    "median, and the contrast's log2 fold of medians and q from the table. Writes "
                    "<prefix>.da.pdf/.png, <prefix>.da.caption.md and <prefix>.da.plot.provenance.json.",
        **FC.help_example("plot da"))
    PL._common(p, KIND, in_help="<out>.da.tsv (or <out>.da.shares.tsv) from `cartoagent da samples`; the "
                                "<out>.da.shares.tsv beside it supplies the per-Sample shares")
    p.add_argument("--factors", help="comma list of Factor ids to draw, in this order (default: --top)")
    p.add_argument("--top", type=int, default=12,
                   help="without --factors: the Factors with the smallest q in --contrast (descriptive: flagged "
                        "first), then the largest |log2 fold| (default 12)")
    p.add_argument("--contrast", help="contrast A_vs_B whose log2 fold and q are printed and rank the Factors "
                                      "(default: first group vs last group)")
    p.add_argument("--pairs", action="store_true", help="join the two Samples of each pair (the --pair-by field)")
    p.add_argument("--ncol", type=int, default=4, help="panels per row (default 4)")
    p.add_argument("--log-y", action="store_true", help="log10 y axis (shares spanning several orders)")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- data

def _stem(path):
    s = re.sub(r"\.tsv(\.gz)?$", "", str(path))
    return re.sub(r"\.da(\.shares)?$", "", s)


def read_inputs(path):
    """(contrast table or None, shares table, stem) from a .da.tsv or .da.shares.tsv path."""
    stem = _stem(path)
    shares_p = Path(f"{stem}.da.shares.tsv")
    da_p = Path(f"{stem}.da.tsv")
    if not Path(path).exists():
        raise UserFixableError(f"input not found: {path}")
    if not shares_p.exists():
        raise UserFixableError(f"{shares_p} not found: `plot da` needs the per-Sample shares written by "
                               "`cartoagent da samples` beside the .da.tsv")
    shares = read_tsv(shares_p, dtype={"sample": str, "group": str, "pair": str, "unit": str})
    need = {"sample", "group", "group_rank", "K", "name", "share_pct"}
    miss = need - set(shares.columns)
    if miss:
        raise UserFixableError(f"{shares_p}: not a da shares table, missing {sorted(miss)}")
    tab = read_tsv(da_p, dtype={"group_a": str, "group_b": str}) if da_p.exists() else None
    return tab, shares, stem


def group_order(shares):
    g = shares.drop_duplicates("group").sort_values("group_rank")
    return [str(x) for x in g["group"] if int(g.loc[g["group"] == x, "group_rank"].iloc[0]) >= 0]


def pick_contrast(tab, order, want=None):
    if tab is None:
        return None
    names = list(dict.fromkeys(tab["contrast"]))
    if want:
        if want not in names:
            raise UserFixableError(f"--contrast {want} not in the table (contrasts: {', '.join(names)})")
        return want
    end = f"{order[0]}_vs_{order[-1]}"
    return end if end in names else (names[0] if names else None)


def pick_factors(tab, shares, contrast, factors=None, top=12):
    have = list(dict.fromkeys(int(k) for k in shares["K"]))
    if factors:
        try:
            want = [int(x) for x in factors.split(",") if x.strip()]
        except ValueError:
            raise UserFixableError(f"--factors takes Factor ids K,K, got '{factors}'") from None
        bad = [k for k in want if k not in have]
        if bad:
            raise UserFixableError(f"--factors {bad} not in the table")
        return want
    if tab is None or contrast is None:
        return have[:top]
    t = tab[tab["contrast"] == contrast].copy()
    t["_a"] = -t["log2fc"].abs()
    if "flagged" in t.columns:
        t["_f"] = ~t["flagged"].astype(str).str.lower().isin(("true", "1"))
        t = t.sort_values(["_f", "_a", "K"])
    else:
        t = t.sort_values(["q", "_a", "K"], na_position="last")
    return [int(k) for k in t["K"].head(top)]


def _read_prov(stem):
    p = Path(f"{stem}.da.provenance.json")
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- figure

def _jitter(n, width=0.18):
    """Deterministic offsets spreading n dots across a group slot."""
    if n <= 1:
        return np.zeros(n)
    return np.linspace(-width, width, n)


def draw(shares, factors, order, stats_by_k, args, labels):
    import matplotlib.pyplot as plt
    ncol = max(1, min(args.ncol, len(factors)))
    nrow = math.ceil(len(factors) / ncol)
    pw = (args.width or PANEL_W_PER_GROUP * len(order) + 6.0)
    gap_x, gap_y, left, top_m, bottom = 12.0, 16.0, 12.0, 6.0, 12.0
    W = left + ncol * pw + (ncol - 1) * gap_x + 4.0
    H = top_m + nrow * PANEL_H + (nrow - 1) * gap_y + bottom
    fig = plt.figure(figsize=P.mm(W, H))
    gcol = {g: GROUP_COLORS[i] if i < len(GROUP_COLORS) else P.OTHER_COLOR for i, g in enumerate(order)}
    n_per = shares.drop_duplicates("sample").groupby("group")["sample"].count().to_dict()
    for i, k in enumerate(factors):
        r, c = divmod(i, ncol)
        x0 = left + c * (pw + gap_x)
        y0 = bottom + (nrow - 1 - r) * (PANEL_H + gap_y)
        ax = P.add_axes_mm(fig, x0, y0, pw, PANEL_H)
        d = shares[shares["K"] == k]
        for gi, g in enumerate(order):
            v = d[d["group"] == g].sort_values("share_pct")
            if not len(v):
                continue
            xs = gi + _jitter(len(v))
            ax.scatter(xs, v["share_pct"], s=9, color=gcol[g], edgecolors="white", linewidths=0.4, zorder=3)
            med = float(np.median(v["share_pct"]))
            ax.plot([gi - 0.3, gi + 0.3], [med, med], color=P.INK, lw=0.9, zorder=2.5, solid_capstyle="butt")
        if args.pairs and "pair" in d.columns:
            pos = {}
            for gi, g in enumerate(order):
                v = d[d["group"] == g].sort_values("share_pct")
                for xo, (_, row) in zip(_jitter(len(v)), v.iterrows()):
                    pos[row["sample"]] = (gi + xo, row["share_pct"])
            for _, pg in d[d["pair"].fillna("").astype(str) != ""].groupby("pair"):
                pts = [pos[s] for s in pg["sample"] if s in pos]
                if len(pts) == 2:
                    ax.plot([pts[0][0], pts[1][0]], [pts[0][1], pts[1][1]], color=P.OTHER_COLOR, lw=0.5, zorder=2)
        ax.set_xlim(-0.6, len(order) - 0.4)
        ax.set_xticks(range(len(order)), [f"{g}\n(n={n_per.get(g, 0)})" for g in order])
        if args.log_y:
            ax.set_yscale("log")
        else:
            ax.set_ylim(bottom=0)
        ax.set_ylabel("% of Sample" if c == 0 else "")
        st = stats_by_k.get(k)
        ax.set_title(labels[k], loc="left", fontsize=args.font_size, pad=9 if st else 3)
        if st:
            ax.text(0, 1.03, st, transform=ax.transAxes, ha="left", va="bottom", fontsize=max(args.font_size - 1, 5),
                    color=P.MUTED)
    if args.title:
        fig.suptitle(args.title, x=left / W, ha="left", y=1 - 0.5 / H, fontsize=args.font_size + 0.5)
    return fig


def stat_text(tab, contrast, k):
    if tab is None or contrast is None:
        return None
    r = tab[(tab["contrast"] == contrast) & (tab["K"] == k)]
    if not len(r):
        return None
    r = r.iloc[0]
    lfc = f"log2FC {r['log2fc']:+.2f}"
    if pd.isna(r.get("q")):
        flag = str(r.get("flagged", "")).lower() in ("true", "1")
        return f"{lfc}{' (flagged)' if flag else ''}, no test"
    q = r["q"]
    return f"{lfc}, q {q:.2g}" if q >= 1e-3 else f"{lfc}, q {q:.1e}"


def caption(order, contrast, tab, shares, prov, factors, test, names_note):
    n = shares.drop_duplicates("sample").groupby("group")["sample"].count().to_dict()
    group_by = ((prov.get("params") or {}).get("group_by")) or "group"
    parts = [f"Share of each Factor in each Sample (% of the Sample's mass; one dot per Sample), by {group_by}: "
             + ", ".join(f"{g} (n = {n.get(g, 0)})" for g in order) + ". Bars: group medians."]
    if contrast and tab is not None:
        a, b = contrast.split("_vs_", 1) if "_vs_" in contrast else (contrast, "")
        if test and test.startswith("descriptive"):
            parts.append(f"Text: log2 fold of the medians, {b} over {a} (> 0 = higher in {b}); descriptive, no test.")
        else:
            parts.append(f"Text: log2 fold of the medians, {b} over {a} (> 0 = higher in {b}), and the Benjamini-"
                         f"Hochberg q of a two-sided rank-sum permutation test ({test}) over all Factors of the "
                         "contrast.")
            if test and test.startswith("within-section"):
                parts.append("The test is over spatial blocks of the same sections: a difference consistent across "
                             "the tissue, not replicated across Samples.")
    parts.append(f"Factors shown: {', '.join(str(k) for k in factors)}.")
    if names_note:
        parts.append(f"Factor names are {names_note}.")
    return " ".join(parts) + "\n"


def run(args):
    PL._start(args)
    if len(args.inputs) != 1:
        raise UserFixableError("plot da draws one `da samples` result: give one .da.tsv")
    if args.top < 1 or args.ncol < 1:
        raise UserFixableError("--top and --ncol must be at least 1")
    tab, shares, stem = read_inputs(args.inputs[0])
    shares["K"] = shares["K"].astype(int)
    if tab is not None:
        tab["K"] = tab["K"].astype(int)
    order = group_order(shares)
    shares = shares[shares["group"].isin(order)]
    contrast = pick_contrast(tab, order, args.contrast)
    factors = pick_factors(tab, shares, contrast, args.factors, args.top)
    names = dict(zip(shares["K"].astype(int), shares["name"].astype(str)))
    labels = {k: PL._lab(args, k, names.get(k, str(k))) for k in factors}
    stats_by_k = {k: stat_text(tab, contrast, k) for k in factors}
    prov = _read_prov(stem)
    test = None if tab is None else str(tab["test"].iloc[0]) if "test" in tab.columns and len(tab) else None
    names_note = (prov.get("notes") or {}).get("names_note")
    fig = draw(shares, factors, order, stats_by_k, args, labels)
    prefix = PL._out_prefix(args, KIND, f"{stem}.da.tsv")
    params = {"factors": factors, "contrast": contrast, "order": order, "pairs": args.pairs, "log_y": args.log_y}
    notes = {"test": test, "names_note": names_note}
    paths = PL._finish(fig, prefix, args, {"table": str(args.inputs[0]), "shares": f"{stem}.da.shares.tsv"},
                       params, notes)
    cap = None
    if paths:
        cap = Path(f"{prefix}.caption.md")
        cap.write_text(caption(order, contrast, tab, shares, prov, factors, test, names_note))
        echo(str(cap))
    return PL._result(args, KIND, factors=factors, contrast=contrast, order=order,
                      caption=str(cap) if cap else None)
