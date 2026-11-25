"""`cartoagent sankey`: label flows across N annotation layers (in a given order) within ROI(s) or a bbox.

    cartoagent sankey DATASET -l xeniumranger-cell,t12-f48 -r glom.geojson -o results/glom
    cartoagent sankey DATASET -s SAMPLE -l t12-f24,t12-f48,cartloader-cell --bbox 800,3900,1100,4200 -o results/box

Mass (per ROI, from the molecule table extracted from the Catalog's PMTiles, or on a local Run directory from
its FICTURE2 output: --source auto|pmtiles|fic, docs/adr/0010, the Route taken in the provenance and the JSON; every
molecule carries its full `count` through every column):
- soft (default): each layer's top-k posteriors are renormalised per molecule to sum to 1 over
  its slots (P_i / sum P; FICTURE2 top-3 sums are ~0.999, so this only closes the books). The flow
  between consecutive layers A -> B is sum over molecules of count * P_A(k) * P_B(l), the same
  soft joint as `cartoagent crosstab` (without the renormalisation). Node mass = sum count * P(k), so a
  node's outgoing and incoming flows both add up to its mass.
- --hard: K1 only, weight count.
- One mass scale for all columns. Missing labels (K = -1: outside cells, no decode, ...) go to an
  'Unlabeled' node of that layer, so every column sums to the ROI's molecule count. --drop-unlabeled
  instead keeps only molecules labeled in every layer (all columns then sum to that count). Coverage
  per layer (labeled count / count) and the share labeled in all layers are always reported (log, node
  table, figure footers, JSON).
- --groups FILE (cartoagent/groups.py) maps labels to groups first (slots of one molecule in the
  same group merged). Without groups, labels below --min-node of their column (default 0.01) are
  lumped into one 'Other labels' node per layer (logged; the TSVs keep the K list).
- --group-mode color keeps one node per label instead, coloured by its group and ordered by group then mass
  (--group-headers brackets each group's nodes on the outer columns). Its flows summed by group equal the merged
  ones (soft weights); each run checks that against the merged Sankey (provenance `group_flow_check`). With
  --hard the merged view takes the group of the largest summed posterior, so the two views may differ there.
- Node labels: --label-mode K | name | K:name | members:name | 'name (members)' (a group node lists the
  layer's K it holds: '10, 37 Macrophage'), --max-members, --name-genes (plotting.label_text).
- Print look (the figure only; tables unchanged): --total-width-mm (the whole page, labels included, saved uncropped),
  --align top, --node-gap-mm MM[,SMALL], --label-collide down, --no-label-box, --band-alpha, --node-outline-color.
  Their defaults draw the figure exactly as before. With --total-width-mm the side margins are measured from the
  labels, and a width too narrow for them exits 4 with the least width that fits; with --label-collide down the
  figure grows at the bottom by what the labels need below the diagram (the footers move below them).

Outputs (several ROIs: one figure set per ROI, <out>.<roi>.sankey.*; --pool NAME merges them):
  <out>.sankey.tsv        roi layer_from K_from label_from layer_to K_to label_to mass frac_of_from
                          (+ frac_of_to color_from color_to step members_from members_to total
                          sample dataset); K = -1 Unlabeled, -2 Other labels
  <out>.sankey.nodes.tsv  roi layer column K label color mass pct coverage (+ pct_of_labeled
                          members background total all_layers_coverage sample dataset); pct = mass
                          / column total
  <out>.sankey.{pdf,png}  static alluvial figure (matplotlib; node labels 'name 41%')
  <out>.sankey.html       standalone interactive plotly.js Sankey (script from a pinned CDN URL), with the
                          PNG embedded as a fallback when the script cannot load (a local file)
  <out>.sankey.json       spec for `cartoagent report`: nodes, links, coverage, files and a plotly figure
  <out>.sankey.provenance.json
Python only aggregates here (sums of count*P); there are no tests or p-values.
"""

import base64
import html
import json
import logging
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import colors as colmod, groups as G, layers as laymod, molecules as M, plotting as P, \
    summaries as S, tools
from cartoagent import figure_commands as FC
from cartoagent import trim as T
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

PLOTLY_URL = "https://cdn.plot.ly/plotly-2.35.2.min.js"
UNLABELED_K, OTHER_K = -1, -2
UNLABELED, OTHER = "Unlabeled", "Other labels"
WIDTH_MM = 110.0           # diagram width without the node labels
NODE_GAP_MM = 1.6          # space between the nodes of a column
SMALL_GAP_SHARE = 0.35     # that space next to a node too small to be labelled, as a share of NODE_GAP_MM
BAND_ALPHA = 0.45          # opacity of the bands
NODE_OUTLINE = "#333333"   # node outline colour of --node-outline
MIN_DIAGRAM_MM = 20.0      # the least diagram width --total-width-mm may leave


