"""The hexagon file of a model: the Catalog's pmtiles.hex, else pmtiles.hex_coarse; never pmtiles.hex_fine.

Older CartoStore Catalogs list two hexagon files per model: hex_coarse (hexagons that do not overlap) and hex_fine
(hexagons that overlap); newer ones list hex. The rule is cartoagent-lite's (cartoagent_lite.datasets.hexagon_file);
these tests read the same table of Catalogs as lite's tests (lite/tests/fixtures/cartostore/toy-bucket/data/
toy-hexagons/catalog.yaml: one model for each way of listing the file). No network.
"""
import logging
import shutil
from pathlib import Path

import pytest
import yaml

from cartoagent import molecules as M, sections_io, tools
from cartoagent.commands import datasets as cmd
from cartoagent.dataset import hexagon_file, open_dataset
from cartoagent.errors import UserFixableError
from test_dataset import env, store  # noqa: F401  (fixtures)
from test_hexagons_once import _toy

TABLE = Path(__file__).resolve().parent.parent / "lite" / "tests" / "fixtures" / "cartostore" / "toy-bucket" / \
    "data" / "toy-hexagons" / "catalog.yaml"
EXPECTED = {"t12-f4": ("hex", "t12-f4.pmtiles"),             # hex only
            "t18-f5": ("hex_coarse", "t18-f5.pmtiles"),      # hex_coarse + hex_fine
            "t18-f6": ("hex", "t18-f6.pmtiles"),             # all three
            "t18-f7": (None, None),                          # hex_fine only
            "t18-f8": (None, None)}                          # none
FINE_ONLY = ("The only hexagon file of model t18-f7 in the Catalog (hex_fine) has hexagons that overlap, so it is not "
             "used.")


@pytest.fixture
def hexcat(env):  # noqa: F811
    """A local copy of the toy-hexagons Catalog; every file it names exists (empty)."""
    tools.configure()
    d = env / "toy-hexagons"
    d.mkdir()
    shutil.copyfile(TABLE, d / "catalog.yaml")
    cat = yaml.safe_load(TABLE.read_text())
    for f in cat["assets"]["factors"]:
        for name in f["pmtiles"].values():
            (d / name).write_bytes(b"")
    (d / "genes_all.pmtiles").write_bytes(b"")
    return d


def test_the_rule_is_lites(hexcat):
    cat = yaml.safe_load((hexcat / "catalog.yaml").read_text())
    assert {f["id"]: hexagon_file(f) for f in cat["assets"]["factors"]} == EXPECTED


def test_dataset_picks_the_file_by_the_rule(hexcat):
    ds = open_dataset(str(hexcat), model="t12-f4")
    for mid, (key, name) in EXPECTED.items():
        assert ds.hex_key(mid) == key, mid
        ref = ds.hex_pmtiles(mid)
        assert (ref.name if ref is not None else None) == name, mid
    assert ds.hex_stop("t18-f7") == FINE_ONLY
    assert [ds.hex_stop(m) for m in ("t12-f4", "t18-f5", "t18-f6", "t18-f8")] == [None] * 4
    # Tissue sections: only models with a usable hexagon file are offered
    assert sections_io._hex_models(ds) == ["t12-f4", "t18-f5", "t18-f6"]
    with pytest.raises(UserFixableError, match="hexagons that overlap, so it is not used"):
        sections_io.resolve(ds, "hex", "t18-f7")


def test_hex_fine_only_stops_with_one_sentence(hexcat):
    ds = open_dataset(str(hexcat), model="t18-f7")
    with pytest.raises(UserFixableError) as e:
        M.load_hexes(ds, model="t18-f7")
    assert str(e.value) == FINE_ONLY
    with pytest.raises(UserFixableError, match=r"^no hexagon PMTiles for t18-f8 in toy-hexagons/toy-hexagons$"):
        M.load_hexes(ds, model="t18-f8")


def test_hex_coarse_is_read_and_said_once(hexcat, caplog):
    _toy(hexcat / "t18-f5.pmtiles")
    _toy(hexcat / "t12-f4.pmtiles")
    ds = open_dataset(str(hexcat), model="t18-f5")
    with caplog.at_level(logging.INFO, logger="cartoagent"):
        a = M.load_hexes(ds, model="t18-f5")
        b = M.load_hexes(ds, model="t18-f5", bbox=(0, 0, 100, 100))
        c = M.load_hexes(ds, model="t12-f4")
    said = [r.getMessage() for r in caplog.records if "hex_coarse" in r.getMessage()]
    assert said == ["t18-f5: the Catalog lists no 'hex' file, so the hexagons come from its 'hex_coarse' file "
                    "(hexagons that do not overlap)"], said
    assert len(a) == 4 and len(b) >= 1 and len(c) == 4
    assert a.attrs["source"].endswith("t18-f5.pmtiles") and c.attrs["source"].endswith("t12-f4.pmtiles")


def test_datasets_show_names_each_hexagon_file(store, hexcat, run_json, capsys):  # noqa: F811
    code, p = run_json("datasets", "show", "toy-single")
    assert code == 0 and p["result"]["models"] == [
        {"id": "t12-f3", "hexagons": {"key": "hex", "file": "t12-f3.pmtiles"}, "hexagons_not_used": None},
        {"id": "seg", "hexagons": None, "hexagons_not_used": None}]
    rows = cmd._hexagon_files(str(hexcat / "catalog.yaml"))
    assert [r["id"] for r in rows] == list(EXPECTED)
    printed = capsys.readouterr()                 # echo writes to stderr while the earlier --json run's mode holds
    assert (printed.out + printed.err).splitlines()[-6:] == [
        "model   hexagons",
        "t12-f4  hex: t12-f4.pmtiles",
        "t18-f5  hex_coarse: t18-f5.pmtiles",
        "t18-f6  hex: t18-f6.pmtiles",
        "t18-f7  - (hex_fine only: overlapping hexagons, not used)",
        "t18-f8  -"]
