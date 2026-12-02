"""Label groups: map per-layer labels to shared groups, so different methods become comparable.

A groups file is one TSV with two blocks, each starting with its own header line (blank lines and
lines starting with '#' are ignored; columns are read by name):

    group             color    order  background
    Podocyte          #00b4d8  1      false
    Mesangial         #d62ad6  2      false
    All_Other         #bdbdbd  9      true

    layer             label    group      name
    t12-f48           27       Podocyte   Podocyte/capsule (PTGDS+ PDPN+)
    xeniumranger      POD      Podocyte
    topact            POD*     Podocyte
    *                 *        All_Other

Group table (`group` header): `group` (required), `color` (hex; default generated), `order`
(number; default file order) and `background` (true/false; default false). A background group is
"everything else": `cartoagent draw factors --groups` draws it dim grey over the black base so the tissue
stays visible, and plots draw it in its table colour (use a grey). Groups named only in the map are
appended with generated colours (logged).

Map (`layer` header): `layer label group` (+ any extra columns, e.g. `name`, which is ignored).
- `layer` is a layer id in any spelling (t12_f48 = t12-f48) or `*` (every layer). Rules of a model
  layer also apply to its `-cell` layer (`xeniumranger` rules cover `xeniumranger-cell`) unless the
  `-cell` layer has its own matching rule.
- `label` is a K (integer), a label name (case-insensitive), a glob on the name (`PCT*`, `*T cell*`)
  or `*` (fallback).
- For each (layer, K) the most specific rule wins: layer exact > layer via `-cell` > `*`; then
  K > exact name > glob > `*`; ties go to the first row in the file.

Labels no rule matches go to the implicit group `(ungrouped)` (grey), with a warning. Missing
(K = -1) stays missing: groups never turn unlabeled molecules into a label.

Group K: groups are numbered 0..G-1 in table order (`(ungrouped)`, when used, is G). Grouped tables
(`cartoagent composition/crosstab --groups`) use these numbers as K, the group as name and its colour, and
add a `groups` column (the file) and `members` (the layer's K list in the group; crosstabs: `members_a`,
`members_b`, `background_a` and `background_b`).

Reading the file, the rules, the remapping of a molecule table and the group columns of the tables are
cartoagent-lite's (cartoagent_lite/groups.py); drafting from rules, the colour tables of `draw` and the grouping of
finished tables by `plot` are here.

Members in labels: the label modes `members:name` ('10, 37 Macrophage') and `name (members)` ('Macrophage
(10, 37)') of plotting.label_text show a group's member K; background groups show their name alone
(members_by_group, legend_entries).
"""

import copy
import functools
import logging
import re

import numpy as np
import pandas as pd

from cartoagent import colors as colmod
from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

# The groups table, its rules, the remapping of label slots and the group columns of composition and crosstab tables
# are cartoagent-lite's (cartoagent_lite.groups; docs/adr/0022-cartoagent-lite-is-the-base.md), kept once.
_lg = _lite.load("groups", needs=("Groups", "load_groups", "remap_slots", "remap_columns", "annotate_crosstab",
                                  "resolve_table", "layer_key"))

log = logging.getLogger("cartoagent")

UNGROUPED = _lg.UNGROUPED
UNGROUPED_HEX = _lg.UNGROUPED_HEX
DRAW_BACKGROUND_HEX = "#5a5a5a"   # background groups in `cartoagent draw factors --groups` (black = missing)
TRUE = _lg.TRUE
Rule = _lg.Rule


def _user(fn):
    """fn with lite's GroupsError turned into UserFixableError (exit 4)."""
    @functools.wraps(fn)
    def wrapped(*a, **k):
        try:
            return fn(*a, **k)
        except _lg.GroupsError as e:
            raise UserFixableError(str(e)) from None
    return wrapped


def _layer_key(s):
    return _lg.layer_key(s)


class Groups(_lg.Groups):
    """cartoagent-lite's Groups (the table, the rules, group_of, resolve, lookup, layer_table) with cartoagent's
    colour table of the groups and its errors."""

    def index(self, group):
        """Group K (0..G-1 in table order; UNGROUPED -> G)."""
        return _user(super().index)(group)

    def k_table(self, with_ungrouped=False):
        """Color table K name hex r g b of the groups (K = group K)."""
        names = self.names + ([UNGROUPED] if with_ungrouped else [])
        return colmod.make_table(list(range(len(names))), [self.color(g) for g in names], names)