def register(subparsers):
    p = subparsers.add_parser(
        "sankey", help="label flows across N layers within ROIs (alluvial figure, interactive HTML, TSV, JSON)",
        description="Flows of molecule mass between the labels of consecutive layers (models or cell labels "
                    "of one Sample), in the given column order, within ROI(s) (repeat --roi), a --bbox or the "
                    "whole Sample. Soft (count*P products over the top-k labels) or --hard (K1). All columns "
                    "share one mass scale: a layer that labels fewer molecules has a larger 'Unlabeled' node "
                    "(or, with --drop-unlabeled, every column keeps only molecules labeled in all layers); "
                    "per-column coverage is reported in the figure, the tables and the JSON. Descriptive: "
                    "no tests or p-values.",
        **FC.help_example("sankey", note="Several ROIs give one figure set each (<out>.<roi>.sankey.*); "
                                         "--pool NAME merges them into one."))
    add_dataset_args(p, positional=True)
    add_output_args(p)
    p.add_argument("--layers", "-l", required=True,
                   help="comma list of >= 2 layers in column order: model ids (pixel decodes, e.g. t12-f48) "
                        "and '<cell model>-cell' layers (each molecule takes its cell's cluster), e.g. "
                        "xeniumranger-cell,t12-f48 (`cartoagent info` lists a Dataset's layers)")
    S.add_molecule_args(p)
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="label groups file (`cartoagent groups draft`): map each layer's labels to shared "
                        "groups, so different methods line up (see --group-mode)")
    p.add_argument("--group-mode", choices=("merge", "color"), default="merge",
                   help="with --groups: merge (default) = one node per group (the labels of a group are summed); "
                        "color = one node per label, coloured by its group and ordered by group then mass, labelled "
                        "per --label-mode (the per-label flows add up to the merged ones)")
    p.add_argument("--group-headers", action="store_true",
                   help="with --group-mode color: a bracket with the group name beside each group's nodes "
                        "(first and last columns)")
    p.add_argument("--drop-unlabeled", action="store_true",
                   help="keep only molecules labeled in every layer (coverage is still reported)")
    p.add_argument("--min-node", type=float, default=None,
                   help="lump labels below this share of their column into 'Other labels' "
                        "(default 0.01 without --groups, 0 with; --group-mode color keeps every label: 0 only)")
    p.add_argument("--pool", metavar="NAME", help="pool all ROIs into one Sankey named NAME; a molecule in "
                                                  "several (overlapping or nested) ROIs is counted once")
    g = p.add_argument_group("figure")
    g.add_argument("--titles", help="comma list of column titles (default: layer ids)")
    g.add_argument("--title", help="figure title (default: the ROI name). A blank title (--title '' or --title "
                                   "' ') is --no-title: no title, no subtitle and no empty line for them")
    g.add_argument("--label-mode", choices=P.LABEL_MODES, default="name",
                   help="node labels: name (default), K, K:name, members:name ('10, 37 Macrophage') or 'name "
                        "(members)'. With --groups (merge) a node is a group: K and K:name show the group name, the "
                        "members modes list the layer's K in the group (background groups: the name alone); with "
                        "--group-mode color every node is a label and takes the mode as it is")
    g.add_argument("--max-members", type=int, metavar="N",
                   help="members label modes: show at most N member K, then '+n' for the rest (default: all)")
    g.add_argument("--name-genes", type=int, metavar="N",
                   help="shorten gene lists in parentheses of label names to their first N genes, no ellipsis "
                        "(default: names as they are)")
    g.add_argument("--min-label", type=float, default=0.01,
                   help="label nodes holding at least this share of their column (default 0.01)")
    g.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV",
                   help="recolour a layer's labels from a K/hex table (`cartoagent colors match` output, a "
                        "legend TSV, a cartloader -rgb.tsv); repeatable, later tables win per K; not with "
                        "--groups")
    g.add_argument("--band-color", choices=("source", "target", "grey"), default="source",
                   help="band colour (default: the source node's)")
    g.add_argument("--order", choices=("auto", "groups", "mass", "barycenter"), default="auto",
                   help="node order per column: groups = group-table order (--group-mode color: by group, then "
                        "mass), mass = largest first, barycenter = first column by mass, then each node at the "
                        "mean position of its sources (fewer crossings). auto: groups with --groups, else "
                        "barycenter")
    g.add_argument("--width", type=float, default=None,
                   help=f"diagram width in mm without the node labels (default {WIDTH_MM:g}); see --total-width-mm")
    g.add_argument("--total-width-mm", type=float, default=None, metavar="MM",
                   help="width of the whole figure in mm, node labels included: the labels are measured, the "
                        "diagram takes what they leave, and the PDF and PNG are exactly this wide (not cropped to "
                        "their content). Too narrow for the labels: exit 4 with the least width that fits. Not "
                        "with --width")
    g.add_argument("--height", type=float, default=60.0, help="diagram height in mm (default 60)")
    g.add_argument("--font-size", type=float, default=P.FONT_SIZE, help="base font size in pt (default 6.5)")
    g.add_argument("--node-outline", type=float, default=None, metavar="PT",
                   help="outline every node in dark grey with this line width in pt (e.g. 0.6), so white or pale "
                        "nodes stay visible; default: a thin grey edge on near-white nodes only")
    g.add_argument("--node-outline-color", metavar="COLOR",
                   help="colour of the node outline (a name or #hex): with --node-outline, of every node's outline; "
                        "alone, every node gets a thin outline (0.3 pt) in this colour (default: dark grey with "
                        "--node-outline)")
    g.add_argument("--band-alpha", type=float, default=BAND_ALPHA, metavar="A",
                   help=f"opacity of the bands, 0 (invisible) to 1 (solid) (default {BAND_ALPHA:g})")
    g.add_argument("--align", choices=("center", "top"), default="center",
                   help="vertical place of a column shorter than the tallest one: center (default) or top (every "
                        "column starts at the top)")
    g.add_argument("--node-gap-mm", metavar="MM[,SMALL]",
                   help=f"space between the nodes of a column in mm (default {NODE_GAP_MM:g}); next to a node too "
                        f"small to be labelled it is SMALL (default {SMALL_GAP_SHARE:g} x MM: "
                        f"{NODE_GAP_MM * SMALL_GAP_SHARE:g} mm with the default space)")
    g.add_argument("--label-collide", choices=("spread", "down"), default="spread",
                   help="node labels that would overlap: spread (default) moves them apart both ways, with a thin "
                        "line from a moved label to its node; down moves each one down below the label above it, "
                        "with no lines (the figure grows at the bottom when labels end below the diagram)")
    g.add_argument("--no-label-box", action="store_true",
                   help="no pale box behind the labels of the middle columns (they keep their white outline)")
    g.add_argument("--bold-labels", action="store_true", help="node labels in bold")
    g.add_argument("--column-title-size", type=float, default=None, metavar="PT",
                   help="font size of the column titles in pt (default: base font + 0.5)")
    g.add_argument("--no-title", action="store_true",
                   help="no figure title and subtitle (molecule count, coverage)")
    g.add_argument("--footer-size", type=float, default=None, metavar="PT",
                   help="font size of the per-column coverage footers in pt (default: base font - 0.5)")
    g.add_argument("--dpi", type=int, default=300, help="PNG resolution (default 300)")
    T.add_options(g)
    g.add_argument("--no-html", action="store_true", help="skip the interactive HTML")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- computation

def layer_slots(df, lay, hard=False, unlabeled=True):
    """(K (n, k+1), W (n, k+1), labeled (n,)) per molecule: labels and normalised weights (rows sum to 1 for
    labeled molecules) plus a last slot for 'Unlabeled' (weight 1 when the molecule has no label and
    unlabeled=True, else 0)."""
    n = len(df)
    if hard or lay.hard:
        K = df[f"{lay.id}_K1"].to_numpy().astype(np.int64)[:, None]
        W = (K >= 0).astype(float)
    else:
        kc = [c for c in (f"{lay.id}_K{i}" for i in (1, 2, 3)) if c in df.columns]
        K = df[kc].to_numpy().astype(np.int64)
        W = np.where(K >= 0, df[[c.replace("_K", "_P") for c in kc]].to_numpy(dtype=float), 0.0)
        W = np.clip(W, 0.0, None)
        s = W.sum(axis=1, keepdims=True)
        W = np.divide(W, s, out=np.zeros_like(W), where=s > 0)
    K = np.where(W > 0, K, UNLABELED_K)
    lab = W.sum(axis=1) > 0
    miss = np.zeros((n, 1), dtype=float)
    miss[~lab, 0] = 1.0 if unlabeled else 0.0
    return np.hstack([K, np.full((n, 1), UNLABELED_K)]), np.hstack([W, miss]), lab


def flow_matrix(cnt, Ka, Wa, Kb, Wb):
    """{(k_a, k_b): mass} = sum over molecules and slot pairs of count * W_a * W_b."""
    out = {}
    for i in range(Ka.shape[1]):
        for j in range(Kb.shape[1]):
            w = cnt * Wa[:, i] * Wb[:, j]
            ok = w > 0
            if not ok.any():
                continue
            t = pd.DataFrame({"a": Ka[ok, i], "b": Kb[ok, j], "w": w[ok]}).groupby(["a", "b"])["w"].sum()
            for (a, b), v in t.items():
                out[(int(a), int(b))] = out.get((int(a), int(b)), 0.0) + float(v)
    return out


