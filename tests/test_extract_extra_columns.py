"""`extract --extra-columns` / load_molecules(extra_columns=...): further columns of the platform's molecule table
(e.g. overlaps_nucleus, nucleus_distance of a Xenium Run directory's <s>.tiled.tsv) kept in the molecule table.

Synthetic data only: the Run directory tests/data/run (helpers/run.py) with its tiled table rewritten to carry the
two columns, and a tiny local Catalog whose genes_all export is pre-placed in the cache. No tool runs.
"""

import json

import pandas as pd
import pytest

from helpers import run as RUN
from cartoagent import molecules as M, tools
from cartoagent.errors import UserFixableError

EXTRA = ["overlaps_nucleus", "nucleus_distance"]
TILED = ("#X\tY\tgene\tcount\tcell_id\toverlaps_nucleus\tnucleus_distance\n"
         "1.0\t2.0\tNPHS1\t1\tc1\t1\t0.0\n"
         "50.0\t20.0\tUMOD\t1\tUNASSIGNED\t0\t3.256789\n"
         "90.0\t40.0\tUMOD\t2\tc2\t0\t12.5\n")
# the fic route's merged table: punkst tile-op --annotate-pts keeps every column of the tiled table, then the labels
MERGED = ("#X\tY\tgene\tcount\tcell_id\toverlaps_nucleus\tnucleus_distance\tt12-f3-pixel_K1\tt12-f3-pixel_P1"
          "\tt12-f3-pixel_K2\tt12-f3-pixel_P2\tt12-f3-pixel_K3\tt12-f3-pixel_P3\n"
          "1.0\t2.0\tNPHS1\t1\tc1\t1\t0.0\t0\t0.9\t1\t0.1\t2\t0\n"
          "50.0\t20.0\tUMOD\t1\tUNASSIGNED\t0\t3.256789\t1\t0.6\t2\t0.4\t-1\t0\n"
          "90.0\t40.0\tUMOD\t2\tc2\t0\t12.5\t2\t1.0\t0\t0\t1\t0\n")


@pytest.fixture
def run_root(tmp_path, monkeypatch):
    """A private copy of the synthetic Run directory, offline, own cache; its tiled table carries the two columns."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    root = RUN.copy_run(tmp_path)
    (root / "fic" / "samples" / "rep1" / "rep1.tiled.tsv").write_text(TILED)
    return root


@pytest.fixture
def run_ds(run_root):
    from cartoagent.dataset import open_dataset
    return open_dataset(str(run_root))


def _seed_merged(ds):
    """The whole Sample's merged fic table in the cache, stamped as built from the run files."""
    (reg,) = M.regions()
    d = reg.dir(ds)
    (d / "fic.t12-f3-pixel.tsv").write_text(MERGED)
    (d / "fic.t12-f3-pixel.index").write_bytes(b"")
    RUN.stamp_fic_caches(d, ds)
    return d


def _no_tools(monkeypatch):
    def fail(cmd, *a, **kw):
        raise AssertionError(f"no tool should run: {cmd}")
    monkeypatch.setattr(tools, "run", fail)


def test_fic_route_keeps_extra_columns(run_ds, monkeypatch):
    """The tiled table itself (no decode Layer) and the merged table (a decode Layer) both give the columns, after
    the layer columns, as read; without extra_columns the table is as before."""
    ds = run_ds
    _seed_merged(ds)
    _no_tools(monkeypatch)
    plain = M.load_molecules(ds, layers=[])
    assert list(plain.columns) == M.BASE_COLS + ["roi"] and "extra_columns" not in plain.attrs
    df = M.load_molecules(ds, layers=[], extra_columns="overlaps_nucleus, nucleus_distance")
    assert list(df.columns) == M.BASE_COLS + ["roi"] + EXTRA and df.attrs["extra_columns"] == EXTRA
    assert df["overlaps_nucleus"].tolist() == [1, 0, 0] and df["nucleus_distance"].tolist() == [0.0, 3.256789, 12.5]
    lab = M.load_molecules(ds, layers="t12-f3", extra_columns=EXTRA)
    assert df.attrs["route"] == lab.attrs["route"] == "fic"
    assert list(lab.columns) == (M.BASE_COLS + ["roi"] + [f"t12-f3_{a}{i}" for i in (1, 2, 3) for a in "KP"]
                                 + EXTRA)
    assert lab["t12-f3_K1"].tolist() == [0, 1, 2] and lab["overlaps_nucleus"].tolist() == [1, 0, 0]
    # one cached extract serves any choice of extra columns: it holds every column of its source
    one = M.load_molecules(ds, layers="t12-f3", extra_columns=["nucleus_distance"])
    assert list(one.columns)[-1] == "nucleus_distance"
    pd.testing.assert_frame_equal(one.drop(columns="nucleus_distance"),
                                  M.load_molecules(ds, layers="t12-f3"), check_like=False)


