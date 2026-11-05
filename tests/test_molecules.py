"""Tests for cartoagent.molecules: ROI molecule tables from a Catalog's PMTiles.

Offline tests use a tiny synthetic local Catalog whose extracts are pre-placed in the cache (so no tool runs);
the network tests read the public bull2024 IgAN kidney Catalog on CartoStore and skip without access.
"""

import json
import os
import urllib.request
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cartoagent import molecules as M, roi as R, tools
from cartoagent.errors import UserFixableError

BULL = ("s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/"
        "xenium-human-kidney-igan-bull2024-20260516")
BOX = (900, 4000, 1000, 4100)


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    tools.configure()
    return tmp_path / "cache"


@pytest.fixture
def online(cache):
    """Skip unless CartoStore answers over anonymous HTTPS (and CARTOAGENT_OFFLINE is unset)."""
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    try:
        urllib.request.urlopen(M.https_src(f"{BULL}/catalog.yaml"), timeout=10).close()
    except OSError as e:
        pytest.skip(f"CartoStore not reachable: {e}")


# ---------------------------------------------------------------- pure helpers

def test_tool_sources():
    s3 = f"{BULL}/genes_all.pmtiles"
    https = M.https_src(s3)
    assert https.startswith("https://cartostore.s3.amazonaws.com/data/") and https.endswith("/genes_all.pmtiles")
    assert M.punkst_src(s3) == s3 and M.punkst_src(https) == s3        # punkst takes s3:// directly
    assert M.https_src("/local/x.pmtiles") == M.punkst_src("/local/x.pmtiles") == "/local/x.pmtiles"


def test_regions(tmp_path):
    assert [r.key for r in M.regions()] == ["all"]
    (b,) = M.regions(bbox=BOX)
    assert b.name == "bbox" and b.key == R.roi_hash(R.rect(*BOX)) and b.bounds(10) == (890, 3990, 1010, 4110)
    big = R.Roi("big", R.circle(950, 4050, 200))
    (c,) = M.regions([big], bbox=BOX)                                     # ROI clipped to the bbox
    assert c.name == "big" and c.roi.area == pytest.approx(100 * 100)
    with pytest.raises(UserFixableError):
        M.regions([big, R.Roi("big", R.rect(0, 0, 1, 1))])
    with pytest.raises(UserFixableError):
        M.regions([R.Roi("far", R.rect(0, 0, 1, 1))], bbox=BOX)


def test_read_table_and_base_without_cell_id(tmp_path):
    """Segmentation-free tables (Visium HD) get an all-missing cell_id; X/Y/Feature are normalized."""
    f = tmp_path / "b.tsv"
    f.write_text("#X\tY\tFeature\tcount\tm-pixel_K1\tm-pixel_P1\n1.0\t2.0\tG1\t3\t0\t0.9\n4.0\t5.0\tG2\t1\t1\t0.5\n")
    df = M._read_base(str(f), ["x", "y", "gene", "count", "cell_id", "m-pixel_K1", "m-pixel_P1"])
    assert list(df.columns[:5]) == ["x", "y", "gene", "count", "cell_id"]
    assert df["cell_id"].isna().all() and df.attrs["cell_ids"] is False and len(df) == 2
    t = M.read_table(str(f), ["x", "y", "gene", "count", "cell_id"])
    assert list(t["count"]) == [3, 1] and t["cell_id"].isna().all()
    with pytest.raises(UserFixableError):
        M.read_table(str(f), ["x", "y", "nope"])


def test_molecule_key_quantization():
    """Raw coordinates and their PMTiles-exported (quantized, 2-decimal) copies share a key."""
    raw = np.array([1277.65, 1278.38, 1327.6149, 7951.81])
    q = np.floor((raw + M.PMT_BOUND) / M.PMT_STEP + 0.5) * M.PMT_STEP - M.PMT_BOUND
    a = M.molecule_key(raw, raw, ["G"] * 4)
    b = M.molecule_key(np.round(q, 2), np.round(q, 2), ["G"] * 4)
    assert (a[["a", "b"]].values == b[["a", "b"]].values).all()
    assert M.PMT_STEP == pytest.approx(0.03732, abs=1e-5)
    assert M.molecule_key([1, 1], [2, 2], ["G", "G"])["occ"].tolist() == [0, 1]


