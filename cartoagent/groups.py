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
`members_b`, and `background_a` / `background_b` when aggregated by `plot crosstab --groups`).

Members in labels: the label modes `members:name` ('10, 37 Macrophage') and `name (members)` ('Macrophage
(10, 37)') of plotting.label_text show a group's member K; background groups show their name alone
(members_by_group, legend_entries).
"""

import copy
import fnmatch
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import colors as colmod
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

UNGROUPED = "(ungrouped)"
UNGROUPED_HEX = "#a6a6a6"
DRAW_BACKGROUND_HEX = "#5a5a5a"   # background groups in `cartoagent draw factors --groups` (black = missing)
TRUE = {"true", "t", "yes", "y", "1"}


def _layer_key(s):
    from cartoagent.dataset import canonical_layer_id   # lazy: data layer
    s = str(s).strip()
    return "*" if s == "*" else canonical_layer_id(s)


@dataclass
class Rule:
    layer: str          # canonical layer id or '*'
    label: str          # as written
    group: str
    line: int

    @property
    def k(self):
        return int(self.label) if re.fullmatch(r"-?\d+", self.label.strip()) else None

    def label_score(self, k, name):
        """3 K, 2 exact name, 1 glob, 0 '*', None = no match."""
        lab = self.label.strip()
        if lab == "*":
            return 0
        if self.k is not None:
            return 3 if self.k == int(k) else None
        nm = str(name if name is not None else k)
        if lab.lower() == nm.lower():
            return 2
        if any(c in lab for c in "*?[") and fnmatch.fnmatchcase(nm.lower(), lab.lower()):
            return 1
        return None

    def layer_score(self, layer):
        lid = _layer_key(layer)
        if self.layer == lid:
            return 2
        if lid.endswith("-cell") and self.layer == lid[:-len("-cell")]:
            return 1
        if self.layer == "*":
            return 0
        return None


@dataclass
class Groups:
    table: pd.DataFrame                     # group color order background (sorted by order)
    rules: list = field(default_factory=list)
    source: str = None

    # ---------------------------------------------------------- group table
    @property
    def names(self):
        return self.table["group"].tolist()

    def index(self, group):
        """Group K (0..G-1 in table order; UNGROUPED -> G)."""
        if group == UNGROUPED:
            return len(self.table)
        try:
            return self.names.index(group)
        except ValueError:
            raise UserFixableError(f"group '{group}' not in the group table") from None

    def color(self, group):
        if group == UNGROUPED:
            return UNGROUPED_HEX
        return self.table.set_index("group").at[group, "color"]

    def is_background(self, group):
        if group == UNGROUPED:
            return False
        return bool(self.table.set_index("group").at[group, "background"])

    def k_table(self, with_ungrouped=False):
        """Color table K name hex r g b of the groups (K = group K)."""
        names = self.names + ([UNGROUPED] if with_ungrouped else [])
        return colmod.make_table(list(range(len(names))), [self.color(g) for g in names], names)

    # ---------------------------------------------------------- mapping
    def group_of(self, layer, k, name=None):
        """Group of label (layer, K, name) or None when no rule matches."""
        best, best_score = None, None
        for r in self.rules:
            ls = r.layer_score(layer)
            if ls is None:
                continue
            lb = r.label_score(k, name)
            if lb is None:
                continue
            score = (ls, lb)
            if best_score is None or score > best_score:   # strict: ties keep the first row
                best, best_score = r, score
        return best.group if best else None

    def resolve(self, layer, names):
        """{K: group} for every K of `names` ({K: name}); unmatched labels -> UNGROUPED (warned)."""
        out, miss = {}, []
        for k, nm in sorted(names.items()):
            g = self.group_of(layer, k, nm)
            if g is None:
                g = UNGROUPED
                miss.append(f"{k}:{nm}")
            out[int(k)] = g
        if miss:
            log.warning("groups %s: %d label(s) of %s match no rule -> '%s': %s (add a '%s * <group>' "
                        "fallback row)", self.source, len(miss), layer, UNGROUPED, ", ".join(miss[:12])
                        + (" ..." if len(miss) > 12 else ""), layer)
        return out

    def lookup(self, layer, names):
        """(int array lut: K -> group K, used groups) for remapping K columns; lut[K] = -1 beyond names."""
        mp = self.resolve(layer, names)
        n = max(mp) + 1 if mp else 0
        lut = np.full(max(n, 1), -1, dtype=np.int64)
        for k, g in mp.items():
            lut[k] = self.index(g)
        return lut, mp

    def layer_table(self, layer, names):
        """DataFrame layer K name group group_K color background, one row per label."""
        mp = self.resolve(layer, names)
        return pd.DataFrame([{"layer": layer, "K": k, "name": names[k], "group": g, "group_K": self.index(g),
                              "color": self.color(g), "background": self.is_background(g)}
                             for k, g in mp.items()])

    def uses_ungrouped(self, mapping):
        return any(g == UNGROUPED for g in mapping.values())


# ---------------------------------------------------------------- I/O

def _bool(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return False
    return str(v).strip().lower() in TRUE


def load_groups(path):
    """Read a groups file (module doc). Returns Groups."""
    p = Path(path)
    if not p.exists():
        raise UserFixableError(f"groups file not found: {path}")
    blocks, cur, hdr = {"group": [], "layer": []}, None, None
    for i, raw in enumerate(p.read_text().splitlines(), 1):
        line = raw.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cells = [c.strip() for c in line.split("\t")]
        head = cells[0].lower()
        if head in ("group", "layer") and (cur is None or head != cur or cells == hdr):
            cur, hdr = head, [c.lower() for c in cells]
            continue
        if cur is None:
            raise UserFixableError(f"{path}:{i}: expected a header line starting with 'group' or 'layer'")
        rec = dict(zip(hdr, cells + [""] * (len(hdr) - len(cells))))
        rec["_line"] = i
        blocks[cur].append(rec)
    if not blocks["layer"]:
        raise UserFixableError(f"{path}: no mapping rows (a block with header 'layer<TAB>label<TAB>group')")
    rules = []
    for r in blocks["layer"]:
        if not r.get("label") or not r.get("group"):
            raise UserFixableError(f"{path}:{r['_line']}: mapping rows need layer, label and group")
        rules.append(Rule(_layer_key(r["layer"] or "*"), r["label"], r["group"], r["_line"]))
    rows = []
    for j, r in enumerate(blocks["group"]):
        if not r.get("group"):
            raise UserFixableError(f"{path}:{r['_line']}: group rows need a group name")
        try:
            order = float(r["order"]) if r.get("order") else float(j)
        except ValueError:
            raise UserFixableError(f"{path}:{r['_line']}: order must be a number, got {r['order']!r}") from None
        color = r.get("color") or None
        if color:
            color = colmod.rgb_to_hex(colmod.hex_to_rgb(color))
        rows.append({"group": r["group"], "color": color, "order": order, "background": _bool(r.get("background")),
                     "_pos": j})
    table = pd.DataFrame(rows, columns=["group", "color", "order", "background", "_pos"])
    if table["group"].duplicated().any():
        raise UserFixableError(f"{path}: group(s) listed twice: {sorted(set(table.group[table.group.duplicated()]))}")
    extra = [g for g in dict.fromkeys(r.group for r in rules) if g not in set(table["group"])]
    if extra:
        if len(table):
            log.warning("groups %s: group(s) %s are not in the group table; appended with generated colours",
                        path, extra)
        base = (table["order"].max() + 1) if len(table) else 0
        table = pd.concat([table, pd.DataFrame({"group": extra, "color": None, "order": base + np.arange(len(extra)),
                                                "background": False, "_pos": len(table) + np.arange(len(extra))})],
                          ignore_index=True)
    table = table.sort_values(["order", "_pos"], kind="stable").reset_index(drop=True)
    if table["color"].isna().any():
        fg = [i for i in table.index if pd.isna(table.at[i, "color"])]
        pal = colmod.palette(len(fg))
        for i, c in zip(fg, pal):
            table.at[i, "color"] = "#bdbdbd" if table.at[i, "background"] else c
    table = table.drop(columns="_pos")
    table["background"] = table["background"].astype(bool)
    return Groups(table=table, rules=rules, source=str(path))


def write_groups(path, table, mapping, comment=None):
    """Write a groups file: `table` (group color order background), `mapping` rows
    (layer label group [name ...])."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if comment:
        lines += [f"# {c}" for c in str(comment).splitlines()]
    t = table.copy()
    t["background"] = t["background"].map(lambda b: "true" if b else "false")
    t["order"] = t["order"].map(lambda v: f"{float(v):g}")
    lines.append("\t".join(["group", "color", "order", "background"]))
    lines += ["\t".join(map(str, r)) for r in t[["group", "color", "order", "background"]].itertuples(index=False)]
    lines.append("")
    m = pd.DataFrame(mapping)
    cols = ["layer", "label", "group"] + [c for c in m.columns if c not in ("layer", "label", "group")]
    lines.append("\t".join(cols))
    lines += ["\t".join("" if pd.isna(v) else str(v) for v in r) for r in m[cols].itertuples(index=False)]
    p.write_text("\n".join(lines) + "\n")
    return p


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

def remap_slots(K, P, lut):
    """Map K (n, k) through lut (K -> group K), merge slots that land in the same group (sum P) and
    re-sort slots by P (desc). Missing (K < 0 or beyond lut) stays K -1 / P 0."""
    K = np.asarray(K, dtype=np.int64)
    P = np.asarray(P, dtype=float).copy()
    ok = (K >= 0) & (K < len(lut))
    G = np.where(ok, lut[np.clip(K, 0, len(lut) - 1)], -1)
    P = np.where(G >= 0, P, 0.0)
    n, k = G.shape
    for i in range(k):
        for j in range(i + 1, k):
            same = (G[:, j] == G[:, i]) & (G[:, i] >= 0)
            P[same, i] += P[same, j]
            P[same, j] = 0.0
            G[same, j] = -1
    order = np.argsort(-np.where(G >= 0, P, -1.0), axis=1, kind="stable")
    G = np.take_along_axis(G, order, axis=1)
    P = np.take_along_axis(P, order, axis=1)
    return G, P


def group_layer(layer, groups):
    """A Layer whose labels are the groups (for summaries.composition / crosstab on a remapped
    table). Returns (GroupLayer, lut, {K: group}). Works on any Layer-like object (copied, not rebuilt)."""

    class GroupLayer(type(layer)):
        # plain class attributes shadow the base class's (cached) properties, so the copy can carry the
        # group labels as instance attributes
        n_labels = names = colors = None

    names = {int(k): v for k, v in (layer.names or {}).items()}
    n = layer.n_labels or (max(names) + 1 if names else 0)
    names = {k: names.get(k, str(k)) for k in range(n)}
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
    Returns (table, [GroupLayer], {layer: {K: group}})."""
    out = df.copy()
    out.attrs = dict(df.attrs)
    glays, maps = [], {}
    for ly in layers:
        gl, lut, mp = group_layer(ly, groups)
        cols_k = [c for c in (f"{ly.id}_K{i}" for i in range(1, ly.top_k + 1)) if c in out.columns]
        cols_p = [c.replace("_K", "_P") for c in cols_k]
        if not cols_k:
            raise UserFixableError(f"molecule table has no columns for layer '{ly.id}'")
        K, P = remap_slots(out[cols_k].to_numpy(), out[cols_p].to_numpy(), lut)
        for i, (ck, cp) in enumerate(zip(cols_k, cols_p)):
            out[ck] = K[:, i]
            out[cp] = P[:, i]
        glays.append(gl)
        maps[ly.id] = mp
    return out, glays, maps


def _members_of(mapping):
    """{group: 'K,K'} from {K: group}."""
    by = {}
    for k, g in sorted(mapping.items()):
        by.setdefault(g, []).append(str(int(k)))
    return {g: ",".join(v) for g, v in by.items()}


def _members_by_group(groups, mapping):
    by = {}
    for k, g in sorted(mapping.items()):
        by.setdefault(groups.index(g), []).append(str(k))
    return {gk: ",".join(v) for gk, v in by.items()}


def annotate_composition(comp, groups, maps):
    """Add `groups` and `members` columns to a composition computed on a remapped table."""
    comp = comp.copy()
    comp["groups"] = groups.source
    comp["members"] = ""
    for lid, mp in maps.items():
        mem = _members_by_group(groups, mp)
        sel = comp["layer"] == lid
        comp.loc[sel, "members"] = comp.loc[sel, "K"].map(lambda k: mem.get(int(k), ""))
    comp["background"] = comp["name"].map(lambda g: groups.is_background(g) if g in groups.names else False)
    return comp


def annotate_crosstab(ct, groups, maps=None):
    """Add `groups`, group colours and (with maps = {layer: {K: group}} from remap_table) `members_a` /
    `members_b` (the layer's own K in each group, 'K,K') to a crosstab computed on a remapped table."""
    ct = ct.copy()
    ct["groups"] = groups.source
    ct["color_a"] = ct["name_a"].map(groups.color)
    ct["color_b"] = ct["name_b"].map(groups.color)
    if maps:
        mem = {lid: _members_by_group(groups, mp) for lid, mp in maps.items()}
        for side in ("a", "b"):
            ct[f"members_{side}"] = [mem.get(lid, {}).get(int(k), "") for lid, k in
                                     zip(ct[f"layer_{side}"], ct[f"K_{side}"])]
    return ct


# ---------------------------------------------------------------- members of groups (labels, legends)

def members_by_group(groups, layer, names, background=False):
    """{group: [K]} of one layer's labels ({K: name}), in group order. Background groups (and `(ungrouped)`) get
    an empty list unless `background`: a legend shows 'All other' without its members."""
    out = {}
    for k, g in sorted(groups.resolve(layer, names).items()):
        out.setdefault(g, [])
        if background or not (g == UNGROUPED or groups.is_background(g)):
            out[g].append(int(k))
    return dict(sorted(out.items(), key=lambda kv: groups.index(kv[0])))


def explicit_members(groups, layer):
    """{group: [K]} from the rules of `layer` that name a K (no label names needed: used when only the groups
    file is at hand). Rules by name or glob, and `*` fallbacks, are not expanded (logged by the caller)."""
    lid = _layer_key(layer)
    out = {}
    for r in groups.rules:
        if r.k is None or r.layer_score(lid) is None:
            continue
        if groups.group_of(layer, r.k, None) == r.group:   # the most specific rule for that K wins
            out.setdefault(r.group, [])
            if r.k not in out[r.group]:
                out[r.group].append(r.k)
    return {g: sorted(v) for g, v in out.items()}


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