def node_masses(cnt, K, W):
    t = pd.DataFrame({"k": K.ravel(), "w": (W * cnt[:, None]).ravel()})
    t = t[t.w > 0].groupby("k")["w"].sum()
    return {int(k): float(v) for k, v in t.items()}


def lump_small(masses, min_node, keep=(UNLABELED_K,)):
    """{K: K or OTHER_K}: labels below min_node of the column total go to OTHER_K."""
    tot = sum(masses.values())
    if not min_node or tot <= 0:
        return {k: k for k in masses}
    return {k: (k if (k in keep or m / tot >= min_node) else OTHER_K) for k, m in masses.items()}


def compute(df, lays, hard=False, drop_unlabeled=False, min_node=0.0):
    """Sankey of one ROI's molecule table over Layers `lays` (already group-remapped if wanted).
    Returns dict(nodes=[per layer {K: mass}], flows=[per step {(Ka, Kb): mass}], members=[per layer
    {K: K or OTHER_K}], coverage=[per layer], all_coverage, total, column_total)."""
    cnt = df["count"].to_numpy(dtype=float)
    total = float(cnt.sum())
    slots, labs = [], []
    for ly in lays:
        K, W, lab = layer_slots(df, ly, hard, unlabeled=not drop_unlabeled)
        slots.append((K, W))
        labs.append(lab)
    coverage = [float(cnt[lab].sum() / total) if total else float("nan") for lab in labs]
    all_lab = np.logical_and.reduce(labs) if labs else np.zeros(len(df), bool)
    all_cov = float(cnt[all_lab].sum() / total) if total else float("nan")
    if drop_unlabeled:
        cnt = np.where(all_lab, cnt, 0.0)
    nodes, members = [], []
    for K, W in slots:
        m = node_masses(cnt, K, W)
        lut = lump_small(m, min_node)
        mm = {}
        for k, v in m.items():
            mm[lut[k]] = mm.get(lut[k], 0.0) + v
        nodes.append(mm)
        members.append(lut)
    flows = []
    for i in range(len(lays) - 1):
        (Ka, Wa), (Kb, Wb) = slots[i], slots[i + 1]
        raw = flow_matrix(cnt, Ka, Wa, Kb, Wb)
        f = {}
        for (a, b), v in raw.items():
            key = (members[i].get(a, a), members[i + 1].get(b, b))
            f[key] = f.get(key, 0.0) + v
        flows.append(f)
    return {"nodes": nodes, "flows": flows, "members": members, "coverage": coverage,
            "all_coverage": all_cov, "total": total, "column_total": float(cnt.sum())}


def merge_by_group(res, group_k):
    """Node masses and flows of a per-label Sankey (`compute` on the labels) summed by group: group_k = per
    column {K: group K}. Unlabeled and Other labels stay themselves. Returns {nodes, flows} as `compute`. With
    soft weights this equals `compute` on the group-remapped table (the products count * P_from * P_to add up
    over the labels of a group)."""
    def gk(ci, k):
        return k if k < 0 else group_k[ci].get(k, k)
    nodes = []
    for ci, mass in enumerate(res["nodes"]):
        m = {}
        for k, v in mass.items():
            m[gk(ci, k)] = m.get(gk(ci, k), 0.0) + v
        nodes.append(m)
    flows = []
    for ci, f in enumerate(res["flows"]):
        out = {}
        for (a, b), v in f.items():
            key = (gk(ci, a), gk(ci + 1, b))
            out[key] = out.get(key, 0.0) + v
        flows.append(out)
    return {"nodes": nodes, "flows": flows}


def order_nodes(res, how, group_k=None):
    """Per column, the node K list top to bottom. Unlabeled last, Other labels just above it. group_k (per
    column {K: group K}, --group-mode color): 'groups' orders by group, then mass."""
    tail = lambda ks: [k for k in (OTHER_K, UNLABELED_K) if k in ks]   # noqa: E731
    cols = []
    for ci, mass in enumerate(res["nodes"]):
        ks = [k for k in mass if k >= 0]
        if how == "groups" and group_k is not None:
            body = sorted(ks, key=lambda k: (group_k[ci].get(k, 1 << 30), -mass[k], k))
        elif how == "groups":
            body = sorted(ks)
        elif how == "mass" or ci == 0:
            body = sorted(ks, key=lambda k: -mass[k])
        else:
            prev = {k: i for i, k in enumerate(cols[-1])}
            f = res["flows"][ci - 1]

            def bary(k):
                w = [(prev[a], v) for (a, b), v in f.items() if b == k and a in prev]
                tw = sum(v for _, v in w)
                return (sum(p * v for p, v in w) / tw if tw else len(prev), -mass[k])
            body = sorted(ks, key=bary)
        cols.append(body + tail(mass))
    return cols


# ---------------------------------------------------------------- tables

def node_label(k, names, mode, grouped, members=None, max_members=None, name_genes=None):
    """A node's label. grouped (merge mode): the group name, or with a members mode the layer's K it holds
    (members; [] for a background group shows the name alone)."""
    if k == UNLABELED_K:
        return UNLABELED
    if k == OTHER_K:
        return OTHER
    nm = names.get(int(k), str(k))
    if grouped:
        if mode in P.MEMBER_MODES:
            return P.label_text(k, nm, mode, members=members or [], max_members=max_members, name_genes=name_genes)
        return P.shorten_genes(nm, name_genes)
    return P.label_text(k, nm, mode, max_members=max_members, name_genes=name_genes)


def node_color(k, colors):
    if k == UNLABELED_K:
        return P.UNLABELED_COLOR
    if k == OTHER_K:
        return P.OTHER_COLOR
    return colors.get(int(k), colmod.MISSING_HEX)