def test_nn_match():
    """One-to-one, same gene, within tolerance, closest first."""
    dx, dy, dg = [0.0, 0.0, 5.0, 10.0], [0.0, 0.0, 5.0, 10.0], [0, 0, 1, 2]
    tx, ty, tg = [0.01, 0.015, 5.0, 10.0, 20.0], [0.0, 0.0, 5.01, 10.0, 20.0], [0, 0, 1, 3, 0]
    i, j = M.nn_match(dx, dy, dg, tx, ty, tg, 0.02)
    pairs = dict(zip(i.tolist(), j.tolist()))
    assert sorted(pairs) == [0, 1, 2] and {pairs[0], pairs[1]} == {0, 1} and pairs[2] == 2
    assert len(M.nn_match(dx, dy, dg, tx, ty, tg, 0.005)[0]) == 0


def test_squares_and_polygons(tmp_path):
    sq = [json.dumps([[x - 1, y - 1], [x + 1, y - 1], [x + 1, y + 1], [x - 1, y + 1]]) for x, y in ((1, 1), (3, 1))]
    assert M.square_half_side(sq) == 1.0
    k, idx = M.assign_squares([0.5, 2.5, 3.0, 9.0], [0.5, 1.0, 2.0, 9.0], [1, 3], [1, 1], [7, 8], 1.0)
    assert k.tolist() == [7, 8, 8, -1] and idx.tolist() == [0, 1, 1, -1]
    rings = [[[0, 0], [2, 0], [2, 2], [0, 2]], [[1, 1], [3, 1], [3, 3], [1, 3]]]
    k, idx, conflict = M.assign_polygons([0.5, 1.5, 2.5, 5], [0.5, 1.5, 2.5, 5], rings, [4, 5])
    assert k.tolist() == [4, 4, 5, -1] and conflict == 1                  # (1.5, 1.5) is in both: first kept
    empty = tmp_path / "e.tsv"
    empty.write_text("")
    assert len(M.read_polygons(empty)) == 0
    p = tmp_path / "p.tsv"
    p.write_text('X\tY\tVertices\tbarcode\ttopK\n1\t1\t[[0,0],[2,0],[2,2],[0,2]]\ts1\t3\n3\t1\t[[2,0],[4,0],[4,2],[2,2]]\ts2\tNA\n')
    t = M.read_polygons(p)
    assert t["id"].tolist() == ["s1", "s2"] and t["K"].tolist() == [3, -1]
    assert M.polygon_id_col(["X", "Y", "Vertices", "foo", "topK"]) == "foo"


def test_dedup_hex_fragments_and_coverage():
    frag = pd.DataFrame({"X": [0, 0, 0], "Y": [0, 0, 0], "topK": [1, 1, 2], "topP": [0.5, 0.5, 0.9],
                         "Vertices": ["[[0,0],[1,0],[1,1],[0,1]]", "[[1,0],[2,0],[2,1],[1,1]]",
                                      "[[5,5],[6,5],[6,6],[5,6]]"]})
    h = M.dedup_hex_fragments(frag).sort_values("topK").reset_index(drop=True)
    assert len(h) == 2 and h.loc[0, "area"] == pytest.approx(2) and h.loc[0, "x"] == pytest.approx(1)
    df = pd.DataFrame({"roi": ["a"] * 3, "count": [1, 2, 1], "L_K1": [0, -1, 1], "L_P1": [0.5, 0, 1.0]})
    cov = M.coverage(df, ["L"]).iloc[0]
    assert cov["labeled_count"] == 2 and cov["labeled_mass"] == pytest.approx(1.5) and cov["coverage"] == 0.375


# ---------------------------------------------------------------- synthetic Catalog, cached extracts

GENES_TSV = ("#x\ty\tgene\tcount\tcell_id\tt12-f4-pixel_K1\tt12-f4-pixel_P1\tt12-f4-pixel_K2\tt12-f4-pixel_P2"
             "\tt12-f4-pixel_K3\tt12-f4-pixel_P3\n"
             "910.5\t4010.5\tA\t1\tc1\t0\t0.9\t1\t0.1\t2\t0\n"
             "911.0\t4011.0\tB\t2\tc1\t1\t0.6\t0\t0.4\t2\t0\n"
             "950.0\t4050.0\tA\t1\tc2\t2\t1.0\t0\t0\t1\t0\n"
             "990.0\t4090.0\tB\t1\tUNASSIGNED\t3\t0.7\t2\t0.3\t1\t0\n")


