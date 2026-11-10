"""Tests for cartoagent.molecules: ROI molecule tables from a Catalog's PMTiles or a Run directory's FICTURE2 output.

Offline tests use a tiny synthetic local Catalog, or the synthetic Run directory tests/data/run (helpers/run.py),
whose extracts are pre-placed in the cache (so no tool runs; the fic-route commands are checked in dry-run); the
network tests read the public bull2024 IgAN kidney Catalog on CartoStore and skip without access; the `localdata`
tests compare both Routes on a real Run directory (CARTOAGENT_TEST_RUN_DIR, punkst) and skip without one.
"""

import json
import os
import struct
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from helpers import run as RUN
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
    with pytest.raises(UserFixableError, match="local-catalog"):
        M.load_molecules(ds, bbox=BOX, source="fic")            # a local Catalog has no fic route (ADR 0010)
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


# ---------------------------------------------------------------- the fic route (Run directory, ADR 0010)

BOXF = (0, 0, 60, 30)   # inside the synthetic Run directory (coord range 0.2..99.6 x 0.1..49.7)
MERGED_TSV = ("#X\tY\tgene\tcount\tcell_id\tt12-f3-pixel_K1\tt12-f3-pixel_P1\tt12-f3-pixel_K2\tt12-f3-pixel_P2"
              "\tt12-f3-pixel_K3\tt12-f3-pixel_P3\n"
              "1.00\t2.00\tNPHS1\t1\tc1\t0\t0.9\t1\t0.1\t2\t1e-40\n"
              "50.00\t20.00\tUMOD\t1\tUNASSIGNED\t1\t0.6\t2\t0.4\t-1\t0\n")


def _runtime_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir(exist_ok=True)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()


@pytest.fixture
def run_root(tmp_path, monkeypatch):
    """A private copy of the synthetic Run directory (local-run, fic route), offline, own cache."""
    from helpers import run as RUN
    _runtime_env(monkeypatch, tmp_path)
    return RUN.copy_run(tmp_path)


@pytest.fixture
def run_ds(run_root):
    from cartoagent.dataset import open_dataset
    return open_dataset(str(run_root))


def _box_dir(ds, box=BOXF):
    (reg,) = M.regions(bbox=box)
    d = reg.dir(ds)
    return d


def test_sources_and_cache_names():
    assert M.SOURCES == ("auto", "pmtiles", "fic") and M.ROUTES == ("pmtiles", "fic")
    assert M.fic_cache_name(["t12-f48-pixel", "xeniumranger"]) == "fic.t12-f48-pixel.xeniumranger"
    assert M.fic_cache_name(["a", "b"], M.PIXEL_RES_OVERRIDE) == "fic.a.b.res0.01"
    assert M.fic_cache_name([]) == "fic.tiled" and M.fic_cache_name(["a/b"]) == "fic.a_b"
    with pytest.raises(UserFixableError, match="pmtiles"):
        M.choose_source(SimpleNamespace(access={}), [], "bin")      # miniagent's bin/tsv/tiled values are gone


def test_choose_source_run_directory(run_ds):
    """auto takes fic on a Run directory; pmtiles reproduces the Catalog; a further decode is fic-only."""
    ds = run_ds
    assert ds.access["mode"] == "local-run" and ds.access["fic"]
    assert M.choose_source(ds, "t12-f3") == "fic" and M.choose_source(ds, None) == "fic"
    assert M.choose_source(ds, "t12-f3,seg,seg-cell", "fic") == "fic"
    assert M.choose_source(ds, "t12-f3", "pmtiles") == "pmtiles"
    assert M.choose_source(ds, "t12-f3-res1") == "fic" and M.fic_available(ds, ["t12-f3-res1"])
    with pytest.raises(UserFixableError, match="exist only in the local FICTURE2 output"):
        M.choose_source(ds, "t12-f3,t12-f3-res1", "pmtiles")
    assert ds.fic_files_used() == []                                   # checks never count as reads


def test_choose_source_missing_files(run_root):
    from cartoagent.dataset import open_dataset
    s = run_root / "fic" / "samples" / "rep1"
    (s / "rep1.t12_f3_pixel.bin").unlink()
    ds = open_dataset(str(run_root))
    assert M.choose_source(ds, "t12-f3") == "pmtiles"                 # auto falls back
    assert M.choose_source(ds, "seg-cell") == "fic"                   # no decode needed
    with pytest.raises(UserFixableError, match="no local .bin .*t12-f3"):
        M.choose_source(ds, "t12-f3", "fic")
    (s / "rep1.tiled.tsv").unlink()
    with pytest.raises(UserFixableError, match="tiled"):
        M.choose_source(open_dataset(str(run_root)), [], "fic")