def _ours(g):
    return Groups(table=g.table, rules=g.rules, source=g.source, note=log.warning)


# ---------------------------------------------------------------- I/O

def load_groups(path):
    """Read a groups file (cartoagent_lite.groups has the format). Returns Groups."""
    return _ours(_user(_lg.load_groups)(path, note=log.warning))


def write_groups(path, table, mapping, comment=None):
    """Write a groups file: `table` (group color order background), `mapping` rows
    (layer label group [name ...])."""
    return _user(_lg.write_groups)(path, table, mapping, comment=comment)


# ---------------------------------------------------------------- drafting from regex rules

def parse_rule(spec):
    """'[LAYER:]GROUP=REGEX' -> (layer or None, group, compiled regex)."""
    left, sep, rx = str(spec).partition("=")
    if not sep or not left.strip() or not rx:
        raise UserFixableError(f"--rule needs [LAYER:]GROUP=REGEX, got {spec!r}")
    layer, _, group = left.rpartition(":")
    try:
        pat = re.compile(rx, re.IGNORECASE)
    except re.error as e:
        raise UserFixableError(f"--rule {spec!r}: bad regex ({e})") from None
    return (_layer_key(layer) if layer.strip() else None), group.strip(), pat


def draft(layer_names, rules, fallback=None, background=(), colors=None, match_k=True):
    """Draft a groups table + mapping from regex rules.

    layer_names: {layer_id: {K: name}}; rules: ['[LAYER:]GROUP=REGEX'] in priority order (the first
    rule that matches a label wins; rule order = group order). The regex is searched
    (case-insensitive) in the name and, with match_k, in 'K:name' (so '^27:' pins one K).
    fallback: group for labels no rule matches (written as a `<layer> * <fallback>` row, and marked
    background unless it is a regular rule group). Returns (table, mapping rows, unmatched {layer: [K]})."""
    parsed = [parse_rule(r) for r in rules]
    groups = list(dict.fromkeys(g for _, g, _ in parsed))
    if fallback and fallback not in groups:
        groups.append(fallback)
    bg = set(background or ())
    if fallback and fallback not in {g for _, g, _ in parsed}:
        bg.add(fallback)
    colors = dict(colors or {})
    fg = [g for g in groups if g not in bg and g not in colors]
    pal = dict(zip(fg, colmod.palette(len(fg))))
    table = pd.DataFrame({"group": groups,
                          "color": [colmod.rgb_to_hex(colmod.hex_to_rgb(colors[g])) if g in colors
                                    else ("#bdbdbd" if g in bg else pal[g]) for g in groups],
                          "order": np.arange(1, len(groups) + 1), "background": [g in bg for g in groups]})
    mapping, unmatched = [], {}
    for lid, names in layer_names.items():
        lk = _layer_key(lid)
        for k, nm in sorted(names.items()):
            hit = None
            for lay, g, pat in parsed:
                if lay is not None and lay != lk:
                    continue
                if pat.search(str(nm)) or (match_k and pat.search(f"{k}:{nm}")):
                    hit = g
                    break
            if hit:
                mapping.append({"layer": lid, "label": int(k), "group": hit, "name": nm})
            else:
                unmatched.setdefault(lid, []).append(int(k))
        if fallback:
            mapping.append({"layer": lid, "label": "*", "group": fallback, "name": "(fallback)"})
    return table, mapping, unmatched


# ---------------------------------------------------------------- applying groups

remap_slots = _lg.remap_slots   # K -> group K per slot, slots of one group merged (cartoagent-lite)


def group_layer(layer, groups):
    """A Layer whose labels are the groups (for summaries.composition / crosstab on a remapped
    table). Returns (GroupLayer, lut, {K: group}). Works on any Layer-like object (copied, not rebuilt)."""

    class GroupLayer(type(layer)):
        # plain class attributes shadow the base class's (cached) properties, so the copy can carry the
        # group labels as instance attributes
        n_labels = names = colors = None

    names = _lg.all_names(layer.n_labels, layer.names)
    lut, mp = groups.lookup(layer.id, names)
    gl = copy.copy(layer)
    gl.__class__ = GroupLayer
    with_ung = groups.uses_ungrouped(mp)
    tab = groups.k_table(with_ungrouped=with_ung)
    gl.n_labels = len(tab)
    gl.names = dict(zip(tab["K"].astype(int), tab["name"]))
    gl.colors = tab
    gl.base, gl.groups, gl.mapping = layer, groups, mp
    return gl, lut, mp


