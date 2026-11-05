"""Write the synthetic MEX fixture of tests/test_de_cells.py: one folder per Sample, laid out as `cartoagent sc mex`
writes them (barcodes / features / matrix, cells.tsv.gz, sc_mex.provenance.json).

Design (from miniagent tests/test_de_cells.py): groups A (a1, a2) and B (b1, b2, b3; b3 has only 5 cells of
label 0, so --min-cells-per-sample 20 drops it); labels 0 (tested), 1 (neighbour) and 2. Genes:
  UPB   : higher in B within label 0 (Poisson rate 1 -> 4)
  FLAT  : the same rate everywhere
  RARE  : never expressed in label 0 (fails the eligibility filter)
  NEIGH : high in label 1, low in label 0 (passes, flagged low_spec)
  FILL  : a high constant rate, so every cell has counts
Sample a2 lists its genes in reverse order (exercises gene alignment); the last cell of every Sample has no label.

Run from the repository root to regenerate:  .venv/bin/python tests/fixtures/mex/make_fixture.py
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

GENES = ["UPB", "FLAT", "RARE", "NEIGH", "FILL"]
DESIGN = {"a1": ({0: 60, 1: 40, 2: 30}, False), "a2": ({0: 50, 1: 40, 2: 30}, False),
          "b1": ({0: 55, 1: 40, 2: 30}, True), "b2": ({0: 45, 1: 40, 2: 30}, True),
          "b3": ({0: 5, 1: 40, 2: 30}, True)}
CELL_MODEL = "seg"


def _sample(rng, n_by_label, up):
    rows, labels = [], []
    for k, n in n_by_label.items():
        for _ in range(n):
            r = {"UPB": (4.0 if up else 1.0) if k == 0 else 1.0, "FLAT": 2.0,
                 "RARE": 0.0 if k == 0 else 1.0, "NEIGH": 0.3 if k == 0 else 8.0, "FILL": 20.0}
            rows.append([rng.poisson(r[g]) for g in GENES])
            labels.append(k)
    return np.array(rows), labels


def write(root):
    from cartoagent import singlecell as SC
    root = Path(root)
    rng = np.random.default_rng(7)
    for s, (nl, up) in DESIGN.items():
        X, labels = _sample(rng, nl, up)
        order = list(range(len(GENES))) if s != "a2" else [4, 3, 2, 1, 0]
        bc = [f"{s}-c{i}" for i in range(len(labels))]
        d = root / s
        SC.write_mex(d, X[:, order], bc, [GENES[i] for i in order])
        cells = pd.DataFrame({"barcode": bc, "x": 0.0, "y": 0.0, "label": labels,
                              "label_name": [f"T{k}" for k in labels], "n_counts": X.sum(1),
                              "n_genes": (X > 0).sum(1)})
        cells["label"] = cells["label"].astype("Int64")
        cells.loc[len(cells) - 1, "label"] = pd.NA                     # one unlabelled cell
        cells.loc[len(cells) - 1, "label_name"] = "NA"
        cells.to_csv(d / SC.CELLS_FILE, sep="\t", index=False, na_rep="NA")
        prov = {"inputs": {"dataset": "synthetic", "sample": s},
                "params": {"mode": "cells", "cell_model": CELL_MODEL, "bin_um": None, "export_zoom": None,
                           "max_zoom": None, "subsampled": False, "for_per_cell_de": True}}
        (d / SC.PROVENANCE).write_text(json.dumps(prov, indent=2) + "\n")
    return root


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    print(write(Path(__file__).resolve().parent))
