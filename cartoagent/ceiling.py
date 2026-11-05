"""Marker ceiling: the largest share of marker molecules that any one-label-per-unit annotation can put in the
matching class, given the marker classes (`cartoagent marker-ceiling`).

Marker classes come from a gene-sets file (cartoagent/markershares.py): each set's marker genes and its matching
labels in one Layer. Sets that match the same labels of that Layer form one class (named 'A / B'), because an
annotation that gives those labels cannot tell them apart; a `class` column in the file sets the classes
instead. A gene that belongs to two classes exits 4.

Oracle: each unit (a segmented cell, from the molecules' cell_id or a point-in-polygon join on the cell
boundaries; or a square bin of side s on the Catalog's coordinate grid, floor(x / s), floor(y / s)) gets the class
that holds most of its marker count (ties: the first class in file order; the total does not depend on the tie
rule). The ceiling of a class is the share of its marker count that lies in units given that class. It maximises
the matched marker count over all labellings with one label per unit, so it bounds any clustering of those
units at any resolution. Marker molecules in no unit (outside every cell) count as not matched.

Actual: the Layer's own hard labels (K1) per molecule; a molecule is matched when its K1 is one of its class's
matching labels. Unlabelled molecules count as not matched.

Table (ceiling_table): class unit unit_area_um2 share n_molecules (+ matched kind n_units outside_share layer).
class 'all marker classes' pools every class; n_molecules is the marker count (sum of the molecules' count);
kind 'oracle' (unit cells / bin<s>) or 'actual' (unit = the Layer id); unit_area_um2 = s² for bins (tissue µm²,
expansion-corrected), the median area of the cells holding marker molecules for cells, empty for the Layer;
outside_share = share of the marker count in no unit (actual: with no label).
Python only sums counts (docs/adr/0002).
"""

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from cartoagent import markershares as MS
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

ALL = "all marker classes"
DEFAULT_BINS = (2, 4, 6, 8, 10, 12)
COLUMNS = ["class", "unit", "unit_area_um2", "share", "n_molecules"]
EXTRA = ["matched", "kind", "n_units", "outside_share", "layer"]
CELLS = "cells"


@dataclass
class MarkerClass:
    name: str
    sets: list = field(default_factory=list)
    genes: list = field(default_factory=list)
    ks: set = field(default_factory=set)


def bin_unit(side):
    """Unit name of square bins of side `side` µm ('bin6', 'bin2.5')."""
    return f"bin{float(side):g}"


def build_classes(sets, layer_id, names, groups=None):
    """[MarkerClass] for a Layer: sets merged by their `class` (when given) or by identical matching labels.
    names: {K: name} of the Layer; groups: {group: [K]} for group names in the match. Exit 4 when a set has no
    match for the Layer or a gene falls in two classes."""
    order, by = [], {}
    for gs in sets:
        ks = MS.matching_ks(gs, layer_id, names, groups=groups)
        if ks is None:
            raise UserFixableError(f"set '{gs.name}' gives no matching labels for layer {layer_id}: add them to "
                                   "the match column of the gene-sets file (e.g. '" + layer_id + ":K,K')")
        if not ks:
            raise UserFixableError(f"set '{gs.name}': its match names no label of layer {layer_id}")
        key = ("class", gs.klass) if gs.klass else ("ks", frozenset(ks))
        if key not in by:
            by[key] = MarkerClass(gs.klass or gs.name)
            order.append(key)
        c = by[key]
        if c.sets and not gs.klass:
            c.name = f"{c.name} / {gs.name}"
        c.sets.append(gs.name)
        c.genes += [g for g in gs.genes if g not in c.genes]
        c.ks |= set(ks)
    classes = [by[k] for k in order]
    owner = {}
    for c in classes:
        for g in c.genes:
            if g in owner and owner[g] != c.name:
                raise UserFixableError(f"gene {g} is a marker of two classes ('{owner[g]}' and '{c.name}'): a "
                                       "marker class must own its genes")
            owner[g] = c.name
    if [c.name for c in classes] != list(dict.fromkeys(c.name for c in classes)):
        raise UserFixableError("two marker classes share a name: " + ", ".join(c.name for c in classes))
    return classes


def oracle(cls, cnt, unit, n_classes):
    """Majority labelling of units. cls: class index per molecule; cnt: its count; unit: unit code per molecule
    (-1: in no unit). Returns (matched marker count per class, units x classes count matrix, unit label)."""
    cls, unit = np.asarray(cls, dtype=np.int64), np.asarray(unit, dtype=np.int64)
    cnt = np.asarray(cnt, dtype=float)
    ok = unit >= 0
    nu = int(unit[ok].max()) + 1 if ok.any() else 0
    T = np.bincount(unit[ok] * n_classes + cls[ok], weights=cnt[ok],
                    minlength=nu * n_classes).reshape(nu, n_classes)
    lab = T.argmax(axis=1) if nu else np.zeros(0, dtype=np.int64)   # ties -> first class
    matched = np.array([T[lab == i, i].sum() for i in range(n_classes)])
    return matched, T, lab