def remap_table(df, layers, groups):
    """Copy of a molecule table whose K/P columns of `layers` (Layer objects) carry group K.
    Returns (table, [GroupLayer], {layer: {K: group}}). The remapping is cartoagent-lite's (groups.remap_columns)."""
    out = df.copy()
    out.attrs = dict(df.attrs)
    glays, maps = [], {}
    for ly in layers:
        gl, lut, mp = group_layer(ly, groups)
        _user(_lg.remap_columns)(out, ly.id, lut, slots=ly.top_k)
        glays.append(gl)
        maps[ly.id] = mp
    return out, glays, maps


def _members_of(mapping):
    """{group: 'K,K'} from {K: group}."""
    by = {}
    for k, g in sorted(mapping.items()):
        by.setdefault(g, []).append(str(int(k)))
    return {g: ",".join(v) for g, v in by.items()}


# `groups`, `members` and `background` columns of a composition, and `groups`, group colours, `members_a/_b` and
# `background_a/_b` of a crosstab, computed on a remapped table (cartoagent-lite)
annotate_composition = _lg.annotate_composition
annotate_crosstab = _lg.annotate_crosstab


# ---------------------------------------------------------------- members of groups (labels, legends)

members_by_group = _lg.members_by_group     # {group: [K]} of one layer, background groups without members
explicit_members = _lg.explicit_members     # {group: [K]} from the rules that name a K


def legend_entries(groups, layer, names, mode="name", max_members=None, name_genes=None,
                   background_hex=DRAW_BACKGROUND_HEX):
    """[(label, hex)] of the groups a layer uses, in group order, for a legend: the label per `mode`
    (plotting.label_text: name, or members:name '10, 37 Macrophage' / name (members) 'Macrophage (10, 37)';
    background groups show their name alone), the colour as draw_color_table gives it."""
    from cartoagent import plotting as P
    _, rows = draw_color_table(groups, layer, names, background_hex=background_hex)
    mem = members_by_group(groups, layer, names)
    return [(P.label_text(gk, g, mode, members=mem.get(g, []), max_members=max_members, name_genes=name_genes), h)
            for gk, g, h in rows]


# ---------------------------------------------------------------- aggregating finished tables (cartoagent plot)

def _table_names(df, layer_col, k_col, name_col):
    return {lid: dict(zip(g[k_col].astype(int), g[name_col].astype(str)))
            for lid, g in df.groupby(layer_col, sort=False)}


def aggregate_composition(df, groups):
    """Composition table (label level) -> group level: mass and n_molecules summed, fraction
    re-derived from the summed mass, coverage kept. K = group K, name = group, color = group colour."""
    if "groups" in df.columns and df["groups"].notna().any():
        raise UserFixableError("this composition table is already grouped (has a `groups` column)")
    names = _table_names(df, "layer", "K", "name")
    keys = [c for c in ("roi", "layer", "sample", "dataset", "_file") if c in df.columns]
    rows = []
    for key, g in df.groupby(keys, sort=False, dropna=False):
        lid = g["layer"].iloc[0]
        mp = groups.resolve(lid, names[lid])
        gk = g["K"].astype(int).map(lambda k: mp.get(k, UNGROUPED))
        lab = float(g["mass"].sum())
        agg = g.assign(group=gk).groupby("group", sort=False).agg(
            mass=("mass", "sum"), n_molecules=("n_molecules", "sum"),
            members=("K", lambda s: ",".join(str(int(k)) for k in sorted(s))))
        meta = dict(zip(keys, key if isinstance(key, tuple) else (key,)))
        for grp, r in agg.iterrows():
            rows.append({**meta, "K": groups.index(grp), "name": grp, "color": groups.color(grp),
                         "mass": r["mass"], "n_molecules": r["n_molecules"],
                         "fraction": r["mass"] / lab if lab > 0 else np.nan,
                         "coverage": g["coverage"].iloc[0], "members": r["members"],
                         "background": groups.is_background(grp), "groups": groups.source})
    out = pd.DataFrame(rows)
    first = ["roi", "layer", "K", "name", "color", "mass", "n_molecules", "fraction", "coverage"]
    out = out[first + [c for c in out.columns if c not in first]]
    return out.sort_values([c for c in ("_file", "roi", "layer", "K") if c in out.columns],
                           kind="stable").reset_index(drop=True)