def tables(roi, lays, res, order, grouped, mode, identity, groups=None, maps=None, recolor=None, color_groups=None,
           max_members=None, name_genes=None):
    """(flows DataFrame, nodes DataFrame) for one ROI. members: the layer's own label K in a group
    node (maps = {layer: {K: group}}) or in the 'Other labels' node. color_groups ({layer: {K: group}},
    --group-mode color): label nodes take their group's colour and get `group` / `group_K` columns."""
    info = []
    for ly in lays:
        names = {int(k): v for k, v in (ly.names or {}).items()}
        try:
            colors = dict(zip(ly.colors["K"].astype(int), ly.colors["hex"]))
        except Exception:   # noqa: BLE001  colours are cosmetic
            colors = {}
        if recolor and ly.id in recolor:
            t = recolor[ly.id]
            colors.update(dict(zip(t["K"].astype(int), t["hex"])))
        if color_groups and ly.id in color_groups:
            colors.update({k: groups.color(g) for k, g in color_groups[ly.id].items()})
        info.append((names, colors))
    rows = []
    tot = res["column_total"]
    for ci, (ly, mass) in enumerate(zip(lays, res["nodes"])):
        names, colors = info[ci]
        lab_tot = sum(v for k, v in mass.items() if k != UNLABELED_K)
        mem = {}
        for k, t in res["members"][ci].items():
            mem.setdefault(t, []).append(k)
        if grouped and maps and ly.id in maps:
            for gk, gname in names.items():
                mem[gk] = [k for k, g in maps[ly.id].items() if g == gname]
        cg = (color_groups or {}).get(ly.id)
        for k in order[ci]:
            nm = names.get(int(k)) if k >= 0 else None
            bg_name = cg.get(int(k)) if (cg is not None and k >= 0) else nm
            background = bool(groups.is_background(bg_name)) if (groups is not None and bg_name in groups.names) \
                else False
            members = sorted(x for x in mem.get(k, []) if x >= 0)
            row = {"roi": roi, "layer": ly.id, "column": ci, "K": k,
                   "label": node_label(k, names, mode, grouped, members=[] if background else members,
                                       max_members=max_members, name_genes=name_genes),
                   "color": node_color(k, colors),
                   "mass": mass[k], "pct": mass[k] / tot if tot else np.nan,
                   "coverage": res["coverage"][ci],
                   "pct_of_labeled": (mass[k] / lab_tot if lab_tot and k != UNLABELED_K else np.nan),
                   "members": ",".join(str(x) for x in members) if (k == OTHER_K or grouped) else "",
                   "background": background,
                   "total": res["total"], "all_layers_coverage": res["all_coverage"], **identity}
            if cg is not None:
                g = cg.get(int(k)) if k >= 0 else None
                row["group"] = g or ""
                row["group_K"] = groups.index(g) if g else -1
            rows.append(row)
    nodes = pd.DataFrame(rows)
    look = {(r.column, r.K): (r.label, r.color, r.mass, r.members) for r in nodes.itertuples()}
    frows = []
    for ci, f in enumerate(res["flows"]):
        pos_a = {k: i for i, k in enumerate(order[ci])}
        pos_b = {k: i for i, k in enumerate(order[ci + 1])}
        for (a, b), v in sorted(f.items(), key=lambda kv: (pos_a.get(kv[0][0], 99), pos_b.get(kv[0][1], 99))):
            la, ca, ma, mema = look[(ci, a)]
            lb, cb, mb, memb = look[(ci + 1, b)]
            frows.append({"roi": roi, "layer_from": lays[ci].id, "K_from": a, "label_from": la,
                          "layer_to": lays[ci + 1].id, "K_to": b, "label_to": lb, "mass": v,
                          "frac_of_from": v / ma if ma else np.nan, "frac_of_to": v / mb if mb else np.nan,
                          "color_from": ca, "color_to": cb, "step": ci, "members_from": mema,
                          "members_to": memb, "total": res["total"], **identity})
    return pd.DataFrame(frows), nodes


# ---------------------------------------------------------------- figure, HTML, JSON

def _columns(nodes, flows, titles):
    cols = []
    for ci, g in nodes.groupby("column", sort=True):
        cols.append({"title": titles[ci], "nodes": [
            {"key": int(r.K), "label": r.label, "color": r.color, "mass": float(r.mass), "pct": float(r.pct)}
            for r in g.itertuples()]})
    fl = [(int(r.step), int(r.K_from), int(r.K_to), float(r.mass)) for r in flows.itertuples()]
    return cols, fl


def _footers(nodes):
    return [f"coverage {100 * g['coverage'].iloc[0]:.0f}%" for _, g in nodes.groupby("column", sort=True)]


def group_brackets(nodes):
    """Per column [{first, last, label, color}] of the runs of consecutive nodes of one group (--group-mode color
    nodes table with a `group` column); Unlabeled / Other labels nodes are not bracketed."""
    out = []
    for _, g in nodes.groupby("column", sort=True):
        runs = []
        for r in g.itertuples():
            grp = getattr(r, "group", "") or ""
            if r.K < 0 or not grp:
                continue
            if runs and runs[-1]["label"] == grp and runs[-1]["_next"] == r.Index:
                runs[-1].update(last=int(r.K), _next=r.Index + 1)
            else:
                runs.append({"first": int(r.K), "last": int(r.K), "label": grp, "color": r.color, "_next": r.Index + 1})
        out.append([{k: v for k, v in b.items() if k != "_next"} for b in runs])
    return out


def draft_names_used(ds, lays):
    """True when a node label of one of the Layers is a DRAFT row of a Names table (--draft-names with a Runbook's
    Names table, or a --names table): the image must then say 'draft names'."""
    from cartoagent import names as nmod   # lazy: data layer
    if ds is None or not getattr(ds, "draft_names", False):
        return False
    given = getattr(ds, "name_overrides", None) or {}
    for ly in lays:
        try:
            for path in (nmod.runbook_table(ds, ly.id), given.get(nmod._model_of(ly.id))):
                if path is not None and len(nmod.applied_rows(path, draft=True)) > len(nmod.applied_rows(path)):
                    return True
        except Exception:   # noqa: BLE001 - a group layer or an unreadable table: no draft names from it
            continue
    return False


def node_gaps(spec):
    """--node-gap-mm 'MM[,SMALL]' -> (gap, small gap) in mm; None -> the defaults (1.6, 0.56)."""
    if spec is None or not str(spec).strip():
        return NODE_GAP_MM, NODE_GAP_MM * SMALL_GAP_SHARE
    parts = [x.strip() for x in str(spec).split(",")]
    try:
        vals = [float(x) for x in parts]
    except ValueError:
        vals = []
    if len(vals) not in (1, 2) or any(not np.isfinite(v) or v < 0 for v in vals):
        raise UserFixableError(f"--node-gap-mm takes one or two numbers of mm, 0 or more (MM or MM,SMALL), got "
                               f"'{spec}'")
    return vals[0], (vals[1] if len(vals) == 2 else vals[0] * SMALL_GAP_SHARE)


def node_edge(args):
    """(colour, width in pt) of every node's outline, or None for the default (near-white nodes only)."""
    color, width = getattr(args, "node_outline_color", None), getattr(args, "node_outline", None)
    if not color and not width:
        return None
    return (color or NODE_OUTLINE, width or 0.3)


def _text_mm(texts, fs, weight="normal"):
    """The width in mm of the widest of `texts` at font size fs (pt), measured on a probe figure."""
    fig = P.plt.figure(figsize=(2, 1))
    try:
        r = fig.canvas.get_renderer()
        out = 0.0
        for s in texts:
            t = fig.text(0, 0, s, fontsize=fs, fontweight=weight)
            out = max(out, t.get_window_extent(renderer=r).width / fig.dpi * 25.4)
            t.remove()
        return out
    finally:
        P.plt.close(fig)


def check_look(args):
    """The figure options that cannot be checked by argparse alone."""
    from matplotlib.colors import is_color_like
    if args.width is not None and args.total_width_mm is not None:
        raise UserFixableError("give --width (the diagram without its labels) or --total-width-mm (the whole "
                               "figure), not both")
    for opt, v in (("--width", args.width), ("--total-width-mm", args.total_width_mm)):
        if v is not None and not v > 0:
            raise UserFixableError(f"{opt} must be a positive number of mm, got {v:g}")
    if not 0 <= args.band_alpha <= 1:
        raise UserFixableError(f"--band-alpha is an opacity from 0 to 1, got {args.band_alpha:g}")
    if args.node_outline_color and not is_color_like(args.node_outline_color):
        raise UserFixableError(f"--node-outline-color: '{args.node_outline_color}' is not a colour (give a name "
                               "such as black, or a hex code such as #333333)")
    node_gaps(args.node_gap_mm)