def test_choose_source_lambda_remote_local_catalog(run_root, synth, monkeypatch):
    """Lambda, remote and local-catalog Datasets never take the fic route; an explicit fic exits 4 saying why."""
    from cartoagent.dataset import open_dataset
    monkeypatch.setenv("CARTOAGENT_LAMBDA", "1")
    ds = open_dataset(str(run_root))
    assert not ds.access["fic"] and M.choose_source(ds, "t12-f3") == "pmtiles"
    with pytest.raises(UserFixableError, match="Lambda"):
        M.choose_source(ds, "t12-f3", "fic")
    with pytest.raises(UserFixableError, match="unknown layer 't12-f3-res1'"):
        M.choose_source(ds, "t12-f3-res1")                             # fic-only Layers are not listed in Lambda
    remote = SimpleNamespace(access={"mode": "remote", "fic": False, "lambda": False})
    assert M.choose_source(remote, [], "auto") == "pmtiles"
    with pytest.raises(UserFixableError, match="remote Catalog"):
        M.choose_source(remote, [], "fic")
    with pytest.raises(UserFixableError, match="local-catalog"):
        M.choose_source(synth[0], "t12-f4", "fic")


def test_fic_dry_run_commands(run_ds, monkeypatch):
    """The fic route's punkst commands: whole Sample = one merge on the run files (single-molecule decode first,
    --pixel-res-override 0.01 with pixel-mode decodes); an ROI = tile-op extracts of the tiled file and each .bin."""
    ds = run_ds
    monkeypatch.setenv("CARTOAGENT_PUNKST", "punkst")
    tools.configure(dry_run=True)
    try:
        df = M.load_molecules(ds, layers="seg,t12-f3,t12-f3-res1", source="auto")
        whole = tools.commands_run()
        tools.configure(dry_run=True)
        M.load_molecules(ds, rois=[R.Roi("g", R.circle(20, 20, 5))], layers="t12-f3,seg")
        roi_cmds = tools.commands_run()
    finally:
        tools.configure()
    assert len(df) == 0 and df.attrs["route"] == "fic" and df.attrs["coord_mode"] == "raw"
    assert df.attrs["source"] == ["fic"] and "genes_all_kept" not in df.attrs
    (cmd,) = whole
    assert "tile-op --in " in cmd and cmd.split("--in ")[1].split()[0].endswith("rep1.t12_f3_pixel")
    assert "--merge-emb" in cmd and "rep1.seg.pixel.bin" in cmd and "rep1.t12_f3_res1.bin" in cmd
    assert "--annotate-pts" in cmd and cmd.split("--annotate-pts ")[1].split()[0].endswith("rep1.tiled")
    assert "--emb-prefix t12-f3-pixel" in cmd and "--pixel-res-override 0.01" in cmd and "--anno-keep-all" in cmd
    assert "--icol-feature 2" in cmd and "export-pmtiles" not in cmd
    assert len(roi_cmds) == 3 and all("--extract-region-geojson" in c for c in roi_cmds)
    assert roi_cmds[0].split("--in ")[1].split()[0].endswith("rep1.tiled") and "--binary" not in roi_cmds[0]
    assert all("--binary" in c for c in roi_cmds[1:])
    assert "rep1.tiled" in ds.fic_files_used()[0]


def test_fic_cached_table_and_cell_layer(run_ds):
    """A cached fic-route table: raw coordinates, tiny P zeroed, the cell layer from the run's leiden table, every
    run file read in provenance_record."""
    ds = run_ds
    d = _box_dir(ds)
    (d / "fic.t12-f3-pixel.tsv").write_text(MERGED_TSV)
    for name in ("fic.t12-f3-pixel", "fic.tiled"):
        (d / f"{name}.index").write_bytes(b"")
    (d / "fic.tiled.tsv").write_text("#X\tY\tgene\tcount\tcell_id\n")
    (d / "fic.bin.t12-f3-pixel.bin").write_bytes(b"")
    (d / "fic.bin.t12-f3-pixel.index").write_bytes(b"")
    RUN.stamp_fic_caches(d, ds)
    df = M.load_molecules(ds, bbox=BOXF, layers="t12-f3,seg-cell")
    assert df.attrs["route"] == "fic" and df.attrs["coord_mode"] == "raw" and len(df) == 2
    assert df["x"].tolist() == [1.0, 50.0] and df["t12-f3_K1"].tolist() == [0, 1]
    assert df["t12-f3_P3"].tolist() == [0.0, 0.0] and df["t12-f3_K3"].tolist() == [2, -1]   # 1e-40 -> 0
    assert df["seg-cell_K1"].tolist() == [0, -1]
    joins = {j.get("layer", "base"): j for j in df.attrs["joins"]}
    assert joins["base"]["route"] == "fic" and joins["base"]["pixel_res_override"] is None
    assert joins["seg-cell"]["source"].endswith("rep1.seg.leiden.tsv.gz")
    rec = ds.provenance_record(route=df.attrs["route"])
    assert rec["route"] == "fic" and {"fic/samples/rep1/rep1.tiled", "fic/samples/rep1/rep1.t12_f3_pixel",
                                      "fic/samples/rep1/rep1.seg.leiden.tsv.gz"} <= set(rec["fic_files"])