def bin_codes(x, y, side):
    """Unit code per molecule for square bins of side `side` (Catalog units) on the coordinate grid:
    (floor(x / side), floor(y / side)), numbered 0..n-1."""
    ix = np.floor(np.asarray(x, dtype=float) / side).astype(np.int64)
    iy = np.floor(np.asarray(y, dtype=float) / side).astype(np.int64)
    if not len(ix):
        return np.zeros(0, dtype=np.int64)
    _, inv = np.unique(np.c_[ix, iy], axis=0, return_inverse=True)
    return np.asarray(inv).reshape(-1).astype(np.int64)


def id_codes(ids):
    """Unit code per molecule from unit ids (None / NaN: -1)."""
    s = pd.Series(ids, dtype=object)
    codes, _ = pd.factorize(s.where(s.notna(), None), use_na_sentinel=True)
    return codes.astype(np.int64)


def _rows(classes, n, matched, unit, kind, area, n_units, outside, layer):
    out = []
    for i, c in enumerate(classes):
        out.append({"class": c.name, "unit": unit, "unit_area_um2": area,
                    "share": matched[i] / n[i] if n[i] > 0 else np.nan, "n_molecules": n[i], "matched": matched[i],
                    "kind": kind, "n_units": n_units, "outside_share": outside, "layer": layer})
    N, M = float(np.sum(n)), float(np.sum(matched))
    out.insert(0, {"class": ALL, "unit": unit, "unit_area_um2": area, "share": M / N if N > 0 else np.nan,
                   "n_molecules": N, "matched": M, "kind": kind, "n_units": n_units, "outside_share": outside,
                   "layer": layer})
    return out


def ceiling_table(cls, cnt, classes, units, layer_id, k1):
    """Long ceiling table (module doc). cls/cnt: class index and count per marker molecule; units: [{unit, codes,
    area}] (codes: unit code per molecule, -1 = in no unit); k1: the Layer's top label per molecule (-1: none)."""
    C = len(classes)
    cls, cnt, k1 = np.asarray(cls), np.asarray(cnt, dtype=float), np.asarray(k1, dtype=np.int64)
    n = np.bincount(cls, weights=cnt, minlength=C)
    N = float(n.sum())
    rows = []
    for u in units:
        codes = np.asarray(u["codes"], dtype=np.int64)
        matched, T, _ = oracle(cls, cnt, codes, C)
        outside = float(cnt[codes < 0].sum()) / N if N > 0 else np.nan
        rows += _rows(classes, n, matched, u["unit"], "oracle", u.get("area"), int((T.sum(axis=1) > 0).sum()),
                      outside, layer_id)
    hit = np.array([k in classes[c].ks for c, k in zip(cls, k1)], dtype=bool) if len(cls) else np.zeros(0, bool)
    actual = np.bincount(cls[hit], weights=cnt[hit], minlength=C) if hit.any() else np.zeros(C)
    outside = float(cnt[k1 < 0].sum()) / N if N > 0 else np.nan
    rows += _rows(classes, n, actual, layer_id, "actual", np.nan, np.nan, outside, layer_id)
    return pd.DataFrame(rows, columns=COLUMNS + EXTRA)


def by_class(tab, classes):
    """Wide table: class sets genes match n_molecules, then the share per unit (oracle units in table order, then
    `actual`, the Layer's own share)."""
    info = {c.name: c for c in classes}
    oracle_units = list(dict.fromkeys(tab.loc[tab["kind"] == "oracle", "unit"]))
    rows = []
    for name in [ALL] + [c.name for c in classes]:
        g = tab[tab["class"] == name]
        c = info.get(name)
        row = {"class": name, "sets": " | ".join(c.sets) if c else "",
               "genes": ",".join(c.genes) if c else ",".join(x for cc in classes for x in cc.genes),
               "match": ",".join(str(k) for k in sorted(c.ks)) if c else "",
               "n_molecules": float(g["n_molecules"].iloc[0]) if len(g) else np.nan}
        for u in oracle_units:
            s = g.loc[(g["unit"] == u) & (g["kind"] == "oracle"), "share"]
            row[u] = float(s.iloc[0]) if len(s) else np.nan
        s = g.loc[g["kind"] == "actual", "share"]
        row["actual"] = float(s.iloc[0]) if len(s) else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def dedupe_rois(df):
    """Molecule table without the copies a molecule gets from overlapping ROIs (same x, y, gene in an earlier
    ROI): the ceiling pools the ROIs, and a molecule must count once."""
    if "roi" not in df.columns or df["roi"].nunique() < 2:
        return df
    key = (df["x"].round(4).astype(str) + "|" + df["y"].round(4).astype(str) + "|" + df["gene"].astype(str)).to_numpy()
    roi = df["roi"].astype(str).to_numpy()
    keep = np.ones(len(df), dtype=bool)
    seen = set()
    for r in dict.fromkeys(roi):
        m = roi == r
        kr = key[m]
        dup = np.fromiter((k in seen for k in kr), dtype=bool, count=len(kr))
        keep[np.nonzero(m)[0][dup]] = False
        seen.update(kr)
    if (~keep).any():
        log.info("%d marker molecules lie in more than one ROI: counted once", int((~keep).sum()))
    return df[keep]
