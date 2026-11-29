"""Region detection, the ROI writers, the counts inside regions and the punkst export arguments are kept once, in
cartoagent-lite (docs/adr/0022-cartoagent-lite-is-the-base.md, step 4): cartoagent hands out lite's objects or calls
them, lite's errors come out as cartoagent's, cartoagent's shapely outline keeps its results, and lite's numpy
outline finds the same regions. Offline."""

import json
import logging

import numpy as np
import pandas as pd
import pytest
import shapely

from cartoagent import lite, molecules as M, roi as R, summaries as S
from cartoagent.commands import roi as CR
from cartoagent.errors import UserFixableError

lr = lite.load("regions")
lc = lite.load("region_counts")
lp = lite.load("punkst_run")


def _two_patches(seed=0):
    """Two dense discs of factor 5 on a uniform background of factors 0..2 (x, y, gene, count, m_K1, m_P1)."""
    rng = np.random.default_rng(seed)
    bg = rng.uniform(0, 600, (60000, 2))
    discs = []
    for cx, cy in ((150, 150), (420, 380)):
        a, rr = rng.uniform(0, 2 * np.pi, 8000), 60 * np.sqrt(rng.uniform(0, 1, 8000))
        discs.append(np.c_[cx + rr * np.cos(a), cy + rr * np.sin(a)])
    xy = np.vstack([bg] + discs)
    k = np.r_[rng.integers(0, 3, len(bg)), np.full(16000, 5)]
    genes = np.where(k == 5, "G5", np.array(["A", "B", "C"])[rng.integers(0, 3, len(k))])
    return pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "gene": genes, "count": 1, "m_K1": k, "m_P1": 1.0})


# ---------------------------------------------------------------- one copy

def test_cartoagent_hands_out_lites_objects():
    for name in ("target_mass", "gene_mass", "density_maps", "punkst_bad_vertices", "_punkst_ints", "SHAPE_DEFAULTS",
                 "PUNKST_SCALE", "WRITE_DIGITS", "DEFAULT_ZOOM", "ZOOM_KEYS", "DEFAULT_COLOR"):
        assert getattr(R, name) is getattr(lr, name), name
    assert issubclass(R.Grid, lr.Grid)
    for name in ("auto_scale", "_figure", "_finish", "place_labels"):
        assert getattr(CR, name) is getattr(lr, name), name
    assert M._export_sum is lc.export_sum and M.label_shares is lc.label_shares and M.RENAME is lc.RENAME
    assert (M.GENES_ALL_WARN, M.GENES_ALL_FAIL, M.LABEL_MIN_UNLABELLED, M.PUNKST_DROP, M.TILE_SIZE) == (
        lc.GENES_ALL_WARN, lc.GENES_ALL_FAIL, lc.LABEL_MIN_UNLABELLED, lc.PUNKST_DROP, lp.TILE_SIZE)


def test_detect_is_lites_with_the_shapely_outline(monkeypatch):
    seen = {}
    real = lr.detect

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)
    monkeypatch.setattr(lr, "detect", spy)
    table, rois, _, _, par = R.detect(_two_patches(), "m", [5], shape="blob", bounds=(0, 0, 600, 600))
    assert seen["outline"] is R._shapely_outline and seen["inside"] is R.contains_xy
    assert len(rois) == 2 and all(isinstance(r, R.Roi) and r.geom.geom_type == "Polygon" for r in rois)
    assert not set(R.LITE_ONLY_PARAMS) & set(par)      # the Record keeps its keys
    assert list(table.columns) == lr.TABLE_COLS


# ---------------------------------------------------------------- the same numbers

def test_numpy_smoothing_and_labels_equal_scipy():
    ndimage = pytest.importorskip("scipy.ndimage")
    rng = np.random.default_rng(1)
    a = rng.poisson(2.0, (61, 47)).astype(float)
    assert np.allclose(lr._gaussian(a, 3.0), ndimage.gaussian_filter(a, 3.0, mode="constant"), atol=1e-9, rtol=0)
    mask = rng.uniform(size=(80, 90)) > 0.6
    lab, n = lr._label8(mask)
    want, wn = ndimage.label(mask, structure=np.ones((3, 3), dtype=int))
    assert n == wn and np.array_equal(lab, want)