def _write_tiled_index(path, n):
    """A punkst TSV index (header + one tile entry holding n records)."""
    head = b"XITSKNUP" + struct.pack("<IiffIIII", 0, 500, -1.0, -1.0, 0, 0, 0, 0) + struct.pack("<4f", 0, 0, 0, 0)
    entry = struct.pack("<QQIiiiiii", 0, 100, n, 0, 500, 0, 500, 0, 0) + bytes(4)
    assert len(head) == M.INDEX_HEADER_BYTES and len(entry) == M.INDEX_ENTRY_BYTES
    path.write_bytes(head + entry)


def test_load_decode_reads_the_molecule_table(run_ds, run_root):
    """On the fic route load_decode reads the merged fic molecule table (the one load_molecules builds), never the
    .bin alone: its rows match load_molecules, unlabelled molecules included, even when every molecule has count 1
    (the user's decision of 2026-11-09)."""
    ds = run_ds
    d = _box_dir(ds)
    # a third molecule the decode left unlabelled (K -1): a .bin dump had no row for it
    (d / "fic.t12-f3-pixel.tsv").write_text(MERGED_TSV + "40.00\t25.00\tUMOD\t1\tUNASSIGNED\t-1\t0\t-1\t0\t-1\t0\n")
    for name in ("fic.t12-f3-pixel", "fic.tiled", "fic.bin.t12-f3-pixel"):
        (d / f"{name}.index").write_bytes(b"")
    (d / "fic.tiled.tsv").write_text("")
    (d / "fic.bin.t12-f3-pixel.bin").write_bytes(b"")
    RUN.stamp_fic_caches(d, ds)
    cols = ["x", "y", "gene", "count", "roi"] + [f"t12-f3_{a}{i}" for i in (1, 2, 3) for a in "KP"]
    for n in (29, 30):   # 30 = NPHS1 10 + UMOD 20: every molecule has count 1, where the old .bin path applied
        _write_tiled_index(run_root / "fic" / "samples" / "rep1" / "rep1.tiled.index", n)
        assert M.unit_counts(ds) == (n == 30)
        RUN.stamp_fic_caches(d, ds)                  # the index is a source of the seeded caches
        df = M.load_decode(ds, "t12-f3", bbox=BOXF)
        mol = M.load_molecules(ds, layers=["t12-f3"], bbox=BOXF)
        assert df.attrs["rows"] == "molecules" and df.attrs["route"] == "fic" and df.attrs["coord_mode"] == "raw"
        assert list(df.columns) == cols and len(df) == 3 and set(df["roi"]) == {"bbox"}
        pd.testing.assert_frame_equal(df.reset_index(drop=True), mol[cols].reset_index(drop=True))
        assert df["t12-f3_K1"].tolist() == [0, 1, -1] and df["t12-f3_P1"].tolist()[2] == 0.0
    assert not list(d.glob("fic.dump.*"))           # no .bin dump is written any more
    with pytest.raises(UserFixableError, match="exist only in the local FICTURE2 output"):
        M.load_decode(ds, "t12-f3-res1", source="pmtiles")