def aggregate_crosstab(df, groups, pseudo=0.5):
    """Crosstab table (label level) -> group level. joint is additive; expected, log2oe and the
    fractions are re-derived from the grouped joint table; log10p becomes NA (p-values do not
    aggregate: run `cartoagent crosstab --groups` for punkst p-values on groups)."""
    if "groups" in df.columns and df["groups"].notna().any():
        raise UserFixableError("this crosstab table is already grouped (has a `groups` column)")
    na = _table_names(df, "layer_a", "K_a", "name_a")
    nb = _table_names(df, "layer_b", "K_b", "name_b")
    keys = [c for c in ("roi", "layer_a", "layer_b", "sample", "dataset", "_file") if c in df.columns]
    out = []
    for key, g in df.groupby(keys, sort=False, dropna=False):
        la, lb = g["layer_a"].iloc[0], g["layer_b"].iloc[0]
        ma, mb = groups.resolve(la, na[la]), groups.resolve(lb, nb[lb])
        t = g.assign(ga=g["K_a"].astype(int).map(lambda k: ma.get(k, UNGROUPED)),
                     gb=g["K_b"].astype(int).map(lambda k: mb.get(k, UNGROUPED)))
        J = t.groupby(["ga", "gb"], sort=False)["joint"].sum().reset_index()
        rs = J.groupby("ga")["joint"].sum()
        cs = J.groupby("gb")["joint"].sum()
        tot = float(J["joint"].sum())
        meta = dict(zip(keys, key if isinstance(key, tuple) else (key,)))
        exp = rs.reindex(J["ga"]).to_numpy() * cs.reindex(J["gb"]).to_numpy() / tot if tot else 0.0
        d = pd.DataFrame({**meta, "K_a": [groups.index(x) for x in J["ga"]], "name_a": J["ga"],
                          "K_b": [groups.index(x) for x in J["gb"]], "name_b": J["gb"], "joint": J["joint"],
                          "expected": exp})
        d["log2oe"] = np.log2((d["joint"] + pseudo) / (d["expected"] + pseudo))
        d["frac_of_a"] = d["joint"] / rs.reindex(J["ga"]).to_numpy()
        d["frac_of_b"] = d["joint"] / cs.reindex(J["gb"]).to_numpy()
        d["log10p"] = np.nan
        d["total"] = tot
        if "both_coverage" in g.columns:
            d["both_coverage"] = g["both_coverage"].iloc[0]
        d["color_a"] = d["name_a"].map(groups.color)
        d["color_b"] = d["name_b"].map(groups.color)
        d["members_a"] = d["name_a"].map(_members_of(ma))
        d["members_b"] = d["name_b"].map(_members_of(mb))
        d["background_a"] = d["name_a"].map(lambda g: g != UNGROUPED and groups.is_background(g))
        d["background_b"] = d["name_b"].map(lambda g: g != UNGROUPED and groups.is_background(g))
        d["groups"] = groups.source
        out.append(d)
    out = pd.concat(out, ignore_index=True)
    first = ["roi", "layer_a", "K_a", "name_a", "layer_b", "K_b", "name_b", "joint", "expected", "log2oe",
             "frac_of_a", "frac_of_b", "log10p"]
    return out[first + [c for c in out.columns if c not in first]]


def draw_color_table(groups, layer, names, background_hex=DRAW_BACKGROUND_HEX):
    """K/hex table for drawing a layer by group: each label K takes its group's colour; background
    groups (and `(ungrouped)`) take `background_hex` (None: their table colour).
    Returns (color table K name hex r g b, legend rows [(group K, group, hex)] in group order)."""
    mp = groups.resolve(layer, names)
    def hx(g):
        if background_hex and (groups.is_background(g) or g == UNGROUPED):
            return colmod.rgb_to_hex(colmod.hex_to_rgb(background_hex))
        return groups.color(g)
    ks = sorted(mp)
    t = colmod.make_table(ks, [hx(mp[k]) for k in ks], [mp[k] for k in ks])
    used = sorted({mp[k] for k in ks}, key=groups.index)
    legend = [(groups.index(g), g, hx(g)) for g in used]
    return t, legend
