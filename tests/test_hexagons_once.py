"""molecules.load_hexes on the pmtiles Route: every hexagon once, at the centre the file stores for it.

A toy hexagon PMTiles (written with lite/tests/pmtiles_toy.py; no network, no outside program) holds a hexagon cut
by a tile edge (two pieces, one feature id), two touching hexagons with the same attribute values, and one more.
The route before 2026-11-30 (pmpoint export-polygon, pieces united by equal attribute values) gave the two touching
hexagons as one row half a pitch off the lattice, and the cut hexagon at the centroid of its drawn pieces.
"""
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import dataset as D, molecules as M, tools
from cartoagent.dataset import open_dataset
from cartoagent.errors import ToolFailure
from test_dataset import env  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lite" / "tests"))
import pmtiles_toy as toy  # noqa: E402
sys.path.pop(0)

Z, X0, Y0 = 18, 131072, 131071                      # the tile whose west edge is x = 0 and whose south edge is y = 0
TILE = 2 * math.pi * 6378137.0 / 2 ** Z             # 152.87 um
STEP = TILE / 4096                                  # one tile unit, 0.0373 um
MID = "t12-f4"


def _um(u, v):
    """Tile units of the west tile -> micrometres."""
    return u * STEP, TILE - v * STEP


def _square(u0, v0, u1, v1):
    return [[(u0, v0), (u1, v0), (u1, v1), (u0, v1)]]


def _attrs(centre_uv, top, posts, centres=True):
    a = {"topK": top, "topP": ("float", max(posts.values()))}
    a.update({str(k): ("float", p) for k, p in posts.items()})
    if centres:
        x, y = _um(*centre_uv)
        a.update(lon=x, lat=y)
    return a


def _toy(path, centres=True):
    """West tile: the west piece of the cut hexagon (id 5), two touching hexagons with equal values (ids 6, 7) and
    one more (id 8). East tile: the east piece of the cut hexagon. Returns the centres in file order."""
    cut = _attrs((4000, 2000), 2, {0: 0.4, 2: 0.6}, centres)
    same = {"topK": 1, "topP": ("float", 1.0), "1": ("float", 1.0)}
    c6, c7, c8 = (1160, 1160), (1480, 1160), (2160, 3160)
    west = [{"id": 5, "attrs": cut, "rings": _square(3840, 1840, 4096, 2160)},
            {"id": 6, "attrs": dict(same, **(dict(zip(("lon", "lat"), _um(*c6))) if centres else {})),
             "rings": _square(1000, 1000, 1320, 1320)},
            {"id": 7, "attrs": dict(same, **(dict(zip(("lon", "lat"), _um(*c7))) if centres else {})),
             "rings": _square(1320, 1000, 1640, 1320)},
            {"id": 8, "attrs": _attrs(c8, 3, {1: 0.25, 3: 0.75}, centres), "rings": _square(2000, 3000, 2320, 3320)}]
    east = [{"id": 5, "attrs": cut, "rings": _square(0, 1840, 64, 2160)}]
    fields = {k: "Number" for k in ("0", "1", "2", "3", "topK", "topP") + (("lon", "lat") if centres else ())}
    toy.write_archive(str(path), {(Z, X0, Y0): toy.vector_tile([{"name": "hex", "features": west}]),
                                  (Z, X0 + 1, Y0): toy.vector_tile([{"name": "hex", "features": east}])},
                      metadata={"vector_layers": [{"id": "hex", "fields": fields}]})
    return [_um(4000, 2000), _um(*c6), _um(*c7), _um(*c8)]