def test_load_hexes_and_cells_fic(run_ds, run_root, monkeypatch):
    """Hexagons from <s>.<m>.results.tsv.gz by column name; cell centroids from <s>.<c>.leiden.xy.tsv.gz."""
    import gzip
    ds = run_ds
    res = run_root / "fic" / "samples" / "rep1" / "rep1.t12_f3.results.tsv.gz"
    with pytest.raises(UserFixableError, match="topK"):
        M.load_hexes(ds, model="t12-f3")                         # the fixture's table has K1/P1 only
    with gzip.open(res, "wt") as fh:
        fh.write("x\ty\ttopK\ttopP\t0\t1\t2\n6\t6\t0\t0.7\t0.7\t0.2\t0.1\n90\t40\t2\t0.9\t0\t0.1\t0.9\n")
    h = M.load_hexes(ds, model="t12-f3", bbox=BOXF)
    assert h.attrs["route"] == "fic" and h.attrs["source"] == str(res) and len(h) == 1
    assert list(h.columns) == ["roi", "x", "y", "topK", "topP", 0, 1, 2] and h.loc[0, 1] == pytest.approx(0.2)
    assert len(M.load_hexes(ds, model="t12-f3")) == 2
    assert any(f.endswith("rep1.t12_f3.results.tsv.gz") for f in ds.fic_files_used())
    res.unlink()
    with pytest.raises(UserFixableError, match="results.tsv.gz"):
        M.load_hexes(ds, model="t12-f3", source="fic")
    monkeypatch.setattr(ds, "factor_names", lambda lid: {0: "podocyte"})   # the fixture's seg has no colours
    c = M.load_cells(ds, cell_model="seg")
    assert c.attrs["route"] == "fic" and c["cell_id"].tolist() == ["c1"] and c["name"].tolist() == ["podocyte"]
    assert len(M.load_cells(ds, cell_model="seg", bbox=(50, 20, 60, 30))) == 0
    (run_root / "fic" / "samples" / "rep1" / "rep1.seg.leiden.xy.tsv.gz").unlink()
    with pytest.raises(UserFixableError, match="leiden.xy"):
        M.load_cells(ds, cell_model="seg", source="fic")


def test_dataset_key_separates_runs_paired_with_one_public_copy():
    """local-fic: the Catalog of record is the public copy's; two Run directories paired with it keep separate
    caches."""
    url = f"{BULL}/catalog.yaml"
    base = dict(sample_id=lambda: "x", sample_catalog_url=lambda: url)
    plain = M.dataset_key(SimpleNamespace(**base))
    a = M.dataset_key(SimpleNamespace(**base, run_root="/data/a"))
    b = M.dataset_key(SimpleNamespace(**base, run_root="/data/b"))
    assert len({plain, a, b}) == 3 and plain == M.dataset_key(SimpleNamespace(**base, run_root=None))


# ---------------------------------------------------------------- real Run directory (localdata)

def _masses(df, lid):
    rows = []
    for i in (1, 2, 3):
        k, p = f"{lid}_K{i}", f"{lid}_P{i}"
        m = df[k].to_numpy() >= 0
        rows.append(pd.DataFrame({"gene": df["gene"].astype(str).to_numpy()[m], "K": df[k].to_numpy()[m],
                                  "w": df["count"].to_numpy(float)[m] * df[p].to_numpy(float)[m]}))
    return pd.concat(rows).groupby(["gene", "K"])["w"].sum()


