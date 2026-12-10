"""In-memory tables with the column layouts of cartoagent.molecules loaders, and a patch that makes commands
read them instead of running punkst / pmpoint on a Catalog.

    fake_molecules   x y gene count cell_id roi <layer>_K1 <layer>_P1 .. (_K3/_P3 for decode layers)
    fake_hexes       roi x y topK topP 0..K-1 (factor columns as ints)
    fake_cells       roi cell_id x y K name
    fake_boundaries  roi cell_id K name x y area vertices (JSON exterior ring)

Missing labels follow the molecule table convention: K = -1, P = 0 (name 'NA' for cells and boundaries).

    calls = patch_loaders(monkeypatch, molecules=fake_molecules(...))
    code, payload = run_json("composition", "-d", str(folder), "-o", str(out))
    assert calls["molecules"]   # the loader was called (with its keyword arguments)
"""

import copy
import json
import sys

import numpy as np
import pandas as pd

from cartoagent import molecules as M

BASE_COLS = list(M.BASE_COLS)              # x y gene count cell_id
LOADERS = {"molecules": "load_molecules", "hexes": "load_hexes", "cells": "load_cells",
           "boundaries": "load_boundaries"}


def _layer_spec(layers):
    """[(layer id, n labels)] from {id: K}, [(id, K)], ['id:K'] or ['id'] (K = 3)."""
    if layers is None:
        return [("t12-f3", 3)]
    if isinstance(layers, dict):
        return [(str(k), int(v)) for k, v in layers.items()]
    out = []
    for item in layers:
        if isinstance(item, (tuple, list)):
            out.append((str(item[0]), int(item[1])))
        elif ":" in str(item):
            lid, k = str(item).rsplit(":", 1)
            out.append((lid, int(k)))
        else:
            out.append((str(item), 3))
    return out


def _uniform_xy(rng, n, bbox):
    x0, y0, x1, y1 = (float(v) for v in bbox)
    return rng.uniform(x0, x1, n), rng.uniform(y0, y1, n)


def fake_molecules(n=1000, genes=("NPHS1", "UMOD"), layers=None, cell_id=None, bbox=(0, 0, 100, 50), seed=0,
                   roi="all", missing=0.0):
    """A molecule table as molecules.load_molecules returns it (same columns, order and dtypes).

    layers: {layer id: n labels} (or [(id, K)], ['id:K']); default {'t12-f3': 3}. A '<cell>-cell' layer is
    hard (K1/P1 only, P1 = 1) and constant within a cell; other layers are decodes with three distinct labels
    per molecule and P1 >= P2 >= P3 (sum < 1). cell_id: None for a platform without cell ids (an all-missing
    categorical, as read_table makes it), or the number of cells (about 10% of molecules 'UNASSIGNED',
    whose '-cell' labels are missing). missing: fraction of molecules without a label in every decode layer.
    roi: one ROI name, or a sequence assigned at random. df.attrs carry layers, source, joins and coord_mode.
    """
    rng = np.random.default_rng(seed)
    genes = list(genes)
    x, y = _uniform_xy(rng, n, bbox)
    df = pd.DataFrame({
        "x": x.astype("float64"), "y": y.astype("float64"),
        "gene": pd.Categorical(rng.choice(genes, n), categories=genes),
        "count": rng.integers(1, 3, n).astype("int32")})
    if cell_id is None:
        df["cell_id"] = pd.Categorical.from_codes(np.full(n, -1, dtype=np.int8), ["UNASSIGNED"])
        cell_idx = np.full(n, -1)
    else:
        n_cells = int(cell_id)
        cell_idx = rng.integers(0, n_cells, n)
        cell_idx[rng.random(n) < 0.1] = -1
        ids = np.array([f"cell{i}" for i in range(n_cells)] + ["UNASSIGNED"], dtype=object)
        df["cell_id"] = pd.Categorical(ids[np.where(cell_idx >= 0, cell_idx, n_cells)])
    rois = [roi] if isinstance(roi, str) else list(roi)
    df["roi"] = pd.Categorical(rng.choice(rois, n) if len(rois) > 1 else np.full(n, rois[0]), categories=rois)

    lids = []
    for lid, K in _layer_spec(layers):
        lids.append(lid)
        if lid.endswith("-cell"):
            n_cells = int(cell_id) if cell_id is not None else 0
            per_cell = rng.integers(0, K, max(n_cells, 1))
            k1 = np.where(cell_idx >= 0, per_cell[np.clip(cell_idx, 0, None)], -1)
            df[f"{lid}_K1"] = k1.astype("int16")
            df[f"{lid}_P1"] = np.where(k1 >= 0, 1.0, 0.0).astype("float32")
            continue
        ks = np.argsort(rng.random((n, K)), axis=1)[:, :3]
        if K < 3:
            ks = np.concatenate([ks, np.full((n, 3 - K), -1)], axis=1)
        ps = -np.sort(-rng.dirichlet(np.ones(4), n)[:, :3], axis=1)
        ps = np.where(ks >= 0, ps, 0.0)
        lost = rng.random(n) < missing
        ks[lost] = -1
        ps[lost] = 0.0
        for i in range(3):
            df[f"{lid}_K{i + 1}"] = ks[:, i].astype("int16")
            df[f"{lid}_P{i + 1}"] = ps[:, i].astype("float32")
    df = df[BASE_COLS + ["roi"] + [c for c in df.columns if c not in BASE_COLS + ["roi"]]]
    df.attrs.update({"layers": lids, "source": ["fake"], "joins": [], "coord_mode": "pmtiles"})
    return df


