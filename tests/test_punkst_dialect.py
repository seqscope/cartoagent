"""The PMTiles files punkst writes (cartloader --pmtiles-ficture2) give the tables the tippecanoe files give.

Hexagons: no lon / lat, but the place on the lattice (hex_q, hex_r), the pitch in the metadata
(polygon_source.parameters) and an unsigned 64-bit feature id, uint32(q) << 32 | uint32(r). Cells: a file whose tiles
do not list the same attributes (a cell without a cluster has no topK), which `punkst export-pmtiles` refuses. MLT
tiles (PMTiles tile type 6) are named and refused. Toy files (lite/tests/pmtiles_toy.py); no network, no outside
program.
"""
import math
import os

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import molecules as M, tools
from cartoagent.commands import draw as D
from cartoagent.dataset import open_dataset
from cartoagent.errors import ToolFailure, UserFixableError
from test_dataset import env  # noqa: F401
from test_hexagons_once import MID, STEP, TILE, X0, Y0, Z, _cache, _toy, toy

PITCH = 12.0
PLACES = [(11, 3), (3, 4), (4, 4), (-1, 8)]         # (q, r): cut by the tile edge; two touching, equal values; q < 0
REAL = "CARTOAGENT_TEST_PUNKST_CATALOG"            # a Catalog folder of the files punkst wrote (one real-file test)
MIXED = "command failed (exit 1): punkst export-pmtiles\nError in export-pmtiles: exportPMTiles: inconsistent MVT " \
        "schema column name 4 across PMTiles tiles"


def _lattice_meta(pitch=PITCH, scale=1.0, orientation="pointy"):
    return {"coord_scale": scale, "polygon_source": {"family": "hexgrid", "parameters": {
        "coord_scale_applied": scale, "hex_grid_dist_scaled": pitch * scale, "hex_orientation": orientation}}}


def _fid(q, r):
    return ((q & 0xFFFFFFFF) << 32) | (r & 0xFFFFFFFF)


def _piece(q, r, pitch, east=False):
    """A square of the hexagon's width around its centre, in the units of the west (or east) tile."""
    x, y = M.lattice_centre(q, r, pitch)
    u, v, h = round(x / STEP) - (4096 if east else 0), round((TILE - y) / STEP), round(pitch / 2 / STEP)
    return [[(max(u - h, 0), v - h), (u + h, v - h), (u + h, v + h), (max(u - h, 0), v + h)]] if east else \
        [[(u - h, v - h), (min(u + h, 4096), v - h), (min(u + h, 4096), v + h), (u - h, v + h)]]


def _punkst_toy(path, pitch=PITCH, meta=None, tile_type=1):
    """The hexagons of test_hexagons_once._toy as punkst writes them: hex_q, hex_r, no lon / lat, the feature id
    from q and r. The first hexagon reaches into the east tile (two pieces)."""
    cut = {"topK": 2, "topP": ("float", 0.6), "0": ("float", 0.4), "2": ("float", 0.6)}
    same = {"topK": 1, "topP": ("float", 1.0), "1": ("float", 1.0)}
    last = {"topK": 3, "topP": ("float", 0.75), "1": ("float", 0.25), "3": ("float", 0.75)}
    feats = [{"id": _fid(q, r), "attrs": dict(a, hex_q=q, hex_r=r), "rings": _piece(q, r, pitch)}
             for (q, r), a in zip(PLACES, (cut, same, same, last))]
    east = [dict(feats[0], rings=_piece(*PLACES[0], pitch, east=True))]
    fields = {k: "Number" for k in ("0", "1", "2", "3", "hex_q", "hex_r", "topK", "topP")}
    meta = dict(_lattice_meta(pitch) if meta is None else meta, vector_layers=[{"id": "hex", "fields": fields}])
    toy.write_archive(str(path), {(Z, X0, Y0): toy.vector_tile([{"name": "hex", "features": feats}]),
                                  (Z, X0 + 1, Y0): toy.vector_tile([{"name": "hex", "features": east}])},
                      metadata=meta, tile_type=tile_type, pack_tiles=tile_type == 1)
    return [M.lattice_centre(q, r, pitch) for q, r in PLACES]