def test_lite_outline_finds_the_same_regions():
    df = _two_patches()
    for shape in ("blob", "circle"):
        t1, r1, *_ = R.detect(df, "m", [5], shape=shape, bounds=(0, 0, 600, 600))
        t2, r2, *_ = lr.detect(df, "m", [5], shape=shape, bounds=(0, 0, 600, 600))
        assert len(r1) == len(r2) == 2, shape
        for a, b in zip(r1, r2):
            pb = shapely.Polygon(lr.rings_of(b)[0])
            assert a.geom.intersection(pb).area / a.geom.union(pb).area > 0.9, shape


def test_writers_give_the_same_bytes(tmp_path):
    j, i = np.mgrid[0:15, 0:15]
    disk = (i - 7) ** 2 + (j - 7) ** 2 < 49           # a grid-traced blob: punkst refuses it until it is nudged
    cells = shapely.coverage_union_all(R._cell_boxes(R.Grid((1000, 4400, 1060, 4460), 4.0), disk))
    g = R.tool_safe(R.blob_geoms([cells], 4.0, 0)[0], "b")
    doc = R.roi_doc(g, "b", "#ff0000", "cat", 16, kind="blob")
    assert doc == lr.roi_doc(g, "b", "#ff0000", "cat", 16, kind="blob")
    rois = [R.Roi("b", g, {"color": "#ff0000", "score": 0.5}), R.Roi("c", R.circle(1100, 4500, 30))]
    a = R.write_roi_collection(tmp_path / "a.geojson", rois)
    b = lr.write_roi_collection(tmp_path / "b.geojson", [lr.Roi(r.name, R.tool_safe(r.geom), r.props) for r in rois])
    assert a.read_bytes() == b.read_bytes()
    assert json.loads(a.read_text())["features"][1]["properties"]["color"] == R.DEFAULT_COLOR


def test_hard_pseudobulk_is_lites_counts():
    df = _two_patches().assign(roi="r")

    class Layer:
        id, kind, n_labels, names, colors, model = "m", "decode", 6, {}, None, "m"
    got = S.pseudobulk(None, df, Layer(), hard=True)["r"]
    pd.testing.assert_frame_equal(got, lc.counts(df, "m_K1", 6))
    assert got.set_index("gene").loc["G5", "5"] == 16000


def test_export_command_is_lites():
    args = lp.export_pmtiles_args("s3://b/genes_all.pmtiles", "/tmp/out", box=(1, 2, 3, 4))
    assert args[:7] == ["export-pmtiles", "--in", "s3://b/genes_all.pmtiles", "--tile-size", 500, "--out", "/tmp/out"]


# ---------------------------------------------------------------- errors and notes

def test_lite_errors_are_cartoagent_errors(tmp_path):
    mm = pd.DataFrame({0: [1.0]}, index=["g1"])
    with pytest.raises(UserFixableError, match="none of the marker genes"):
        R.pick_factors(mm, ["nope"])
    with pytest.raises(UserFixableError, match="unknown ROI shape"):
        R.detect(_two_patches(), "m", [5], shape="star")
    bad = tmp_path / "x.tsv"
    bad.write_text("X\tY\tfeature\n1\t2\tA\n")
    with pytest.raises(UserFixableError, match="missing columns"):
        M.read_table(bad, ["x", "y", "gene", "count"])

    class Ds:
        def bbox(self):
            return (0.0, 0.0, 10.0, 10.0)
    with pytest.raises(UserFixableError, match=r"^--bbox \(20, 20, 30, 30\) does not overlap the Sample bbox"):
        CR.ds_bounds(Ds(), (20, 20, 30, 30))


def test_lite_notes_reach_the_cartoagent_logger(caplog):
    with caplog.at_level(logging.INFO, logger="cartoagent"):
        R.detect(_two_patches(), "m", [5], shape="blob", bounds=(0, 0, 600, 600))
        R.pick_factors(pd.DataFrame({0: [1.0], 1: [0.0]}, index=["g1"]), ["g1", "nope"])
    text = caplog.text
    assert "mask: " in text and "candidate ROI(s): 2 kept" in text
    assert "marker genes not in the model matrix (dropped): nope" in text


def test_an_older_lite_says_what_to_run():
    with pytest.raises(lite.LiteMissing, match="cartoagent_lite.regions has no no_such_name"):
        lite.load("regions", needs=("no_such_name",))