def fake_hexes(n=50, K=3, pitch=10.0, seed=0, origin=(0.0, 0.0), roi="all", model="t12-f3"):
    """Hexagon table as molecules.load_hexes returns it: roi x y topK topP 0..K-1. Centres lie on a hex
    grid with centre spacing `pitch` µm; factor columns are probabilities summing to 1."""
    rng = np.random.default_rng(seed)
    ncol = int(np.ceil(np.sqrt(n)))
    i = np.arange(n)
    r, c = i // ncol, i % ncol
    x = origin[0] + c * pitch + (r % 2) * pitch / 2.0
    y = origin[1] + r * pitch * np.sqrt(3) / 2.0
    p = rng.dirichlet(np.ones(K) * 0.5, n)
    df = pd.DataFrame({"roi": roi, "x": x.astype(float), "y": y.astype(float),
                       "topK": p.argmax(axis=1).astype(int), "topP": p.max(axis=1)})
    for k in range(K):
        df[k] = p[:, k]
    df.attrs.update({"model": model, "source": "fake"})
    return df


def fake_cells(n=100, K=2, bbox=(0, 0, 100, 50), seed=0, names=None, roi="all", missing=0.0, cell_model="seg"):
    """Cell centroids as molecules.load_cells returns them: roi cell_id x y K name (K = -1, name 'NA' for a
    cell without a cluster). names: {K: name} (default str(K))."""
    rng = np.random.default_rng(seed)
    x, y = _uniform_xy(rng, n, bbox)
    k = rng.integers(0, K, n)
    k[rng.random(n) < missing] = -1
    names = names or {}
    df = pd.DataFrame({"roi": roi, "cell_id": [f"cell{i}" for i in range(n)], "x": x, "y": y, "K": k.astype(int)})
    df["name"] = [names.get(int(v), str(int(v))) if v >= 0 else "NA" for v in df["K"]]
    df.attrs.update({"cell_model": cell_model, "source": "fake"})
    return df