def test_unknown_and_reserved_columns_exit_4(run_ds, monkeypatch):
    ds = run_ds
    _seed_merged(ds)
    _no_tools(monkeypatch)
    with pytest.raises(UserFixableError, match=r"no column cell_area .*keep: overlaps_nucleus, nucleus_distance"):
        M.load_molecules(ds, layers="t12-f3", extra_columns="overlaps_nucleus,cell_area")
    with pytest.raises(UserFixableError, match="already"):
        M.load_molecules(ds, layers=[], extra_columns="gene")
    with pytest.raises(UserFixableError, match="decode labels"):
        M.load_molecules(ds, layers=[], extra_columns="t12-f3-pixel_K1")
    assert M.parse_extra_columns(" , ") is None and M.parse_extra_columns("a,a,b") == ["a", "b"]


def test_pmtiles_route_says_the_export_lacks_the_column(tmp_path, monkeypatch):
    """On the pmtiles route the molecule table is the genes PMTiles export: a column it does not carry exits 4
    saying so and naming the columns it has; a column it carries is kept."""
    from cartoagent.dataset import open_dataset
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    tools.configure()
    d = tmp_path / "cat"
    d.mkdir()
    (d / "genes_all.pmtiles").write_bytes(b"")
    (d / "catalog.yaml").write_text("id: synth\nassets:\n  sge:\n    all: genes_all.pmtiles\n  factors:\n"
                                    "  - id: t12-f4\n    decode_id: t12-f4-pixel\n")
    ds = open_dataset(str(d), model="t12-f4")
    box = (0, 0, 100, 100)
    (reg,) = M.regions(bbox=box)
    r = reg.dir(ds)
    (r / "genes_all.tsv").write_text("#X\tY\tfeature\tcount\tcell_id\toverlaps_nucleus\n"
                                     "1\t2\tA\t1\tc1\t1\n3\t4\tB\t1\tc2\t0\n")
    (r / "genes_all.index").write_bytes(b"")
    _no_tools(monkeypatch)
    df = M.load_molecules(ds, bbox=box, layers=[], extra_columns="overlaps_nucleus", source="pmtiles")
    assert df["overlaps_nucleus"].tolist() == [1, 0] and df.attrs["route"] == "pmtiles"
    with pytest.raises(UserFixableError) as e:
        M.load_molecules(ds, bbox=box, layers=[], extra_columns="nucleus_distance", source="pmtiles")
    msg = str(e.value)
    assert "nucleus_distance" in msg and "pmtiles route" in msg and "keep: overlaps_nucleus" in msg
    assert "genes PMTiles" in msg and "--source fic" in msg


def test_extract_command_writes_and_records_extra_columns(run_root, run_json, tmp_path, monkeypatch):
    """`extract --extra-columns`: the columns are written after the layer columns and recorded in the provenance;
    without the option the outputs and the provenance params are as before."""
    from cartoagent.dataset import open_dataset
    _seed_merged(open_dataset(str(run_root)))
    _no_tools(monkeypatch)
    base = ["extract", "-d", str(run_root), "-l", "t12-f3"]
    code, res = run_json(*base, "--out", str(tmp_path / "out" / "a"))
    assert code == 0 and "extra_columns" not in res["result"]
    code, res = run_json(*base, "--extra-columns", "overlaps_nucleus,nucleus_distance",
                         "--out", str(tmp_path / "out" / "b"))
    assert code == 0 and res["result"]["extra_columns"] == EXTRA
    a = (tmp_path / "out" / "a.molecules.tsv").read_text().splitlines()
    b = (tmp_path / "out" / "b.molecules.tsv").read_text().splitlines()
    assert b[0].split("\t")[-2:] == EXTRA and b[0].split("\t")[:-2] == a[0].split("\t")
    assert [ln.split("\t")[-2:] for ln in b[1:]] == [["1", "0"], ["0", "3.25679"], ["0", "12.5"]]
    assert [ln.rsplit("\t", 2)[0] for ln in b[1:]] == a[1:]
    pa = json.loads((tmp_path / "out" / "a.extract.provenance.json").read_text())
    pb = json.loads((tmp_path / "out" / "b.extract.provenance.json").read_text())
    assert "extra_columns" not in pa["params"] and pb["params"]["extra_columns"] == EXTRA
    code, res = run_json(*base, "--extra-columns", "nope", "--out", str(tmp_path / "out" / "c"))
    assert code == 4 and "no column nope" in res["message"] and "overlaps_nucleus, nucleus_distance" in res["message"]
