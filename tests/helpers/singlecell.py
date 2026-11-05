"""A toy Catalog for `cartoagent sc mex`: empty PMTiles stand-ins and in-memory molecule, cell and boundary tables
that a fake tools.run serves (filtered by the region or the bounds a command asks for).

Shared by tests/test_sc_mex.py and other test modules (make_catalog, opt, filter_rows and their tables), so no test
module imports another to build the Catalog. Offline: no punkst, no pmpoint, no network.
"""

import json

import numpy as np
import pandas as pd

CENTRES = {"c1": (10, 10, 0), "c2": (30, 12.5, 1), "c3": (50, 30, 2), "c4": (70, 40, 0), "c5": (90, 20, None)}
GENES = ["A", "B", "C", "D"]


def molecules(seed=3):
    """Molecules around each cell centre (cell_id set), 15 unassigned ones, and a pixel factor column."""
    rng = np.random.default_rng(seed)
    rows = []
    for cid, (cx, cy, _) in CENTRES.items():
        for _ in range(int(rng.integers(4, 14))):
            rows.append((cx + rng.uniform(-2, 2), cy + rng.uniform(-2, 2), rng.choice(GENES), 1, cid))
    for _ in range(15):
        rows.append((rng.uniform(0, 100), rng.uniform(0, 50), rng.choice(GENES), 1, "UNASSIGNED"))
    df = pd.DataFrame(rows, columns=["x", "y", "gene", "count", "cell_id"])
    df["x"], df["y"] = df["x"].round(3), df["y"].round(3)
    df["t12-f4-pixel_K1"] = rng.integers(0, 4, len(df))
    df["t12-f4-pixel_P1"] = 0.8
    return df


def squares(half=10.0):
    """Square-bin model polygons: 20 µm squares on a grid, label = (column + row) % 3."""
    rows = []
    for i, cx in enumerate(np.arange(10, 100, 20)):
        for j, cy in enumerate(np.arange(10, 60, 20)):
            v = [[cx - half, cy - half], [cx + half, cy - half], [cx + half, cy + half], [cx - half, cy + half]]
            rows.append({"X": cx, "Y": cy, "Vertices": json.dumps(v), "barcode": f"s{i}_{j}", "topK": (i + j) % 3})
    return pd.DataFrame(rows)


def make_catalog(folder, cell_ids=True, labelled_cells=True):
    """Toy Catalog: LDA t12-f4, cell model xr (cells + boundaries PMTiles), square model sq (boundaries).
    -> {dir, mol, cells, bnd, sq} (the tables a fake tools.run serves)."""
    folder.mkdir(parents=True)
    for f in ("genes_all.pmtiles", "xr-cells.pmtiles", "xr-boundaries.pmtiles", "sq-boundaries.pmtiles"):
        (folder / f).write_bytes(b"")
    rgb = "Name\tColor_index\tR\tG\tB\n" + "".join(f"{k}\t{k}\t0.1\t0.2\t0.3\n" for k in range(3))
    (folder / "xr-rgb.tsv").write_text(rgb)
    (folder / "sq-rgb.tsv").write_text(rgb)
    (folder / "xr-alias-ai.tsv").write_text("index\talias\n0\tPodocyte\n1\tTubule\n2\tImmune\n")
    (folder / "metainfo.yaml").write_text("size: {xmin: '0', ymin: '0', xmax: '100', ymax: '50'}\n")
    (folder / "catalog.yaml").write_text(
        "id: toy-sc\nassets:\n  sge:\n    all: genes_all.pmtiles\n  factors:\n"
        "  - id: t12-f4\n    decode_id: t12-f4-pixel\n"
        "  - id: xr\n    cells_id: xr\n    rgb: xr-rgb.tsv\n    alias_ai: xr-alias-ai.tsv\n    pmtiles:\n"
        "      cells: xr-cells.pmtiles\n      boundaries: xr-boundaries.pmtiles\n"
        "  - id: sq\n    square_id: sq\n    rgb: sq-rgb.tsv\n    pmtiles:\n      boundaries: sq-boundaries.pmtiles\n")
    mol = molecules()
    if not cell_ids:
        mol = mol.drop(columns="cell_id")
        mol["count"] = np.arange(len(mol)) % 3 + 1
    cells = pd.DataFrame([{"x": cx, "y": cy, "cell_id": c, "topK": k if labelled_cells else None}
                          for c, (cx, cy, k) in CENTRES.items()])
    bnd = pd.DataFrame([{"X": cx, "Y": cy, "Vertices": json.dumps([[cx - 3, cy - 3], [cx + 3, cy - 3], [cx + 3, cy + 3],
                                                                    [cx - 3, cy + 3]]),
                         "cell_id": c, "topK": k} for c, (cx, cy, k) in CENTRES.items()])
    return {"dir": folder, "mol": mol, "cells": cells, "bnd": bnd, "sq": squares()}


def opt(cmd, flag):
    """The value after `flag` in a command line, or None."""
    return cmd[cmd.index(flag) + 1] if flag in cmd else None


def filter_rows(t, cmd, xc="x", yc="y"):
    """The rows of t a punkst / pmpoint export command asks for: inside its region GeoJSON, else its bounds."""
    from cartoagent import roi as R
    geo = opt(cmd, "--extract-region-geojson") or opt(cmd, "--polygon")
    if geo:
        (roi,) = R.load_rois(geo)
        return t[R.contains_xy(roi, t[xc].to_numpy(float), t[yc].to_numpy(float))]
    if "--xmin" in cmd:
        b = [float(opt(cmd, f)) for f in ("--xmin", "--ymin", "--xmax", "--ymax")]
        return t[t[xc].between(b[0], b[2]) & t[yc].between(b[1], b[3])]
    return t