@pytest.mark.localdata
def test_routes_agree_on_a_run_directory(tmp_path, monkeypatch):
    """CARTOAGENT_TEST_RUN_DIR (a Run directory with fic/ and a cartl/ Catalog): in a 200 µm box at the centre of
    the Sample, the fic route and the local PMTiles route give the same molecules (paired one to one within 0.03
    µm, same gene; only molecules within 0.15 µm of the box edge may fall on one side only), the
    same per-(gene, K) masses of every single-molecule decode over the pairs (1e-6 relative), and the same hexagon
    theta."""
    from scipy.spatial import cKDTree

    from cartoagent import fic as ficmod
    from cartoagent.dataset import open_dataset
    if tools.find_binary("punkst") is None:
        pytest.skip("punkst not installed")
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    tools.configure()
    ds = open_dataset(os.environ["CARTOAGENT_TEST_RUN_DIR"])
    assert ds.access["mode"] == "local-run" and ds.access["fic"]
    x0, y0, x1, y1 = ds.bbox()
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    box = (cx - 100, cy - 100, cx + 100, cy + 100)
    lays = [lid for lid in ds.layer_ids() if not lid.endswith("-cell") and not ds.entry(lid).get("local_only")
            and ds.pixel_decode(lid, record=False) is not None
            and ficmod.is_single_molecule(ds.pixel_decode(lid, record=False))]
    assert lays, "no single-molecule decode in the Run directory"
    a = M.load_molecules(ds, bbox=box, layers=lays, source="fic")
    b = M.load_molecules(ds, bbox=box, layers=lays, source="pmtiles")
    assert a.attrs["coord_mode"] == "raw" and b.attrs["coord_mode"] == "pmtiles"

    def pair(p, q):
        """One-to-one pairs (same gene, within 0.03 µm); every unpaired molecule must sit at the box edge."""
        cats = pd.Index(p["gene"].astype(str).unique()).union(pd.Index(q["gene"].astype(str).unique()))
        gp = pd.Categorical(p["gene"].astype(str), categories=cats).codes
        gq = pd.Categorical(q["gene"].astype(str), categories=cats).codes
        i, j = M.nn_match(p["x"], p["y"], gp, q["x"], q["y"], gq, 0.03)
        for df, used in ((p, i), (q, j)):
            rest = np.setdiff1d(np.arange(len(df)), used)
            x, y = df["x"].to_numpy(float)[rest], df["y"].to_numpy(float)[rest]
            edge = np.minimum.reduce([np.abs(x - box[0]), np.abs(x - box[2]), np.abs(y - box[1]), np.abs(y - box[3])])
            # tile-op snaps a GeoJSON region to a 0.1 µm grid; PMTiles coordinates are quantized (<= 0.03 µm)
            assert (edge <= 0.15).all(), f"{len(rest)} unpaired molecules away from the box edge"
        return p.iloc[i].reset_index(drop=True), q.iloc[j].reset_index(drop=True)

    pa, pb = pair(a, b)
    assert len(pa) > 0.99 * max(len(a), len(b)) and (pa["count"].to_numpy() == pb["count"].to_numpy()).all()
    assert np.abs(pa[["x", "y"]].to_numpy(float) - pb[["x", "y"]].to_numpy(float)).max() <= 0.03
    for lid in lays:
        j = pd.concat([_masses(pa, lid).rename("a"), _masses(pb, lid).rename("b")], axis=1).fillna(0.0)
        assert ((j.a - j.b).abs() <= 1e-6 * j.max(axis=1).clip(lower=1e-12)).all(), lid
    one = M.load_decode(ds, lays[0], bbox=box)
    assert len(one) == len(a)                        # the fic molecule table: every molecule, unlabelled ones too
    po, pq = pair(one, b)
    j = pd.concat([_masses(po, lays[0]).rename("a"), _masses(pq, lays[0]).rename("b")], axis=1).fillna(0.0)
    assert ((j.a - j.b).abs() <= 1e-6 * j.max(axis=1).clip(lower=1e-12)).all()
    mid = ds.entry(lays[0])["id"]
    if ds.hex_results(mid, record=False) is not None and ds.hex_pmtiles(mid) is not None:
        h1 = M.load_hexes(ds, model=mid, bbox=box)
        h2 = M.load_hexes(ds, model=mid, bbox=box, source="pmtiles")
        d, i = cKDTree(h2[["x", "y"]].to_numpy(float)).query(h1[["x", "y"]].to_numpy(float))
        ok = d < 1.0
        # hexagons on the box edge come back clipped from the hex PMTiles, and a few elsewhere come back as shifted
        # fragment unions (dedup_hex_fragments): their centroid moves. The results table has the exact centres.
        mid_box = (h1["x"].between(box[0] + 20, box[2] - 20) & h1["y"].between(box[1] + 20, box[3] - 20)).to_numpy()
        assert mid_box.any() and ok[mid_box].mean() >= 0.9
        ks = [c for c in h1.columns if isinstance(c, int)]
        assert np.allclose(h1.loc[ok, ks].to_numpy(float), h2.iloc[i[ok]][ks].to_numpy(float), atol=1e-4)


def test_fic_cache_rebuilt_when_run_file_changes(tmp_path, monkeypatch):
    """A fic-route cache keeps the size/mtime of the Run directory files it was built from: a decode re-written in
    place (same decode_id and path) re-runs the extract instead of reusing it (review finding)."""
    src = tmp_path / "rep1.t12_f3_pixel"
    Path(f"{src}.bin").write_bytes(b"a")
    Path(f"{src}.index").write_bytes(b"i")
    runs = []

    def fake_run(cmd, *a, **kw):
        runs.append(cmd)
        out = cmd[-1]
        for e in (".tsv", ".index"):
            Path(f"{out}{e}").write_text("x\n")

    monkeypatch.setattr(tools, "run", fake_run)
    prefix = tmp_path / "fic.bin.t12-f3"
    cmd = lambda out: ["punkst", "tile-op", "--out", str(out)]   # noqa: E731
    assert M._cached_run(cmd, prefix, sources=[src]) and len(runs) == 1
    assert M._cached_run(cmd, prefix, sources=[src]) and len(runs) == 1          # same files: cache hit
    Path(f"{src}.bin").write_bytes(b"bb")                                         # re-decoded in place
    assert M._cached_run(cmd, prefix, sources=[src]) and len(runs) == 2
    assert M._cached_run(cmd, prefix) and len(runs) == 2                          # no sources: as before