@pytest.fixture
def hex_ds(env):  # noqa: F811
    """A local Catalog whose model t12-f4 has the toy hexagon PMTiles. Returns (Dataset, centres, folder)."""
    tools.configure()
    d = env / "hexds"
    d.mkdir()
    (d / "genes_all.pmtiles").write_bytes(b"")
    centres = _toy(d / f"{MID}.pmtiles")
    cat = {"id": "hexds", "assets": {"sge": {"all": "genes_all.pmtiles"}, "factors": [
        {"id": MID, "decode_id": f"{MID}-pixel", "n_factors": 4, "pmtiles": {"hex": f"{MID}.pmtiles"}}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    return open_dataset(str(d)), centres, d


def _cache(ds, reg, name):
    return D.paths.cache_dir() / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key / name


def test_every_hexagon_once_at_its_stored_centre(hex_ds):
    ds, centres, _ = hex_ds
    h = M.load_hexes(ds, model=MID)
    assert list(h.columns) == ["roi", "x", "y", "topK", "topP", 0, 1, 2, 3]
    assert len(h) == 4, "five stored pieces are four hexagons; the two with equal values stay two rows"
    # rows in the order of first appearance in the file; centres exactly the stored ones (not a centroid of pieces)
    assert np.allclose(h[["x", "y"]].to_numpy(), np.array(centres), rtol=0, atol=1e-9)
    assert h["topK"].tolist() == [2, 1, 1, 3] and str(h["topK"].dtype) == "int64"
    assert all(str(h[c].dtype) == "float64" for c in ("x", "y", "topP", 0, 1, 2, 3))
    # posteriors with six decimals (stored as 4-byte floats), 0 where the file stores none
    assert h[[0, 1, 2, 3]].to_numpy().tolist() == [[0.4, 0, 0.6, 0], [0, 1, 0, 0], [0, 1, 0, 0], [0, 0.25, 0, 0.75]]
    assert h["topP"].tolist() == [0.6, 1.0, 1.0, 0.75]
    assert h.attrs["route"] == "pmtiles" and h.attrs["reader"] == "lite" and h.attrs["model"] == MID
    assert h.attrs["source"].endswith(f"{MID}.pmtiles") and (h["roi"] == "all").all()
    assert tools.commands_run() == [], "no outside program reads hexagons"


def test_box_keeps_hexagons_by_centre(hex_ds):
    ds, centres, _ = hex_ds
    (cx, cy) = centres[0]                                     # the cut hexagon: centre 3.6 um west of the tile edge
    east = M.load_hexes(ds, model=MID, bbox=(TILE + 0.1, cy - 5, TILE + 40, cy + 5))
    assert len(east) == 0, "only a piece lies in this box, not the centre"
    one = M.load_hexes(ds, model=MID, bbox=(cx - 1, cy - 1, cx + 1, cy + 1))
    assert len(one) == 1 and one["x"].iloc[0] == pytest.approx(cx, abs=1e-9) and one["topK"].iloc[0] == 2
    pair = M.load_hexes(ds, model=MID, bbox=(centres[1][0] - 1, cy - 200, centres[2][0] + 1, cy + 200))
    assert len(pair) == 2 and pair["topK"].tolist() == [1, 1]
    assert pair["x"].diff().iloc[1] == pytest.approx(320 * STEP, abs=1e-9), "one pitch apart, not one row between"


def test_cache_is_the_new_table_and_an_older_cache_is_not_reused(hex_ds):
    ds, centres, folder = hex_ds
    (reg,) = M.regions()
    old = _cache(ds, reg, f"{MID}-hex.tsv")                   # the table of pieces the pmpoint route kept
    old.parent.mkdir(parents=True)
    old.write_text("X\tY\tVertices\ttopK\ttopP\t0\n9.000\t9.000\t[[8,8],[10,8],[10,10],[8,10]]\t0\t1.000000\t1.000000\n")
    h = M.load_hexes(ds, model=MID)
    assert len(h) == 4 and not (h["x"] == 9.0).any(), "the older cache file is not read"
    new = _cache(ds, reg, f"{MID}-hexagons.tsv")
    t = pd.read_csv(new, sep="\t")
    assert list(t.columns) == ["id", "x", "y", "topK", "topP", "0", "1", "2", "3"] and t["id"].tolist() == [5, 6, 7, 8]
    (folder / f"{MID}.pmtiles").write_bytes(b"not a tile archive")   # the cached table serves the next read
    again = M.load_hexes(ds, model=MID)
    pd.testing.assert_frame_equal(again, h)
    with pytest.raises(ToolFailure, match="reading the hexagons failed"):
        M.load_hexes(ds, model=MID, refresh=True)


def test_empty_box_gives_an_empty_table(hex_ds):
    ds, _, _ = hex_ds
    h = M.load_hexes(ds, model=MID, bbox=(5000, 5000, 5100, 5100))
    assert len(h) == 0 and list(h.columns) == ["roi", "x", "y", "topK", "topP", 0, 1, 2, 3]


def test_dry_run_reads_nothing_and_lists_the_read(hex_ds, capsys):
    ds, _, _ = hex_ds
    tools.configure(dry_run=True)
    try:
        h = M.load_hexes(ds, model=MID)
        (line,) = tools.commands_run()
    finally:
        tools.configure()
    assert len(h) == 0 and list(h.columns) == ["roi", "x", "y", "topK", "topP", 0, 1, 2, 3]
    assert line.startswith("# read the hexagons of ") and "export-polygon" not in line
    assert line in capsys.readouterr().err
    (reg,) = M.regions()
    assert not _cache(ds, reg, f"{MID}-hexagons.tsv").exists()


def test_a_file_without_centres_is_read_with_pmpoint_and_says_so(hex_ds, monkeypatch, caplog):
    """No lon / lat attribute: the old route (pmpoint, pieces united by equal values), with a warning."""
    ds, _, folder = hex_ds
    _toy(folder / f"{MID}.pmtiles", centres=False)
    ran = []

    def fake_run(cmd, **kw):
        ran.append([str(c) for c in cmd])
        out = cmd[cmd.index("--out-tsv") + 1]
        Path(out).write_text("X\tY\tVertices\t0\t1\ttopK\ttopP\n"
                             "5.000\t5.000\t[[0,0],[10,0],[10,10],[0,10]]\tNA\t1.000000\t1\t1.000000\n"
                             "15.000\t5.000\t[[10,0],[20,0],[20,10],[10,10]]\tNA\t1.000000\t1\t1.000000\n")

    monkeypatch.setattr(tools, "run", fake_run)
    with caplog.at_level("WARNING"):
        h = M.load_hexes(ds, model=MID)
    assert ran and ran[0][:2] == ["pmpoint", "export-polygon"]
    assert "no lon / lat attribute" in caplog.text and "may count twice" in caplog.text
    assert h.attrs["reader"] == "pmpoint"
    assert len(h) == 1 and h["x"].iloc[0] == pytest.approx(10.0), "the old merge: two touching equal hexagons, one row"
    (reg,) = M.regions()
    assert _cache(ds, reg, f"{MID}-hex.tsv").exists() and not _cache(ds, reg, f"{MID}-hexagons.tsv").exists()


def test_from_hex_outlines_touching_equal_hexagons(hex_ds):
    """What refused before: with every hexagon at its stored centre the centres are one lattice."""
    from cartoagent import hexgrid
    ds, centres, _ = hex_ds
    h = M.load_hexes(ds, model=MID)
    d = np.hypot(*(h[["x", "y"]].to_numpy()[1] - h[["x", "y"]].to_numpy()[2]))
    assert d == pytest.approx(320 * STEP, abs=1e-9)
    assert hexgrid.sample_pitch(h[["x", "y"]].to_numpy()[1:3]) == pytest.approx(320 * STEP, abs=1e-6)