def figure(nodes, flows, titles, title, args, drop_unlabeled, all_cov, total, brackets=None, draft_names=False):
    """Static alluvial figure. Returns (fig, geometry). brackets: group_brackets(nodes) (--group-headers).
    draft_names: the subtitle ends with 'draft names' (labels that are DRAFT rows of a Names table).

    --total-width-mm: the page is exactly that wide. The margins are then measured, not estimated (the widest
    node label that is drawn, the group names of --group-headers, half a column title or footer), the diagram
    takes the rest, and a title line wider than the page is set smaller, so nothing is cut at the page edge.
    --label-collide down: labels pushed below the diagram get that much more room at the bottom."""
    P.style(args.font_size)
    cols, fl = _columns(nodes, flows, titles)
    fs = args.font_size
    exact = getattr(args, "total_width_mm", None)
    weight = "bold" if args.bold_labels else "normal"
    tfs = args.column_title_size or fs + 0.5
    footers = _footers(nodes)
    char = (0.58 if args.bold_labels else 0.52) * fs * P.PT_TO_MM
    left_w = max([len(f"{n['label']} 100%") for n in cols[0]["nodes"]] + [6]) * char + 3
    right_w = max([len(f"{n['label']} 100%") for n in cols[-1]["nodes"]] + [6]) * char + 3
    if exact:   # the page width is fixed: measure what is drawn beside the diagram, so none of it is cut
        node_w = 2.6

        def side(ci, labelled):
            drawn = [f"{n['label']} {100 * n['pct']:.0f}%" for n in cols[ci]["nodes"]
                     if n.get("pct") is not None and n["pct"] >= args.min_label] if labelled else []
            w = _text_mm(drawn, fs, weight) + 2.0 if drawn else 1.0   # 1 mm label gap + 1 mm page margin
            over = [_text_mm([cols[ci].get("title") or ""], tfs, "bold")]
            if footers and footers[ci]:
                over.append(_text_mm([footers[ci]], args.footer_size or fs - 0.5))
            return max(w, max(over) / 2 - node_w / 2 + 1.0)   # a title or footer is centred on the nodes
        left_w, right_w = side(0, len(cols) > 1), side(len(cols) - 1, True)
    if brackets:   # bracket + bold group name beyond the labels of the first and last columns
        name_mm = lambda bs: (_text_mm([b["label"] for b in bs], fs, "bold") if exact else   # noqa: E731
                              max([len(b["label"]) for b in bs] + [0]) * 0.6 * fs * P.PT_TO_MM)
        extra = lambda bs: (name_mm(bs) + P.BRACKET_GAP + 2 * P.BRACKET_TICK + 1.0) if bs else 0.0   # noqa: E731
        left_w += extra(brackets[0])
        right_w += extra(brackets[-1])
    if exact:   # the whole figure: the diagram takes what the labels leave
        W = float(exact)
        dw = W - left_w - right_w
        # between two columns there must be room for the labels of a middle column, and for the titles and footers
        step = 0.0
        for ci in range(len(cols) - 1):
            pair = [(_text_mm([cols[i].get("title") or ""], tfs, "bold"),
                     _text_mm([footers[i]], args.footer_size or fs - 0.5) if footers and footers[i] else 0.0)
                    for i in (ci, ci + 1)]
            step = max(step, (pair[0][0] + pair[1][0]) / 2 + 1.5, (pair[0][1] + pair[1][1]) / 2 + 1.5)
            if ci > 0:
                drawn = [f"{n['label']} {100 * n['pct']:.0f}%" for n in cols[ci]["nodes"]
                         if n.get("pct") is not None and n["pct"] >= args.min_label]
                if drawn:
                    step = max(step, node_w + _text_mm(drawn, fs, weight) + 2.5)
        need = max(MIN_DIAGRAM_MM, step * (len(cols) - 1) + node_w)
        if dw < need:
            raise UserFixableError(
                f"--total-width-mm {W:g} leaves {max(dw, 0):.1f} mm for the diagram after the node labels at its sides "
                f"({left_w + right_w:.1f} mm), and the diagram needs {need:.1f} mm so that its column titles, "
                f"footers and middle-column labels do not run into each other; give at least "
                f"{math.ceil(left_w + right_w + need)} mm, or shorten the labels (--label-mode, --name-genes, "
                "--min-label, --font-size)")
    else:
        dw = WIDTH_MM if args.width is None else args.width
        W = left_w + dw + right_w
    line = fs * P.PT_TO_MM * 1.25
    foot = (args.footer_size or fs) * P.PT_TO_MM * 1.25
    tline = tfs * P.PT_TO_MM * 1.25
    # [title, subtitle, gap,] column titles
    top = (2.5 + tline) if args.no_title else (2.5 + line + 1.2 * line + 1.5 + tline)
    gap, small_gap = node_gaps(getattr(args, "node_gap_mm", None))
    sub = (f"{total:,.0f} molecules; labeled in all layers {100 * all_cov:.0f}%"
           + ("; unlabeled molecules dropped" if drop_unlabeled else "")
           + ("; hard labels (K1)" if args.hard else "; posterior-weighted")
           + ("; draft names" if draft_names else ""))

    def build(below):
        """The figure with `below` mm more at the bottom (labels pushed under the diagram)."""
        bottom = max(7.0, 3.0 + foot) + below
        H = bottom + args.height + top
        fig = P.figure(W, H)
        _, geom = P.alluvial(fig, cols, fl, left_w, bottom, dw, args.height, band_color=args.band_color,
                             min_label=args.min_label, footers=footers, node_edge=node_edge(args),
                             gap=gap, small_gap=small_gap, band_alpha=getattr(args, "band_alpha", BAND_ALPHA),
                             align=getattr(args, "align", "center"),
                             label_collide=getattr(args, "label_collide", "spread"),
                             label_box=not getattr(args, "no_label_box", False),
                             footer_fontsize=args.footer_size, label_weight=weight,
                             # explicit sizes for the node labels and the title (the title has its own option)
                             label_fontsize=fs, title_fontsize=tfs, brackets=brackets)
        if not args.no_title:
            heads = [fig.text(2 / W, (H - 0.5) / H, title, ha="left", va="top", fontweight="bold",
                              fontsize=P.plt.rcParams["axes.titlesize"] + 0.5),
                     fig.text(2 / W, (H - 0.5 - 1.2 * line) / H, sub, ha="left", va="top", fontsize=fs - 0.5,
                              color=P.MUTED)]
            if exact:   # a title line wider than the page is set smaller, never cut
                r = P.renderer(fig)
                for t in heads:
                    for _ in range(4):   # text width is not exactly proportional to its size
                        w = t.get_window_extent(r).width / fig.dpi * 25.4
                        if w <= W - 3.0:
                            break
                        t.set_fontsize(t.get_fontsize() * (W - 3.5) / w)
        return fig, geom

    fig, geom = build(0.0)
    below = geom["label_bottom"] - args.height
    if below > 0.01:
        P.plt.close(fig)
        fig, geom = build(below)
    return fig, geom


def _rgba(hex_color, alpha):
    r, g, b = colmod.hex_to_rgb(hex_color)
    return f"rgba({r},{g},{b},{alpha})"


