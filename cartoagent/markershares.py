"""Marker shares: which label each Layer gives to the molecules of known marker genes.

A gene-sets file names marker genes of cell types or structures, and optionally which label of each Layer
counts as the matching one (the user's decision, recorded in the file). `cartoagent composition --gene-sets`
sums, per gene set and Layer, the marker molecules each label receives; `cartoagent plot marker-shares` draws
them; `cartoagent marker-ceiling` (cartoagent/ceiling.py) reads the same file.

Gene-sets file (TSV, columns read by name, '#' lines and blank lines ignored):

    set           gene     match                       class
    Endothelial   PECAM1   t12-f48:7;xeniumranger:3
    Endothelial   CD34
    Mesangial     PDGFRB   t12-f48:12;topact:Mix

- `set` and `gene` are required; a `gene` cell may hold a comma list. Set order = file order.
- `match` (optional) gives the matching labels of the set: items separated by ';', each `LAYER:T,T` or
  `T,T` (no layer: every Layer without its own item). A target T is a label K (integer) or a label name; for a
  table made with --groups, a group name. An item for a model also covers its '<model>-cell' Layer unless that
  Layer has its own item. The match of a set may be split over its rows; the items are joined. Names that hold
  ',' or ';' cannot be given by name: use K.
- `class` (optional, read by marker-ceiling only): the marker class of the set. Without it, sets that match the
  same labels of the ceiling's Layer form one class.

Shares table (<out>.marker-shares.tsv), one row per set x Layer x unit x label:

    set layer K name mass fraction coverage <per> n_molecules matching  (+ color total_mass labeled_mass genes
    match sample dataset, and groups members background with --groups)

- <per> is `roi` or `gene` (--per): the ROI or marker gene the row sums; the value 'pooled' sums them all (every
  ROI, every gene of the set).
- mass: the set's marker count the label receives. Hard (default): count of the molecules whose top label K1 is
  K. Soft (--soft): count * P over K1..K3.
- K = -1, name 'No call': the marker count no label receives (unlabelled molecules; with --soft also the
  probability left beyond K3). Fractions = mass / total marker count of the unit, so they sum to 1 with the No
  call row.
- coverage = labelled mass / total marker count (1 - No call fraction).
- n_molecules: molecules whose K1 is K (No call: molecules with no K1).
- matching: True for the set's matching labels in this Layer, False otherwise (No call: False); empty when the
  file gives no match for this Layer.

match_summary gives, per set x Layer x unit, the share in the matching labels (match_share) and, when coverage is
below 1, the same share of the labelled molecules only (match_share_of_labelled = match_share / coverage).
Python here only sums counts (docs/adr/0002).
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

POOLED = "pooled"
NO_CALL = "No call"
NO_CALL_K = -1
NO_CALL_HEX = "#ffffff"
PER = ("roi", "gene")
COLUMNS = ["set", "layer", "K", "name", "mass", "fraction", "coverage", "<per>", "n_molecules", "matching"]


def columns(per):
    """The contract columns of a shares table made with --per `per`."""
    return [per if c == "<per>" else c for c in COLUMNS]


# ---------------------------------------------------------------- gene sets

@dataclass
class GeneSet:
    name: str
    genes: list = field(default_factory=list)
    match: list = field(default_factory=list)     # [(layer key or None, [targets])]
    match_text: str = ""
    klass: str = None                             # the `class` column (marker-ceiling), when given


def _key(layer):
    """Layer id compared in any spelling (t12_f48 = t12-f48, case-insensitive)."""
    return str(layer).strip().lower().replace("_", "-")


def parse_match(text, layers=None):
    """`match` text -> [(layer key or None, [targets])]. An item 'X:T,T' is read as LAYER:targets when X has no
    space (or, given `layers`, when X names one of them, '-cell' included); else the whole item is targets."""
    out = []
    known = {_key(lid) for lid in layers or ()}
    for item in str(text or "").split(";"):
        item = item.strip()
        if not item:
            continue
        layer, sep, rest = item.partition(":")
        lk = _key(layer)
        if sep and layer.strip() and (lk in known or (not known and " " not in layer.strip())):
            targets = [t.strip() for t in rest.split(",") if t.strip()]
            if not targets:
                raise UserFixableError(f"match item '{item}': no labels after '{layer}:'")
            out.append((lk, targets))
        else:
            out.append((None, [t.strip() for t in item.split(",") if t.strip()]))
    return out


def _split_genes(cell):
    return [g.strip() for g in str(cell).replace(" ", ",").split(",") if g.strip() and g.strip().lower() != "nan"]


def read_gene_sets(path):
    """[GeneSet] from a gene-sets TSV (module doc), in file order. Exit 4 on a missing column or an empty set."""
    p = Path(path)
    if not p.is_file():
        raise UserFixableError(f"gene-sets file not found: {path}")
    df = pd.read_csv(p, sep="\t", comment="#", dtype=str, keep_default_na=False, skip_blank_lines=True)
    df.columns = [str(c).strip().lower() for c in df.columns]
    miss = [c for c in ("set", "gene") if c not in df.columns]
    if miss:
        raise UserFixableError(f"{path}: gene-sets file needs the columns set and gene (missing {', '.join(miss)}; "
                               f"has {', '.join(df.columns)})")
    sets = {}
    for r in df.itertuples(index=False):
        name = str(r.set).strip()
        if not name:
            continue
        gs = sets.setdefault(name, GeneSet(name))
        for g in _split_genes(r.gene):
            if g not in gs.genes:
                gs.genes.append(g)
        m = str(getattr(r, "match", "") or "").strip()
        if m and m not in gs.match_text.split(";"):
            gs.match_text = ";".join(x for x in (gs.match_text, m) if x)
        k = str(getattr(r, "class", "") or "").strip()
        if k:
            if gs.klass and gs.klass != k:
                raise UserFixableError(f"{path}: set '{name}' has two classes ('{gs.klass}', '{k}')")
            gs.klass = k
    out = list(sets.values())
    for gs in out:
        if not gs.genes:
            raise UserFixableError(f"{path}: set '{gs.name}' has no genes")
        gs.match = parse_match(gs.match_text)
    if not out:
        raise UserFixableError(f"{path}: no gene sets")
    return out


def parse_gene_set_args(specs):
    """--gene-set NAME=G1,G2 values -> [GeneSet] (no match)."""
    out = []
    for spec in specs or []:
        name, sep, genes = str(spec).partition("=")
        gl = _split_genes(genes)
        if not sep or not name.strip() or not gl:
            raise UserFixableError(f"--gene-set needs NAME=G1,G2, got '{spec}'")
        out.append(GeneSet(name.strip(), list(dict.fromkeys(gl))))
    return out


def combine(*groups):
    """Concatenate lists of GeneSet; a set name given twice exits 4."""
    out, seen = [], set()
    for grp in groups:
        for gs in grp or []:
            if gs.name in seen:
                raise UserFixableError(f"gene set '{gs.name}' is given twice")
            seen.add(gs.name)
            out.append(gs)
    return out


def all_genes(sets):
    """Every marker gene of the sets, in order, once."""
    return list(dict.fromkeys(g for gs in sets for g in gs.genes))


def apply_match_file(sets, path):
    """Replace the match of `sets` by the `match` column of a gene-sets file (by set name)."""
    other = {gs.name: gs for gs in read_gene_sets(path)}
    for gs in sets:
        if gs.name in other:
            gs.match, gs.match_text = other[gs.name].match, other[gs.name].match_text
    return sets


# ---------------------------------------------------------------- match resolution

def items_for(match, layer_id):
    """The match targets that apply to `layer_id`: its own items, else its model's (for '<model>-cell'), else the
    items without a layer. None when nothing applies."""
    lk = _key(layer_id)
    own = [t for k, ts in match if k == lk for t in ts]
    if own:
        return own
    if lk.endswith("-cell"):
        base = [t for k, ts in match if k == lk[:-len("-cell")] for t in ts]
        if base:
            return base
    free = [t for k, ts in match if k is None for t in ts]
    return free or None


def resolve_targets(targets, names, layer_id, strict=True, groups=None):
    """Set of K for `targets` (K integers or names, compared case-insensitively) given {K: name}. groups:
    {group name: [K]} so a group name expands to its member K. Unknown targets exit 4 when strict, else are
    logged and skipped."""
    by_name = {}
    for k, n in names.items():
        by_name.setdefault(str(n).strip().lower(), set()).add(int(k))
    gl = {str(g).strip().lower(): set(map(int, ks)) for g, ks in (groups or {}).items()}
    out, bad = set(), []
    for t in targets:
        s = str(t).strip()
        try:
            k = int(s)
        except ValueError:
            k = None
        if k is not None and k in names:
            out.add(k)
        elif s.lower() in by_name:
            out |= by_name[s.lower()]
        elif s.lower() in gl:
            out |= gl[s.lower()]
        else:
            bad.append(s)
    if bad:
        msg = (f"match for layer {layer_id}: {', '.join(bad)} is not a label of the layer (labels: "
               + ", ".join(f"{k}:{names[k]}" for k in sorted(names)[:40]) + (" ..." if len(names) > 40 else "") + ")")
        if strict:
            raise UserFixableError(msg)
        log.warning("%s; ignored", msg)
    return out


def matching_ks(gs, layer_id, names, groups=None):
    """Set of matching K of a GeneSet in a Layer, or None when its match says nothing about the Layer. Targets of
    an item naming the Layer must exist (exit 4); targets of a layer-free item may be missing in some Layers."""
    targets = items_for(gs.match, layer_id)
    if targets is None:
        return None
    own = any(k is not None for k, _ in gs.match if k in (_key(layer_id), _key(layer_id).removesuffix("-cell")))
    return resolve_targets(targets, names, layer_id, strict=own, groups=groups)


# ---------------------------------------------------------------- shares

def _slots(g, lid, hard):
    """[(K, w)] per label slot (summaries.slots; imported lazily to keep this module light)."""
    from cartoagent.summaries import slots
    return slots(g, lid, hard)


def _unit_rows(g, lay, hard, n, names, colors):
    """mass, n_molecules per K (0..n-1) and the No call mass of the molecules in g."""
    total = float(g["count"].sum())
    mass = np.zeros(n)
    for k, w in _slots(g, lay.id, hard):
        ok = k >= 0
        if ok.any():
            mass += np.bincount(k[ok], weights=w[ok], minlength=n)[:n]
    k1 = g[f"{lay.id}_K1"].to_numpy().astype(np.int64)
    nmol = np.bincount(k1[k1 >= 0], minlength=n)[:n]
    lab = float(mass.sum())
    nocall = max(total - lab, 0.0)
    return total, lab, mass, nmol, int((k1 < 0).sum()), nocall


def _n_and_meta(lay, df):
    from cartoagent.summaries import _n_labels, _names_colors
    n = _n_labels(lay, [df[f"{lay.id}_K1"].to_numpy().astype(np.int64)])
    names, colors = _names_colors(lay, n)
    return n, names, colors


def shares(df, layers, sets, hard=True, per="roi", identity=None, groups=None):
    """Long shares table (module doc) for the molecule table `df` (columns count roi gene <layer>_K1..) and Layer
    objects `layers`. per: 'roi' or 'gene' (rows per ROI or per marker gene, plus the pooled rows). identity:
    {sample, dataset} columns. groups: {layer id: {group name: [K]}} for group names in match targets."""
    if per not in PER:
        raise UserFixableError(f"--per must be one of {', '.join(PER)}, got '{per}'")
    gene = df["gene"].astype(str)
    rows = []
    for lay in layers:
        if f"{lay.id}_K1" not in df.columns:
            raise UserFixableError(f"molecule table has no columns for layer '{lay.id}'")
        n, names, colors = _n_and_meta(lay, df)
        nm = dict(enumerate(names))
        for gs in sets:
            sub = df[gene.isin(gs.genes).to_numpy()]
            ks = matching_ks(gs, lay.id, nm, groups=(groups or {}).get(lay.id))
            if not len(sub):
                log.warning("set %s: no molecules of %s in the table", gs.name, ", ".join(gs.genes))
            units = [(POOLED, sub)]
            if per == "roi":
                units += [(str(r), g) for r, g in sub.groupby("roi", sort=False, observed=True)]
            else:
                sg = sub["gene"].astype(str)
                units += [(gn, sub[(sg == gn).to_numpy()]) for gn in gs.genes]
            for unit, g in units:
                total, lab, mass, nmol, n_nc, nocall = _unit_rows(g, lay, hard, n, names, colors)
                frac = (mass / total) if total > 0 else np.full(n, np.nan)
                cov = lab / total if total > 0 else np.nan
                match = (pd.Series([k in ks for k in range(n)], dtype=object) if ks is not None
                         else pd.Series([None] * n, dtype=object))
                base = {"set": gs.name, "layer": lay.id}
                rows.append(pd.DataFrame({
                    **base, "K": np.arange(n), "name": names, "mass": mass, "fraction": frac, "coverage": cov,
                    per: unit, "n_molecules": nmol, "matching": match, "color": colors,
                    "total_mass": total, "labeled_mass": lab}))
                rows.append(pd.DataFrame([{
                    **base, "K": NO_CALL_K, "name": NO_CALL, "mass": nocall,
                    "fraction": nocall / total if total > 0 else np.nan, "coverage": cov, per: unit,
                    "n_molecules": n_nc, "matching": False if ks is not None else None, "color": NO_CALL_HEX,
                    "total_mass": total, "labeled_mass": lab}]))
    cols = columns(per) + ["color", "total_mass", "labeled_mass"]
    out = pd.concat(rows, ignore_index=True)[cols] if rows else pd.DataFrame(columns=cols)
    info = {gs.name: gs for gs in sets}
    out["genes"] = out["set"].map(lambda s: ",".join(info[s].genes))
    out["match"] = out["set"].map(lambda s: info[s].match_text)
    for c, v in (identity or {}).items():
        out[c] = v
    return out


def per_column(tab):
    """'roi' or 'gene': the unit column of a shares table."""
    for c in PER:
        if c in tab.columns:
            return c
    raise UserFixableError("not a marker-shares table: it has neither a roi nor a gene column")


def _truthy(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("true", "1", "yes", "t"):
        return True
    if s in ("false", "0", "no", "f"):
        return False
    return None


def matching_mask(tab):
    """Boolean Series: rows whose `matching` is true (missing -> False)."""
    return tab["matching"].map(lambda v: _truthy(v) is True).astype(bool)


def has_match(tab):
    """Boolean Series: rows of a (set, layer) for which the table records a match (True or False)."""
    return tab["matching"].map(lambda v: _truthy(v) is not None).astype(bool)


def match_summary(tab):
    """One row per set x layer x unit: set layer <per> total_mass coverage no_call_share match_share
    match_share_of_labelled matching_labels. match_share is NaN when no match is recorded for the Layer;
    match_share_of_labelled (= match_share / coverage) only when coverage is below 1."""
    per = per_column(tab)
    t = tab.copy()
    t["_m"] = matching_mask(t)
    t["_h"] = has_match(t)
    rows = []
    for (s, lid, u), g in t.groupby(["set", "layer", per], sort=False):
        tot = float(g["total_mass"].iloc[0])
        cov = float(g["coverage"].iloc[0]) if pd.notna(g["coverage"].iloc[0]) else np.nan
        known = bool(g["_h"].any())
        ms = float(g.loc[g["_m"], "fraction"].sum()) if known and tot > 0 else np.nan
        ofl = ms / cov if known and np.isfinite(ms) and np.isfinite(cov) and 0 < cov < 1 else np.nan
        lab = g[g["_m"]]
        rows.append({"set": s, "layer": lid, per: u, "total_mass": tot, "coverage": cov,
                     "no_call_share": float(g.loc[g["K"] == NO_CALL_K, "fraction"].sum()) if tot > 0 else np.nan,
                     "match_share": ms, "match_share_of_labelled": ofl,
                     "matching_labels": " + ".join(f"{int(k)}:{n}" for k, n in zip(lab["K"], lab["name"]))})
    return pd.DataFrame(rows)


def recompute_matching(tab, sets, groups=None):
    """Copy of a shares table whose `matching` and `match` columns come from `sets` (a gene-sets file's match),
    resolved against each layer's K and names in the table. Sets not in `sets` keep their values."""
    out = tab.copy()
    out["matching"] = out["matching"].astype(object)
    info = {gs.name: gs for gs in sets}
    for (s, lid), g in out.groupby(["set", "layer"], sort=False):
        gs = info.get(s)
        if gs is None:
            continue
        names = {int(k): str(n) for k, n in zip(g["K"], g["name"]) if int(k) >= 0}
        ks = matching_ks(gs, lid, names, groups=(groups or {}).get(lid))
        idx = g.index
        if ks is None:
            out.loc[idx, "matching"] = None
        else:
            out.loc[idx, "matching"] = [bool(int(k) in ks) for k in g["K"]]
        out.loc[idx, "match"] = gs.match_text
    return out