@pytest.fixture
def synth(tmp_path, cache):
    """A local Catalog with an LDA model (t12-f4), a cell model (xr: cells + boundaries PMTiles) and a square
    model (sq: boundaries only). The PMTiles files are empty stand-ins: every extract is pre-placed in the cache."""
    from cartoagent.dataset import open_dataset
    d = tmp_path / "synth"
    d.mkdir()
    for f in ("genes_all.pmtiles", "xr-cells.pmtiles", "xr-boundaries.pmtiles", "sq-boundaries.pmtiles"):
        (d / f).write_bytes(b"")
    (d / "xr-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n" + "".join(f"{k}\t{k}\t0.1\t0.2\t0.3\n" for k in range(3)))
    (d / "sq-rgb.tsv").write_text((d / "xr-rgb.tsv").read_text())
    (d / "catalog.yaml").write_text(
        "id: synth\nassets:\n  sge:\n    all: genes_all.pmtiles\n  factors:\n"
        "  - id: t12-f4\n    decode_id: t12-f4-pixel\n"
        "  - id: xr\n    cells_id: xr\n    rgb: xr-rgb.tsv\n    pmtiles:\n      cells: xr-cells.pmtiles\n"
        "      boundaries: xr-boundaries.pmtiles\n"
        "  - id: sq\n    square_id: sq\n    rgb: sq-rgb.tsv\n    pmtiles:\n      boundaries: sq-boundaries.pmtiles\n")
    ds = open_dataset(str(d), model="t12-f4")
    (reg,) = M.regions(bbox=BOX)
    rdir = cache / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key
    rdir.mkdir(parents=True)
    (rdir / "genes_all.tsv").write_text(GENES_TSV)
    (rdir / "xr-cells.box60.tsv").write_text("#x\ty\tcell_id\ttopK\n910\t4010\tc1\t2\n950\t4050\tc2\tNA\n")
    sq = "".join(f"{x}\t{y}\t[[{x-20},{y-20}],[{x+20},{y-20}],[{x+20},{y+20}],[{x-20},{y+20}]]\ts{x}_{y}\t{k}\n"
                 for x, y, k in ((920, 4020, 1), (960, 4060, 0)))
    (rdir / "sq-boundaries.tsv").write_text("X\tY\tVertices\tbarcode\ttopK\n" + sq)
    for name in ("genes_all", "xr-cells.box60"):
        (rdir / f"{name}.index").write_bytes(b"")
    return ds, rdir


def test_load_molecules_from_cache(synth):
    ds, rdir = synth
    df = M.load_molecules(ds, bbox=BOX, layers="t12-f4,xr-cell,sq-cell")
    assert list(df.columns[:6]) == M.BASE_COLS + ["roi"] and len(df) == 4
    assert df["t12-f4_K1"].tolist() == [0, 1, 2, 3] and df["t12-f4_P3"].dtype == np.float32
    assert df["xr-cell_K1"].tolist() == [2, 2, -1, -1]        # c2 has no cluster; UNASSIGNED is no cell
    assert df["sq-cell_K1"].tolist() == [1, 1, 0, -1]         # point in square; (990, 4090) in none
    assert set(df["roi"]) == {"bbox"} and df.attrs["source"] == ["pmtiles"]
    joins = {j.get("layer"): j for j in df.attrs["joins"]}
    assert joins["xr-cell"]["how"] == "cell_id" and joins["xr-cell"]["unresolved_cells"] == 1
    assert joins["sq-cell"]["how"].startswith("point in square")
    cov = M.coverage(df, ["t12-f4", "xr-cell"]).set_index("layer")
    assert cov.loc["t12-f4", "coverage"] == pytest.approx(1.0) and cov.loc["xr-cell", "labeled_count"] == 3
    one = M.load_decode(ds, "t12-f4", bbox=BOX)
    assert list(one.columns) == ["x", "y", "gene", "count", "roi"] + [f"t12-f4_{a}{i}" for i in (1, 2, 3) for a in "KP"]
    with pytest.raises(UserFixableError):
        M.load_molecules(ds, bbox=BOX, source="fic")            # no raw FICTURE2 route (ADR 0001)
    with pytest.raises(UserFixableError):
        M.load_decode(ds, "xr-cell", bbox=BOX)
    M.clear_cache(ds, rdir.name)
    assert not rdir.exists()