def fake_boundaries(n=100, K=2, bbox=(0, 0, 100, 50), seed=0, side=8.0, cells=None, names=None, roi="all",
                    cell_model="seg", family="cell"):
    """Cell polygons as molecules.load_boundaries returns them: roi cell_id K name x y area vertices, where
    vertices is the JSON exterior ring [[x, y], ..] (closed). Each cell is an axis-aligned square of side
    `side` µm around its centre. cells: a fake_cells frame to outline (its ids, K, names and centres)."""
    if cells is None:
        cells = fake_cells(n, K, bbox, seed, names=names, roi=roi, cell_model=cell_model)
    h = side / 2.0
    rows = []
    for r in cells.itertuples(index=False):
        ring = [[r.x - h, r.y - h], [r.x + h, r.y - h], [r.x + h, r.y + h], [r.x - h, r.y + h], [r.x - h, r.y - h]]
        rows.append({"roi": r.roi, "cell_id": r.cell_id, "K": int(r.K), "name": r.name, "x": r.x, "y": r.y,
                     "area": side * side, "vertices": json.dumps([[round(a, 3), round(b, 3)] for a, b in ring])})
    df = pd.DataFrame(rows, columns=["roi", "cell_id", "K", "name", "x", "y", "area", "vertices"])
    df.attrs.update({"cell_model": cell_model, "source": "fake", "family": family})
    return df


# ---------------------------------------------------------------- patching

def _roi_names(rois):
    if rois is None:
        return None
    rois = rois if isinstance(rois, (list, tuple)) else [rois]
    names = [getattr(r, "name", None) for r in rois]
    return names if names and all(isinstance(n, str) for n in names) else None


def _constant(frame, kind):
    """A loader that returns a copy of `frame`, keeping only the requested ROIs (Roi objects whose names are in
    the frame's roi column) and, for molecules, the requested genes."""
    def loader(ds, *args, **kw):
        df = frame
        names = _roi_names(kw.get("rois", args[0] if args else None))
        if names is not None and "roi" in df.columns and set(names) <= set(map(str, df["roi"].unique())):
            df = df[df["roi"].astype(str).isin(names)]
        genes = kw.get("genes")
        if kind == "molecules" and genes:
            genes = [genes] if isinstance(genes, str) else list(genes)
            df = df[df["gene"].astype(str).isin(genes)]
        out = df.reset_index(drop=True).copy()
        out.attrs = copy.deepcopy(frame.attrs)
        return out
    return loader


def patch_loaders(monkeypatch, molecules=None, hexes=None, cells=None, boundaries=None):
    """Replace molecules.load_molecules / load_hexes / load_cells / load_boundaries by fakes, in
    cartoagent.molecules and in every loaded cartoagent module that imported the function by name.

    Each argument is a DataFrame (returned as a copy, filtered to the requested ROIs and genes) or a callable
    with the loader's signature; None leaves that loader alone. Returns {kind: [call kwargs, ..]}: every
    call's keyword arguments (positional ones under 'args'), with the Dataset under 'ds'."""
    calls = {kind: [] for kind in LOADERS}
    given = {"molecules": molecules, "hexes": hexes, "cells": cells, "boundaries": boundaries}
    for kind, value in given.items():
        if value is None:
            continue
        name = LOADERS[kind]
        original = getattr(M, name)
        impl = _constant(value, kind) if isinstance(value, pd.DataFrame) else value

        def fake(ds, *args, _impl=impl, _kind=kind, **kw):
            calls[_kind].append(dict(kw, ds=ds, args=args))
            return _impl(ds, *args, **kw)

        fake.__name__ = name
        monkeypatch.setattr(M, name, fake)
        if kind == "molecules":
            # 2026-12-02: decode Layers inside ROIs are summed by punkst itself (tiles2rois, prob-dot) when punkst
            # v0.1.6 is there, without the molecule table. A test that replaces the molecule table checks the sums
            # of that table, so the punkst route is switched off with it.
            from cartoagent import summaries as S
            monkeypatch.setattr(S, "roi_sums_unavailable", lambda *a, **k: "the test's molecule table stands in")
        for mod_name, mod in list(sys.modules.items()):
            if mod is M or mod is None or not mod_name.startswith("cartoagent"):
                continue
            if getattr(mod, name, None) is original:
                monkeypatch.setattr(mod, name, fake)
    return calls