@pytest.fixture
def hex_ds(env):  # noqa: F811
    """A local Catalog whose model t12-f4 has the punkst toy hexagon file. Returns (Dataset, centres, folder)."""
    tools.configure()
    d = env / "punksthex"
    d.mkdir()
    (d / "genes_all.pmtiles").write_bytes(b"")
    centres = _punkst_toy(d / f"{MID}.pmtiles")
    cat = {"id": "punksthex", "assets": {"sge": {"all": "genes_all.pmtiles"}, "factors": [
        {"id": MID, "decode_id": f"{MID}-pixel", "n_factors": 4, "pmtiles": {"hex": f"{MID}.pmtiles"}}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    return open_dataset(str(d)), centres, d


def test_lattice_centre_is_punksts_pointy_lattice():
    """HexGrid::axial_to_cart with size = pitch / sqrt(3): x = pitch (q + r / 2), y = pitch sqrt(3) / 2 r."""
    assert M.lattice_centre(0, 0, 12.0) == (0.0, 0.0)
    assert M.lattice_centre(1, 0, 12.0) == (12.0, 0.0), "neighbours in a row are one pitch apart"
    x, y = M.lattice_centre(-122, 392, 12.0)        # a hexagon of a real Catalog; its tippecanoe file: 888.0, 4073.7835
    assert x == pytest.approx(888.0, abs=1e-9) and y == pytest.approx(4073.7835, abs=1e-4)
    a, b = np.array(M.lattice_centre(3, 4, 7.5)), np.array(M.lattice_centre(3, 5, 7.5))
    assert np.hypot(*(a - b)) == pytest.approx(7.5), "and so are neighbours in two rows"


def test_hex_lattice_reads_the_metadata():
    assert M.hex_lattice(_lattice_meta()) == (12.0, 1.0)
    assert M.hex_lattice(_lattice_meta(scale=2.0)) == (12.0, 2.0), "the pitch is in micrometres, not tile units"
    assert M.hex_lattice(_lattice_meta(orientation="flat")) is None
    assert M.hex_lattice({}) is None and M.hex_lattice({"polygon_source": {"family": "polygon_table"}}) is None
    assert M.hex_lattice({"polygon_source": {"family": "hexgrid", "parameters": {"hex_orientation": "pointy"}}}) is None


def test_every_hexagon_once_at_its_lattice_centre(hex_ds):
    ds, centres, folder = hex_ds
    assert M.hexagon_centres(folder / f"{MID}.pmtiles") == "lattice"
    h = M.load_hexes(ds, model=MID)
    assert list(h.columns) == ["roi", "x", "y", "topK", "topP", 0, 1, 2, 3], "the columns of a tippecanoe file"
    assert len(h) == 4, "five stored pieces are four hexagons"
    assert np.allclose(h[["x", "y"]].to_numpy(), np.array(centres), rtol=0, atol=1e-9)
    assert h["topK"].tolist() == [2, 1, 1, 3] and str(h["topK"].dtype) == "int64"
    assert h[[0, 1, 2, 3]].to_numpy().tolist() == [[0.4, 0, 0.6, 0], [0, 1, 0, 0], [0, 1, 0, 0], [0, 0.25, 0, 0.75]]
    assert h["topP"].tolist() == [0.6, 1.0, 1.0, 0.75]
    assert h.attrs["route"] == "pmtiles" and h.attrs["reader"] == "lite"
    assert tools.commands_run() == [], "no outside program (not the pmpoint fallback)"
    (reg,) = M.regions()
    t = pd.read_csv(_cache(ds, reg, f"{MID}-hexagons.tsv"), sep="\t")
    ids = [int(v) for v in t["id"]]
    assert ids == [_fid(q, r) for q, r in PLACES] and ids[3] >= 2 ** 63, "the feature id is unsigned: no int64 wrap"
    pd.testing.assert_frame_equal(M.load_hexes(ds, model=MID), h)     # read again from the cached table


def test_both_kinds_of_file_give_the_same_table(hex_ds):
    """The same hexagons with the centre stored (lon, lat) and on the lattice: one table."""
    ds, centres, folder = hex_ds
    feats = [{"id": i, "rings": _piece(q, r, PITCH), "attrs": {"topK": 1, "topP": ("float", 1.0), "1": ("float", 1.0),
                                                              "lon": x, "lat": y}}
             for i, ((q, r), (x, y)) in enumerate(zip(PLACES, centres))]
    fields = {k: "Number" for k in ("0", "1", "2", "3", "lon", "lat", "topK", "topP")}
    stored = folder / "stored.pmtiles"
    toy.write_archive(str(stored), {(Z, X0, Y0): toy.vector_tile([{"name": "hex", "features": feats}])},
                      metadata={"vector_layers": [{"id": "hex", "fields": fields}]})
    assert M.hexagon_centres(stored) == "stored"
    a, b = M.read_hexagons(stored), M.read_hexagons(folder / f"{MID}.pmtiles")
    assert list(a.columns) == list(b.columns) == ["id", "x", "y", "topK", "topP", "0", "1", "2", "3"]
    assert np.allclose(a[["x", "y"]].to_numpy(), b[["x", "y"]].to_numpy(), rtol=0, atol=1e-9)
    assert [str(t) for t in a.dtypes[1:]] == [str(t) for t in b.dtypes[1:]]


def test_box_keeps_lattice_hexagons_by_centre(hex_ds):
    ds, centres, _ = hex_ds
    cx, cy = centres[0]                                       # centre 2.9 um west of the tile edge
    assert len(M.load_hexes(ds, model=MID, bbox=(TILE + 0.1, cy - 5, TILE + 40, cy + 5))) == 0, "only a piece"
    one = M.load_hexes(ds, model=MID, bbox=(cx - 1, cy - 1, cx + 1, cy + 1))
    assert len(one) == 1 and one["x"].iloc[0] == pytest.approx(cx, abs=1e-9) and one["topK"].iloc[0] == 2
    pair = M.load_hexes(ds, model=MID, bbox=(centres[1][0] - 1, cy - 200, centres[2][0] + 1, cy + 200))
    assert len(pair) == 2 and pair["x"].diff().iloc[1] == pytest.approx(PITCH, abs=1e-9)


def test_coord_scale_gives_micrometres(hex_ds):
    """Tile coordinates are micrometres times coord_scale: centres come back in micrometres, a box is in them."""
    ds, _, folder = hex_ds
    _punkst_toy(folder / f"{MID}.pmtiles", pitch=PITCH, meta=_lattice_meta(PITCH / 2, scale=2.0))
    h = M.read_hexagons(folder / f"{MID}.pmtiles")
    assert np.allclose(h[["x", "y"]].to_numpy(), [M.lattice_centre(q, r, PITCH / 2) for q, r in PLACES], atol=1e-9)
    x, y = M.lattice_centre(*PLACES[3], PITCH / 2)
    assert M.read_hexagons(folder / f"{MID}.pmtiles", box=(x - 1, y - 1, x + 1, y + 1))["topK"].tolist() == [3]


def test_lattice_without_a_pitch_is_read_the_old_way(hex_ds):
    ds, _, folder = hex_ds
    _punkst_toy(folder / f"{MID}.pmtiles", meta={})
    ref = folder / f"{MID}.pmtiles"
    assert M.hexagon_centres(ref) is None and not M.hexagons_have_centres(ref)


def test_mlt_tiles_are_named_and_refused(hex_ds, monkeypatch):
    ds, _, folder = hex_ds
    _punkst_toy(folder / f"{MID}.pmtiles", tile_type=6)
    monkeypatch.setattr(tools, "run", lambda *a, **k: pytest.fail("no outside program is tried on MLT tiles"))
    for read in (lambda: M.load_hexes(ds, model=MID), lambda: M.read_hexagons(folder / f"{MID}.pmtiles"),
                 lambda: M.read_cell_outlines(folder / f"{MID}.pmtiles")):
        with pytest.raises(UserFixableError, match=r"holds MLT tiles \(PMTiles tile type 6\).*MVT tiles only"):
            read()


def test_hex_radius_prefers_the_pitch_the_file_states(hex_ds):
    ds, _, folder = hex_ds
    assert D._hex_radius(MID, None, ds) == round(PITCH / math.sqrt(3) * 1.01, 3)
    _punkst_toy(folder / f"{MID}.pmtiles", pitch=10.0)
    assert D._hex_radius(MID, None, ds) == round(10.0 / math.sqrt(3) * 1.01, 3), "not the 12 of the model id"
    assert D._hex_radius(MID, 4, ds) == 4.0 and D._hex_radius(MID) == round(12 / math.sqrt(3) * 1.01, 3)
    _toy(folder / f"{MID}.pmtiles")                           # a tippecanoe file states no pitch: the model id
    assert D._hex_radius(MID, None, ds) == round(12 / math.sqrt(3) * 1.01, 3)
    (folder / f"{MID}.pmtiles").write_bytes(b"not a tile archive")
    assert D._hex_radius(MID, None, ds) == round(12 / math.sqrt(3) * 1.01, 3)


def test_the_pitch_of_a_file_is_read_once(hex_ds, monkeypatch):
    ds, _, folder = hex_ds
    M._stated_pitch.cache_clear()
    t, opened = M._tiles(), []
    monkeypatch.setattr(t, "open_archive", lambda src, _o=t.open_archive: opened.append(src) or _o(src))
    assert [M.hexagon_pitch(folder / f"{MID}.pmtiles") for _ in range(3)] == [PITCH] * 3 and len(opened) == 1
    assert M.hexagon_pitch(folder / "none.pmtiles") is None and M.hexagon_pitch(None) is None


def test_lattice_hexagon_without_a_top_factor_and_with_negative_places(hex_ds):
    """No topK attribute: topK -1, the value a tippecanoe file's reader gives. q, r < 0: the id keeps both halves."""
    ds, _, folder = hex_ds
    places = [(3, -4), (-5, -2)]
    feats = [{"id": _fid(q, r), "attrs": {"hex_q": q, "hex_r": r, "0": ("float", 0.5)},
              "rings": [[(100 + 50 * i, 100), (140 + 50 * i, 100), (140 + 50 * i, 140), (100 + 50 * i, 140)]]}
             for i, (q, r) in enumerate(places)]
    fields = {k: "Number" for k in ("0", "hex_q", "hex_r", "topK", "topP")}
    p = folder / "neg.pmtiles"
    toy.write_archive(str(p), {(Z, X0, Y0): toy.vector_tile([{"name": "hex", "features": feats}])},
                      metadata=dict(_lattice_meta(), vector_layers=[{"id": "hex", "fields": fields}]))
    h = M.read_hexagons(p)
    assert h["topK"].tolist() == [-1, -1] and h["topP"].isna().all() and h["0"].tolist() == [0.5, 0.5]
    assert [int(v) for v in h["id"]] == [_fid(q, r) for q, r in places] and str(h["id"].dtype) == "uint64"
    assert np.allclose(h[["x", "y"]].to_numpy(), [M.lattice_centre(q, r, PITCH) for q, r in places], atol=1e-9)


# ---------------------------------------------------------------- cells: tiles that do not list the same attributes

def _cells_toy(path):
    """Three cells as points. 'b' has no cluster: no topK attribute at all; the per-factor columns are sparse."""
    def cell(cid, x, y, **attrs):
        return {"type": 1, "close": False, "rings": [[(round(x / STEP), round((TILE - y) / STEP))]],
                "attrs": dict(attrs, cell_id=cid)}
    west = [cell("a", 10.0, 20.0, topK=2, **{"2": ("float", 1.0)}), cell("b", 30.0, 40.0),
            cell("c", 50.0, 60.0, topK=0, **{"0": ("float", 0.7), "1": ("float", 0.3)})]
    fields = {"cell_id": "String", "topK": "Mixed", "0": "Number", "1": "Number", "2": "Number"}
    toy.write_archive(str(path), {(Z, X0, Y0): toy.vector_tile([{"name": "cells", "features": west}])},
                      metadata={"vector_layers": [{"id": "cells", "fields": fields}]})


@pytest.fixture
def cells_ds(env, monkeypatch):  # noqa: F811
    """A local Catalog with a cells file that punkst cannot export. Returns (Dataset, the punkst commands tried)."""
    tools.configure()
    d = env / "cellsds"
    d.mkdir()
    (d / "genes_all.pmtiles").write_bytes(b"")
    _cells_toy(d / "xr-cells.pmtiles")
    (d / "xr-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n"
                                  + "".join(f"{k}\t{k}\t0.1\t0.2\t0.3\n" for k in range(3)))
    cat = {"id": "cellsds", "assets": {"sge": {"all": "genes_all.pmtiles"}, "factors": [
        {"id": "xr", "cells_id": "xr", "rgb": "xr-rgb.tsv", "pmtiles": {"cells": "xr-cells.pmtiles"}}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    tried = []

    def fake_run(cmd, **kw):
        tried.append([str(c) for c in cmd])
        raise ToolFailure(MIXED)

    monkeypatch.setattr(tools, "run", fake_run)
    monkeypatch.setattr(M, "_PUNKST_REFUSED", set())
    return open_dataset(str(d)), tried


def test_cells_punkst_cannot_export_are_read_with_lite(cells_ds, caplog):
    ds, tried = cells_ds
    with caplog.at_level("WARNING"):
        c = M.load_cells(ds, cell_model="xr", source="pmtiles")
    assert len(tried) == 1 and tried[0][:2] == ["punkst", "export-pmtiles"], "punkst first"
    assert "punkst export-pmtiles cannot export it" in caplog.text
    assert list(c.columns) == ["roi", "cell_id", "x", "y", "K", "name"]
    assert c["cell_id"].tolist() == ["a", "b", "c"] and c["K"].tolist() == [2, -1, 0], "no topK: no cluster, K -1"
    assert str(c["K"].dtype) == "int64" and c["name"].tolist() == ["2", "NA", "0"]
    assert np.allclose(c[["x", "y"]].to_numpy(), [[10, 20], [30, 40], [50, 60]], atol=STEP)
    (reg,) = M.regions()
    cached = _cache(ds, reg, "xr-cells.lite.tsv")
    assert cached.exists() and pd.read_csv(cached, sep="\t")["topK"].isna().tolist() == [False, True, False]
    pd.testing.assert_frame_equal(M.load_cells(ds, cell_model="xr", source="pmtiles"), c)
    assert len(tried) == 1, "the cached table is used before punkst is tried again"


def test_cells_in_a_box_and_as_labels_of_molecules(cells_ds):
    ds, _ = cells_ds
    box = M.load_cells(ds, cell_model="xr", bbox=(5, 15, 35, 45), source="pmtiles")
    assert box["cell_id"].tolist() == ["a", "b"] and box["K"].tolist() == [2, -1]
    (reg,) = M.regions(None, (5, 15, 35, 45))
    lab, src = M._cell_label_table(ds, M.laymod.resolve(ds, "xr-cell"), reg, False)
    assert src.endswith("xr-cells.pmtiles")
    got = dict(zip(lab["cell_id"], lab["K"]))
    assert got["a"] == 2 and got["c"] == 0 and np.isnan(got["b"]), "all three lie within the 60 um margin"


def test_another_punkst_failure_is_not_hidden(cells_ds, monkeypatch):
    ds, _ = cells_ds

    def other(cmd, **kw):
        raise ToolFailure("command failed (exit 1): punkst export-pmtiles\nError: cannot open the file")

    monkeypatch.setattr(tools, "run", other)
    with pytest.raises(ToolFailure, match="cannot open the file"):
        M.load_cells(ds, cell_model="xr", source="pmtiles")


def test_punkst_is_tried_once_per_file_not_once_per_region(cells_ds, caplog):
    ds, tried = cells_ds
    with caplog.at_level("WARNING"):
        a = M.load_cells(ds, cell_model="xr", bbox=(5, 15, 35, 45), source="pmtiles")
        b = M.load_cells(ds, cell_model="xr", bbox=(25, 35, 55, 65), source="pmtiles")
        c = M.load_cells(ds, cell_model="xr", bbox=(25, 35, 55, 65), source="pmtiles", refresh=True)
    assert a["cell_id"].tolist() == ["a", "b"] and b["cell_id"].tolist() == c["cell_id"].tolist() == ["b", "c"]
    assert len(tried) == 1 and caplog.text.count("punkst export-pmtiles cannot export it") == 1


def test_a_refresh_punkst_can_export_drops_the_lite_table(cells_ds, monkeypatch):
    """The file was written again and punkst reads it now: the table cartoagent-lite read before is not read in
    place of the new export afterwards."""
    ds, _ = cells_ds
    assert M.load_cells(ds, cell_model="xr", source="pmtiles")["K"].tolist() == [2, -1, 0]
    (reg,) = M.regions()
    assert _cache(ds, reg, "xr-cells.lite.tsv").exists()

    def good(cmd, **kw):
        out = [str(a) for a in cmd]
        prefix = out[out.index("--out") + 1]
        with open(prefix + ".tsv", "w") as fh:
            fh.write("#x\ty\tcell_id\ttopK\n10\t20\ta\t1\n30\t40\tb\t1\n50\t60\tc\t1\n")
        open(prefix + ".index", "w").close()

    monkeypatch.setattr(tools, "run", good)
    monkeypatch.setattr(M, "_PUNKST_REFUSED", set())            # a later process
    assert M.load_cells(ds, cell_model="xr", source="pmtiles", refresh=True)["K"].tolist() == [1, 1, 1]
    assert not _cache(ds, reg, "xr-cells.lite.tsv").exists()
    assert M.load_cells(ds, cell_model="xr", source="pmtiles")["K"].tolist() == [1, 1, 1]


@pytest.mark.skipif(not os.path.isdir(os.environ.get(REAL, "")), reason=f"set {REAL} to a Catalog folder punkst wrote")
def test_real_cells_file_punkst_refuses(env, caplog, monkeypatch):  # noqa: F811
    """A real Catalog of 2026-12 (cells files whose tiles do not list the same attributes): the punkst installed
    still refuses the file with the words export_cells looks for, once, and the cells are read all the same."""
    if tools.find_binary("punkst") is None:
        pytest.skip("punkst not installed")
    tools.configure()
    monkeypatch.setattr(M, "_PUNKST_REFUSED", set())
    ds = open_dataset(os.environ[REAL])
    cid = ds.cell_entry(os.environ.get(f"{REAL}_CELLS"))["id"]
    x0, y0, x1, y1 = ds.bbox()
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    with caplog.at_level("WARNING"):
        got = [M.load_cells(ds, cell_model=cid, bbox=(cx + d - 100, cy - 100, cx + d + 100, cy + 100),
                            source="pmtiles") for d in (0, 150)]
    assert caplog.text.count("punkst export-pmtiles cannot export it") == 1, "refused, and tried for one region only"
    for c in got:
        assert len(c) and c["cell_id"].is_unique and str(c["K"].dtype) == "int64" and (c["K"] >= -1).all()
        assert c["x"].between(c["x"].min(), c["x"].min() + 200.001).all()