def test_no_layers_and_genes_all_export(synth):
    """layers=[] means no label columns (gene-only / density tables), even when the Dataset has several models;
    export_genes_all returns the same cached prefix load_molecules reads."""
    ds, rdir = synth
    ds.model = None                                            # as if no --model was given: 3 models
    df = M.load_molecules(ds, bbox=BOX, layers=[])
    assert list(df.columns) == M.BASE_COLS + ["roi"] and len(df) == 4 and df.attrs["layers"] == []
    assert M.export_genes_all(ds, bbox=BOX) == rdir / "genes_all"
    (reg,) = M.regions(bbox=BOX)
    assert M.export_genes_all(ds, reg) == rdir / "genes_all"


def test_open_from_args_square_cell_model(synth):
    """--cell-model accepts a cell model or a square-bin model; anything else is exit 4 naming both kinds."""
    from cartoagent.dataset import open_from_args
    ds, _ = synth
    args = SimpleNamespace(dataset=ds.catalog_url, sample=None, model="t12-f4", runbook=None, out=None, cell_model="sq")
    assert open_from_args(args).cell_model == "sq"
    args.cell_model = "xr"
    assert open_from_args(args).cell_model == "xr"
    args.cell_model = "t12-f4"
    with pytest.raises(UserFixableError, match="cell or square"):
        open_from_args(args)


def test_dry_run_commands(synth):
    """Uncached extracts: the planned punkst / pmpoint commands are recorded and an empty table comes back."""
    ds, _ = synth
    tools.configure(dry_run=True)
    try:
        df = M.load_molecules(ds, rois=[R.Roi("glom", R.circle(500, 500, 50))], layers="t12-f4")
        assert len(df) == 0 and "t12-f4_K1" in df.columns
        M.load_boundaries(ds, rois=[R.Roi("glom", R.circle(500, 500, 50))], cell_model="xr")
        cmds = tools.commands_run()
    finally:
        tools.configure()
    assert "export-pmtiles" in cmds[0] and "--extract-region-geojson" in cmds[0] and "genes_all.pmtiles" in cmds[0]
    assert "export-polygon" in cmds[1] and "--polygon" in cmds[1] and "xr-boundaries.pmtiles" in cmds[1]


# ---------------------------------------------------------------- real data (network)

@pytest.mark.network
def test_export_box_bull2024(online, cache):
    """punkst reads a 100 x 100 µm box straight from the public genes_all.pmtiles (s3:// URL, no download)."""
    ds = SimpleNamespace(id="xenium-human-kidney-igan-bull2024-20260516",
                         name="xenium-human-kidney-igan-bull2024-20260516",
                         sample="xenium-human-kidney-igan-bull2024-20260516")
    (reg,) = M.regions(bbox=BOX)
    p = M.export_pmtiles(ds, reg, f"{BULL}/genes_all.pmtiles", name="genes_all")
    df = M.read_table(f"{p}.tsv", M.BASE_COLS + ["t12-f48-pixel_K1"])
    assert len(df) > 1000
    assert df["x"].between(BOX[0] - 0.1, BOX[2] + 0.1).all() and df["y"].between(BOX[1] - 0.1, BOX[3] + 0.1).all()
    assert p.parent == cache / "extracts" / ds.id / ds.sample / reg.key


@pytest.mark.network
def test_load_molecules_bull2024(online):
    """The full Catalog route: decode + cell layers, then cells, boundaries and hexagons of the same box."""
    from cartoagent.dataset import open_dataset
    ds = open_dataset(f"{BULL}/catalog.yaml", model="t12-f48")
    df = M.load_molecules(ds, bbox=BOX, layers="t12-f48,xeniumranger-cell")
    assert len(df) > 1000 and (df["t12-f48_K1"] >= 0).mean() > 0.99
    lab = (df["xeniumranger-cell_K1"] >= 0).mean()
    assert 0.3 < lab <= 1.0
    cells = M.load_cells(ds, bbox=BOX)
    assert len(cells) > 10 and cells["x"].between(BOX[0], BOX[2]).all()
    bnd = M.load_boundaries(ds, bbox=BOX)
    assert len(bnd) >= len(cells) and bnd["cell_id"].is_unique
    hexes = M.load_hexes(ds, bbox=BOX)
    assert len(hexes) > 0 and list(hexes.columns[:5]) == ["roi", "x", "y", "topK", "topP"]