def plotly_figure(nodes, flows, titles, geom, band_color="source", alpha=0.45, min_label=0.01):
    """plotly.js figure dict (data + layout) of the same Sankey, nodes fixed at the static layout.
    Nodes below min_label have no text label (hover shows it)."""
    idx = {(int(r.column), int(r.K)): i for i, r in enumerate(nodes.itertuples())}
    W, Hh = geom["width"], geom["height"]
    xs, ys = [], []
    for r in nodes.itertuples():
        x0, x1, y0, y1 = geom["nodes"][(int(r.column), int(r.K))]
        xs.append(min(max(x0 / max(W - geom["node_w"], 1e-9), 0.001), 0.999))
        ys.append(min(max(((y0 + y1) / 2) / Hh, 0.001), 0.999))
    full = [f"{r.label} {100 * r.pct:.1f}%" for r in nodes.itertuples()]
    labels = [f"{r.label} {100 * r.pct:.0f}%" if r.pct >= min_label else "" for r in nodes.itertuples()]
    link_col = []
    for r in flows.itertuples():
        c = r.color_from if band_color == "source" else r.color_to if band_color == "target" else "#9e9e9e"
        link_col.append(_rgba(c, alpha))
    data = [{
        "type": "sankey", "arrangement": "snap", "valueformat": ",.1f",
        "node": {"label": labels, "color": nodes["color"].tolist(), "x": xs, "y": ys, "pad": 6, "thickness": 12,
                 "line": {"color": "rgba(0,0,0,0.25)", "width": 0.5},
                 "customdata": [[r.layer, f, float(r.coverage)] for r, f in zip(nodes.itertuples(), full)],
                 "hovertemplate": "%{customdata[1]}<br>%{customdata[0]}<br>mass %{value:,.1f}"
                                  "<br>layer coverage %{customdata[2]:.1%}<extra></extra>"},
        "link": {"source": [idx[(int(r.step), int(r.K_from))] for r in flows.itertuples()],
                 "target": [idx[(int(r.step) + 1, int(r.K_to))] for r in flows.itertuples()],
                 "value": flows["mass"].astype(float).round(4).tolist() if len(flows) else [], "color": link_col,
                 "customdata": [[float(r.frac_of_from), float(r.frac_of_to)] for r in flows.itertuples()],
                 "hovertemplate": "%{source.customdata[1]} → %{target.customdata[1]}<br>mass %{value:,.1f}"
                                  "<br>%{customdata[0]:.1%} of source, %{customdata[1]:.1%} of target"
                                  "<extra></extra>"},
    }]
    nc = len(titles)
    ann = [{"x": (i / (nc - 1) if nc > 1 else 0.5), "y": 1.06, "xref": "paper", "yref": "paper",
            "text": f"<b>{html.escape(t)}</b>", "showarrow": False,
            "xanchor": "left" if i == 0 else "right" if i == nc - 1 else "center"} for i, t in enumerate(titles)]
    layout = {"font": {"family": "Arial, Helvetica, sans-serif", "size": 12},
              "margin": {"l": 20, "r": 20, "t": 40, "b": 20}, "annotations": ann, "paper_bgcolor": "white"}
    return {"data": data, "layout": layout}


HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  body {{ font-family: Arial, Helvetica, sans-serif; color: #222; background: #fff; margin: 16px; }}
  h1 {{ font-size: 18px; margin: 0 0 4px; }}
  .sub {{ color: #666; font-size: 13px; margin-bottom: 8px; }}
  #sankey {{ width: 100%; max-width: 1100px; height: 640px; }}
  #fallback {{ max-width: 100%; }}
  table {{ border-collapse: collapse; font-size: 12px; margin-top: 12px; }}
  td, th {{ padding: 2px 8px; border-bottom: 1px solid #eee; text-align: left; }}
  td.num {{ text-align: right; }}
  .note {{ color: #666; font-size: 12px; max-width: 900px; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="sub">{sub}</div>
<div id="sankey"></div>
<img id="fallback" alt="Sankey (static figure; shown when plotly.js cannot load)" src="data:image/png;base64,{png}">
<table><tr><th>column</th><th>layer</th><th>coverage</th><th>nodes (share of column)</th></tr>
{rows}
</table>
<p class="note">{note}</p>
<script>
  var FIG = {fig};
  function showFallback() {{
    document.getElementById('sankey').style.display = 'none';
    document.getElementById('fallback').style.display = 'block';
  }}
</script>
<script src="{plotly}" onerror="showFallback()"></script>
<script>
  if (typeof Plotly === 'undefined') {{ showFallback(); }}
  else {{
    document.getElementById('fallback').style.display = 'none';
    Plotly.newPlot('sankey', FIG.data, FIG.layout, {{responsive: true, displaylogo: false}});
  }}
</script>
</body>
</html>
"""


def write_html(path, fig_dict, png, title, sub, nodes, titles, note):
    b64 = base64.b64encode(Path(png).read_bytes()).decode() if png and Path(png).exists() else ""
    rows = []
    for ci, g in nodes.groupby("column", sort=True):
        parts = ", ".join(f"{html.escape(str(r.label))} {100 * r.pct:.1f}%" for r in g.itertuples())
        rows.append(f"<tr><td>{html.escape(titles[ci])}</td><td>{html.escape(g['layer'].iloc[0])}</td>"
                    f"<td class=num>{100 * g['coverage'].iloc[0]:.1f}%</td><td>{parts}</td></tr>")
    Path(path).write_text(HTML.format(title=html.escape(title), sub=html.escape(sub), png=b64,
                                      rows="\n".join(rows), note=html.escape(note), plotly=PLOTLY_URL,
                                      fig=json.dumps(fig_dict).replace("</", "<\\/")))
    return path


# ---------------------------------------------------------------- --colors LAYER:TSV

def color_overrides(values, lays):
    """{layer id: colour table} from --colors LAYER:TSV items (any layer spelling; repeating a layer merges
    its tables in order, later rows win per K). Every named layer must be one of `lays`."""
    for v in values or []:
        layer, sep, path = str(v).partition(":")
        if not sep or not layer.strip() or not path.strip() or layer.startswith("#"):
            raise UserFixableError(f"sankey --colors takes LAYER:TSV, got '{v}'")
    _, given = colmod.split_colors(values)
    tables = {}
    for name, t in given.items():
        hit = [ly for ly in lays if colmod.layer_override({name: t}, ly.id) is not None]
        if not hit:
            raise UserFixableError(f"--colors given for layer '{name}', not in --layers "
                                   f"({', '.join(ly.id for ly in lays)})")
        lid = hit[0].id
        if lid in tables:          # two spellings of one layer: merge in order
            t, _ = colmod.override(tables[lid], t)
        tables[lid] = t
        log.info("%s: colours from %s", lid, given[name].attrs.get("source", "--colors"))
    return tables


# ---------------------------------------------------------------- command

def _all_names(ly):
    """{K: name} for every label 0..n-1 of a Layer (str(K) where it has no name)."""
    names = {int(k): v for k, v in (ly.names or {}).items()}
    n = ly.n_labels or (max(names) + 1 if names else 0)
    return {k: names.get(k, str(k)) for k in range(n)}


def group_flow_check(res, group_k, gdf, glays, args):
    """--group-mode color: the per-label node masses and flows summed by group, against `compute` on the
    group-remapped table (the merged Sankey). Returns {max_abs_diff, max_rel_diff, ok}; a mismatch above 1e-6 of
    the largest flow is a warning (it would be a bug: soft products add up over the labels of a group)."""
    merged = compute(gdf, glays, hard=False, drop_unlabeled=args.drop_unlabeled, min_node=0.0)
    summed = merge_by_group(res, group_k)
    diffs, scale = [], 0.0
    for kind in ("nodes", "flows"):
        for a, b in zip(summed[kind], merged[kind]):
            for key in set(a) | set(b):
                diffs.append(abs(a.get(key, 0.0) - b.get(key, 0.0)))
                scale = max(scale, abs(b.get(key, 0.0)))
    mx = max(diffs, default=0.0)
    rel = mx / scale if scale else 0.0
    if rel > 1e-6:
        log.warning("--group-mode color: per-label flows differ from the merged ones by %.3g (%.2g of the largest "
                    "flow)", mx, rel)
    return {"max_abs_diff": mx, "max_rel_diff": rel, "ok": rel <= 1e-6}


def _identity(ds):
    return {"sample": getattr(ds, "sample", None), "dataset": getattr(ds, "name", None)}


def _layer_summary(lays, res, nodes):
    out = []
    for ci, ly in enumerate(lays):
        gn = nodes[nodes.column == ci]
        out.append({"layer": ly.id, "coverage": res["coverage"][ci],
                    "nodes": [{"K": int(r.K), "label": r.label, "pct": float(r.pct)} for r in gn.itertuples()]})
    return out


POOL_KEY = ["x", "y", "gene"]   # identifies a molecule across the per-ROI extracts


def pool_rois(df, name):
    """Merge the per-ROI rows of a molecule table into one ROI `name`, counting each molecule once.
    load_molecules repeats a molecule once per ROI that contains it (overlapping or nested ROIs); a row
    of a later ROI is dropped when an earlier ROI already has that molecule (x, y, gene). Repeats within
    one ROI are kept: the n-th copy in one ROI matches only the n-th copy in another. Returns
    (pooled table, number of duplicate rows dropped)."""
    if df.empty or df["roi"].nunique() < 2:
        return df.assign(roi=name), 0
    key = df[POOL_KEY].copy()
    key["_n"] = key.groupby([df["roi"].astype(str)] + [key[c] for c in POOL_KEY], sort=False,
                            observed=True).cumcount()
    keep = ~key.duplicated(keep="first")
    out = df[keep.to_numpy()].assign(roi=name).reset_index(drop=True)
    out.attrs.update(df.attrs)
    return out, int((~keep).sum())


def run(args):
    t0 = time.time()
    spec = laymod.parse_layer_list(args.layers)
    if len(spec) < 2:
        raise UserFixableError("--layers needs at least two layers (the Sankey columns, in order)")
    titles = [t.strip() for t in args.titles.split(",")] if args.titles else None
    if titles and len(titles) != len(spec):
        raise UserFixableError(f"--titles has {len(titles)} items for {len(spec)} layers")
    check_look(args)
    if isinstance(args.title, str) and not args.title.strip():   # a blank --title: no title, as --no-title
        args.title, args.no_title = None, True
    trims = {}                               # --trim: the size written, per ROI
    if args.order == "groups" and not args.groups:
        raise UserFixableError("--order groups needs --groups")
    if args.colors and args.groups:
        raise UserFixableError("--colors recolours labels; with --groups the colours come from the groups file")
    color_mode = bool(args.groups) and args.group_mode == "color"
    if args.group_mode == "color" and not args.groups:
        raise UserFixableError("--group-mode color needs --groups")
    if args.group_headers and not color_mode:
        raise UserFixableError("--group-headers brackets the label nodes of each group: it needs --groups and "
                               "--group-mode color")
    if color_mode and args.min_node:
        raise UserFixableError("--group-mode color keeps every label as a node (an 'Other labels' node would mix "
                               "groups): drop --min-node, or use --min-label to leave small nodes unlabelled")
    ds, df, inputs = S.load_for(args, spec)
    if df is None:   # dry-run: the extraction commands were logged
        return {"dry_run": True, "commands": tools.commands_run()}
    lays = laymod.resolve_many(ds, df.attrs["layers"])
    if len(lays) != len(spec):
        raise UserFixableError("--layers lists a layer twice")
    drafts = draft_names_used(ds, lays)   # before --groups remaps the Layers: group names are not draft names
    if df.empty:
        raise UserFixableError("no molecules in the ROI(s)/bbox: check the region against `cartoagent info` bbox")
    titles = titles or [ly.id for ly in lays]
    out = tools.ensure_parent(args.out)
    pool_dups = 0
    if args.pool:
        df, pool_dups = pool_rois(df, args.pool)
        if pool_dups:
            log.warning("--pool: %d molecules lie in more than one ROI; each is counted once", pool_dups)
    groups, maps, color_groups, group_k, gdf, glays = None, None, None, None, None, None
    if args.groups:
        groups = G.load_groups(args.groups)
        if color_mode:     # keep the labels: each takes its group's colour and place
            color_groups = {ly.id: groups.resolve(ly.id, _all_names(ly)) for ly in lays}
            group_k = [{k: groups.index(g) for k, g in color_groups[ly.id].items()} for ly in lays]
            gdf, glays, _ = G.remap_table(df, lays, groups)     # the merged view: the per-label flows must add up
        else:
            df, lays, maps = G.remap_table(df, lays, groups)
    grouped = groups is not None and not color_mode
    recolor = color_overrides(args.colors, lays) if args.colors else {}
    min_node = args.min_node if args.min_node is not None else (0.0 if groups is not None else 0.01)
    how = args.order if args.order != "auto" else ("groups" if groups is not None else "barycenter")
    rois = [str(r) for r in dict.fromkeys(df["roi"].astype(str))]
    all_flows, all_nodes, outputs, specs, summary, checks = [], [], [], [], [], {}
    identity = _identity(ds)
    for roi in rois:
        g = df[df["roi"].astype(str) == roi]
        res = compute(g, lays, hard=args.hard, drop_unlabeled=args.drop_unlabeled, min_node=min_node)
        order = order_nodes(res, how, group_k)
        if color_mode and not args.hard:
            checks[roi] = group_flow_check(res, group_k, gdf[gdf["roi"].astype(str) == roi], glays, args)
        flows, nodes = tables(roi, lays, res, order, grouped, args.label_mode, identity, groups, maps, recolor,
                              color_groups=color_groups, max_members=args.max_members, name_genes=args.name_genes)
        all_flows.append(flows)
        all_nodes.append(nodes)
        cov = ", ".join(f"{ly.id} {100 * c:.1f}%" for ly, c in zip(lays, res["coverage"]))
        echo(f"{roi}: {len(g):,} molecules (count {res['total']:,.0f}); coverage {cov}; labeled in all layers "
             f"{100 * res['all_coverage']:.1f}%")
        for ci, ly in enumerate(lays):
            gn = nodes[nodes.column == ci]
            echo(f"  {ly.id:<18} " + ", ".join(f"{r.label} {100 * r.pct:.0f}%" for r in gn.itertuples()
                                               if r.pct >= 0.01))
            lumped = gn[gn.K == OTHER_K]
            if len(lumped):
                log.info("  %-18s lumped into '%s' (< %.3g of the column): K %s", ly.id, OTHER, min_node,
                         lumped["members"].iloc[0])
        pre = f"{out}.sankey" if len(rois) == 1 else f"{out}.{M.safe_name(roi)}.sankey"
        title = args.title or str(roi)
        def build(a, nodes=nodes, flows=flows, title=title, res=res):
            return figure(nodes, flows, titles, title, a, args.drop_unlabeled, res["all_coverage"], res["total"],
                          brackets=group_brackets(nodes) if args.group_headers else None,
                          draft_names=drafts and not grouped)
        trim = T.from_args(args)             # --trim: no blank border (cartoagent.trim)
        # with --trim and --total-width-mm: laid out again, wider, until what is drawn fills the page width
        fig, geom = T.relayout(args, build, option="total_width_mm")
        if args.total_width_mm:   # the page width is the point: saved as it is, not cropped to its content
            from cartoagent import figures as F
            paths = [str(p) for p in F.save_exact(fig, pre, dpi=args.dpi, formats=("pdf", "png"), trim=trim)]
        else:
            paths = [str(p) for p in P.save_figure(fig, pre, dpi=args.dpi, trim=trim)]
        if trim:
            trims[str(roi)] = dict(trim.report)
            log.info("%s: trimmed to %g x %g mm", Path(pre).name, *trim.report["size_mm"])
        outputs += paths
        sub = (f"{res['total']:,.0f} molecules; coverage {cov}; labeled in all layers "
               f"{100 * res['all_coverage']:.1f}%" + ("; unlabeled molecules dropped" if args.drop_unlabeled else "")
               + ("; hard labels (K1)" if args.hard else "; posterior-weighted (count*P)")
               + ("; draft names" if drafts and not grouped else ""))
        pfig = plotly_figure(nodes, flows, titles, geom, args.band_color, alpha=args.band_alpha,
                             min_label=args.min_label)
        note = ("Flows: molecules' mass between labels of consecutive columns "
                + ("(K1 labels, weight count). " if args.hard else
                   "(sum of count * P_from * P_to over the top-k slots; posteriors renormalised per molecule). ")
                + ("Molecules unlabeled in any layer were dropped. " if args.drop_unlabeled else
                   "Molecules without a label in a layer form its 'Unlabeled' node. ")
                + (f"Labels grouped by {Path(args.groups).name}. " if grouped else "")
                + (f"Labels coloured and ordered by their group in {Path(args.groups).name}. " if color_mode else "")
                + "Generated by cartoagent sankey (local file).")
        html_path = None
        if not args.no_html:
            html_path = str(write_html(f"{pre}.html", pfig, paths[1], title, sub, nodes, titles, note))
            outputs.append(html_path)
        files = {"png": paths[1], "pdf": paths[0], "html": html_path,
                 "tsv": f"{out}.sankey.tsv", "nodes": f"{out}.sankey.nodes.tsv"}
        js = {"kind": "sankey", "version": 1, "title": title, "subtitle": sub, "roi": str(roi),
              "dataset": ds.name, "sample": ds.sample, "route": inputs.get("route"),
              "layers": [ly.id for ly in lays], "titles": titles, "mode": "hard" if args.hard else "soft", "drop_unlabeled": args.drop_unlabeled,
              "groups": args.groups, "group_mode": args.group_mode if args.groups else None,
              "coverage": dict(zip([ly.id for ly in lays], res["coverage"])),
              "all_layers_coverage": res["all_coverage"], "total": res["total"],
              "nodes": json.loads(nodes.drop(columns=["roi"]).to_json(orient="records")),
              "links": json.loads(flows[["step", "layer_from", "K_from", "label_from", "layer_to", "K_to", "label_to",
                                         "mass", "frac_of_from", "frac_of_to"]].to_json(orient="records"))
              if len(flows) else [],
              "files": files, "plotly": pfig, "plotly_js": PLOTLY_URL, "note": note}
        Path(f"{pre}.json").write_text(json.dumps(js, indent=1, default=str) + "\n")
        outputs.append(f"{pre}.json")
        specs.append(js)
        summary.append({"roi": str(roi), "n_molecules": int(len(g)), "total": res["total"],
                        "coverage": js["coverage"], "all_layers_coverage": res["all_coverage"],
                        "column_total": res["column_total"], "layers": _layer_summary(lays, res, nodes),
                        "files": dict(files, json=f"{pre}.json"),
                        **({"trim": trims[str(roi)], "size_mm": trims[str(roi)]["size_mm"]} if trim else {})})
    ft = write_tsv(pd.concat(all_flows, ignore_index=True), f"{out}.sankey.tsv")
    nt = write_tsv(pd.concat(all_nodes, ignore_index=True), f"{out}.sankey.nodes.tsv")
    outputs = [str(ft), str(nt)] + outputs
    params = {"layers": [ly.id for ly in lays], "titles": titles, "hard": args.hard, "bbox": args.bbox,
              "source": args.source, "route": inputs.get("route"),
              "groups": args.groups, "drop_unlabeled": args.drop_unlabeled, "min_node": min_node,
              "order": how, "pool": args.pool, "pool_duplicates_dropped": pool_dups, "label_mode": args.label_mode, "min_label": args.min_label,
              "colors": args.colors, "group_mode": args.group_mode if args.groups else None,
              "group_headers": args.group_headers, "max_members": args.max_members, "name_genes": args.name_genes,
              "names_note": "draft names" if drafts and not grouped else None,
              "look": {"width_mm": args.width, "total_width_mm": args.total_width_mm, "align": args.align,
                       "node_gap_mm": list(node_gaps(args.node_gap_mm)), "label_collide": args.label_collide,
                       "label_box": not args.no_label_box, "band_alpha": args.band_alpha,
                       "node_outline": args.node_outline, "node_outline_color": args.node_outline_color},
              "weights": "count" if args.hard else "count * P_from * P_to (P renormalised over top-k per molecule)",
              "elapsed_s": round(time.time() - t0, 2)}
    if trims:                                # only with --trim: the Record of other calls is as before
        params["trim"] = trims
    prov = tools.write_provenance(f"{out}.sankey", inputs=inputs, outputs=outputs, params=params,
                                  notes={"joins": df.attrs.get("joins"), "group_map": maps or color_groups,
                                         "group_flow_check": checks or None,
                                         "coverage": {s["roi"]: s["coverage"] for s in specs},
                                         "descriptive": "sums of count*P; no tests or p-values"})
    for o in outputs + ([str(prov)] if prov else []):
        echo(o)
    return {"dataset": ds.name, "sample": ds.sample, "route": inputs.get("route"),
            "layers": [ly.id for ly in lays], "titles": titles, "mode": "hard" if args.hard else "soft", "drop_unlabeled": args.drop_unlabeled, "rois": summary,
            "outputs": outputs, "provenance": str(prov) if prov else None,
            "group_mode": args.group_mode if args.groups else None,
            "group_flow_check": checks or None}
