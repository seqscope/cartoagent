"""Regression: a cells PMTiles with only a few labelled cells (cartloader: topK empty except a handful of cells,
which the CELL_MARGIN export can pick up next to one ROI and not another) still falls back to the boundaries
PMTiles labels, for the '-cell' molecule layer and for load_cells alike (offline, synthetic tables)."""

import pytest

from cartoagent import molecules as M
from test_dataset import env  # noqa: F401
from test_review_fixes import BOX, cells_cat  # noqa: F401

# cells PMTiles export over BOX + CELL_MARGIN: c1/c2 unlabelled, c8/c9 (outside BOX) labelled, as in the
# cartloader cells PMTiles of a real Xenium sample where 3 of 1106 cells near one ROI carried a topK
SPARSE = "#x\ty\tcell_id\ttopK\n910\t4010\tc1\t\n950\t4050\tc2\tNA\n960\t4060\tc4\t\n970\t4070\tc5\t\n" \
         "880\t3990\tc8\t1\n885\t3995\tc9\t0\n"
BOUNDARIES = ("X\tY\tVertices\tcell_id\ttopK\n"
              "910\t4010\t[[905,4005],[915,4005],[915,4015],[905,4015]]\tc1\t2\n"
              "950\t4050\t[[945,4045],[955,4045],[955,4055],[945,4055]]\tc2\tNA\n"
              "990\t4095\t[[985,4090],[995,4090],[995,4100],[985,4100]]\tc3\t1\n")
GENES = ("#x\ty\tgene\tcount\tcell_id\tt12-f4-pixel_K1\tt12-f4-pixel_P1\n"
         "910\t4010\tA\t1\tc1\t0\t1\n950\t4050\tB\t2\tc2\t1\t1\n990\t4090\tA\t1\tUNASSIGNED\t2\t1\n"
         "990\t4095\tB\t1\tc3\t0\t1\n")


@pytest.fixture
def sparse_cat(cells_cat):
    ds, rdir = cells_cat
    (rdir / "genes_all.tsv").write_text(GENES)
    (rdir / "cl-cells.box60.tsv").write_text(SPARSE)
    (rdir / "cl-cells.tsv").write_text(SPARSE)
    (rdir / "cl-boundaries.tsv").write_text(BOUNDARIES)
    return ds, rdir


def test_sparse_labels():
    assert M._sparse_labels(["", "NA", "", "", "1", "0"])          # 2 of 6 labelled
    assert M._sparse_labels(["", "NA"])
    assert not M._sparse_labels([])
    assert not M._sparse_labels(["1", "2", "", "3"])                # 3 of 4: a labelled layer with gaps


def test_sparse_cells_pmtiles_fall_back_to_boundaries(sparse_cat, caplog):
    ds, _ = sparse_cat
    df = M.load_molecules(ds, bbox=BOX, layers="cl-cell")
    # c1 -> 2 (boundaries), c2 -> NA in both, UNASSIGNED, c3 -> 1 (a boundaries polygon only)
    assert df["cl-cell_K1"].tolist() == [2, -1, -1, 1]
    (j,) = [j for j in df.attrs["joins"] if j.get("layer")]
    assert j["labeled"] == 2 and j["source"].endswith("cl-boundaries.pmtiles")
    assert "carry no cluster labels for 4 of 6 cells" in caplog.text
    cells = M.load_cells(ds, bbox=BOX, cell_model="cl")
    # labels the cells PMTiles carry are kept; the rest come from the boundaries
    assert dict(zip(cells["cell_id"], cells["K"])) == {"c1": 2, "c2": -1, "c4": -1, "c5": -1, "c8": 1, "c9": 0}


def test_labelled_cells_pmtiles_do_not_read_boundaries(sparse_cat, monkeypatch):
    ds, rdir = sparse_cat
    (rdir / "cl-cells.box60.tsv").write_text("#x\ty\tcell_id\ttopK\n910\t4010\tc1\t0\n950\t4050\tc2\t1\n"
                                             "990\t4095\tc3\t\n")

    def boom(*a, **k):
        raise AssertionError("boundaries read for a labelled cells PMTiles")

    monkeypatch.setattr(M, "_boundary_label_lut", boom)
    df = M.load_molecules(ds, bbox=BOX, layers="cl-cell")
    assert df["cl-cell_K1"].tolist() == [0, 1, -1, -1]
    (j,) = [j for j in df.attrs["joins"] if j.get("layer")]
    assert j["source"].endswith("cl-cells.pmtiles")
