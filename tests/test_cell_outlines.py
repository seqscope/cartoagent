"""molecules: cell outlines read with cartoagent-lite's reader (no pmpoint), in the table form the callers expect.

A toy boundaries PMTiles (written with lite/tests/pmtiles_toy.py; no network, no outside program) holds a cell stored
as two pieces that do not touch (pmpoint export-polygon left such a cell out), a cell stored whole in two tiles, and
a cell without a cluster.
"""
import json
import math
import sys
from pathlib import Path

import pytest
import yaml

from cartoagent import molecules as M, tools
from cartoagent.dataset import open_dataset
from test_dataset import env  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lite" / "tests"))
import pmtiles_toy as toy  # noqa: E402
sys.path.pop(0)

Z, X0, Y0 = 18, 131072, 131071                      # the tile whose west edge is x = 0 and whose south edge is y = 0
TILE = 2 * math.pi * 6378137.0 / 2 ** Z             # 152.87 um
STEP = TILE / 4096                                  # one tile unit, 0.0373 um


def _sq(u, v, side):
    return [(u, v), (u + side, v), (u + side, v + side), (u, v + side)]


def _toy(path):
    """West tile: 'two' (a 2 x 2 unit piece and a 200 x 200 unit piece), 'edge' (also stored in the east tile, whole,
    one unit apart), 'none' (no topK). East tile: the copy of 'edge'."""
    west = [{"rings": [_sq(100, 100, 54), _sq(300, 100, 400)], "attrs": {"cell_id": "two", "topK": "3"}},
            {"rings": [_sq(4000, 2000, 200)], "attrs": {"cell_id": "edge", "topK": "1"}},
            {"rings": [_sq(1000, 3000, 300)], "attrs": {"cell_id": "none"}}]
    east = [{"rings": [_sq(4000 - 4096, 2001, 200)], "attrs": {"cell_id": "edge", "topK": "1"}}]
    toy.write_archive(str(path), {(Z, X0, Y0): toy.vector_tile([{"name": "cells", "features": west}]),
                                  (Z, X0 + 1, Y0): toy.vector_tile([{"name": "cells", "features": east}])},
                      metadata={"vector_layers": [{"id": "cells", "fields": {"cell_id": "String",
                                                                             "topK": "String"}}]})


@pytest.fixture
def cell_ds(env):  # noqa: F811
    tools.configure()
    d = env / "cellds"
    d.mkdir()
    (d / "genes_all.pmtiles").write_bytes(b"")
    _toy(d / "xr-boundaries.pmtiles")
    (d / "xr-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n" + "".join(f"{k}\t{k}\t0.1\t0.2\t0.3\n" for k in range(4)))
    cat = {"id": "cellds", "assets": {"sge": {"all": "genes_all.pmtiles"}, "factors": [
        {"id": "xr", "cells_id": "xr", "rgb": "xr-rgb.tsv", "pmtiles": {"boundaries": "xr-boundaries.pmtiles"}}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    return open_dataset(str(d)), d


def test_outline_table_has_every_piece(cell_ds):
    _, d = cell_ds
    t = M.read_cell_outlines(d / "xr-boundaries.pmtiles")
    assert list(t.columns) == ["X", "Y", "Vertices", "cell_id", "topK"]
    assert t["cell_id"].tolist() == ["two", "two", "edge", "none"], "two pieces of 'two', largest first; 'edge' once"
    big, small = (json.loads(v) for v in t["Vertices"][:2])
    assert len(big) == len(small) == 4 and big[0] != big[-1], "rings not closed, as pmpoint wrote them"
    assert t["topK"].tolist()[:3] == ["3", "3", "1"] and t["topK"].iloc[3] == ""
    assert tools.commands_run() == [], "no outside program reads cell outlines"


def test_load_boundaries_and_cache(cell_ds):
    ds, _ = cell_ds
    b = M.load_boundaries(ds, cell_model="xr")
    assert b["cell_id"].tolist() == ["two", "edge", "none"] and b["K"].tolist() == [3, 1, -1]
    assert b["area"].iloc[0] == pytest.approx((400 * STEP) ** 2, rel=1e-3), "a cell in pieces keeps its largest"
    (reg,) = M.regions()
    cache = M.cache_root() / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key
    assert (cache / "xr-outlines.tsv").is_file() and not (cache / "xr-boundaries.tsv").exists()
    t, fam, _ = M.polygon_labels(ds, "xr", reg)
    assert fam == "cell" and t["id"].tolist() == ["two", "two", "edge", "none"] and t["K"].tolist() == [3, 3, 1, -1]
    # a box on the small piece of 'two' only: the cell is found, with both pieces
    u0, v0 = 100 * STEP, TILE - 154 * STEP
    sub = M.load_boundaries(ds, cell_model="xr", bbox=(u0, v0, u0 + 1.5, v0 + 1.5))
    assert sub["cell_id"].tolist() == ["two"]


def test_old_pmpoint_cache_is_not_read(cell_ds):
    """A <model>-boundaries.tsv left by the pmpoint route is ignored: the outlines are read again."""
    ds, _ = cell_ds
    (reg,) = M.regions()
    cache = reg.dir(ds)
    (cache / "xr-boundaries.tsv").write_text("X\tY\tVertices\tcell_id\ttopK\n1\t1\t[[0,0],[2,0],[2,2]]\told\t0\n")
    assert M.load_boundaries(ds, cell_model="xr")["cell_id"].tolist() == ["two", "edge", "none"]
