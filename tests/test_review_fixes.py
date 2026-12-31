"""Regression tests for review findings (offline, synthetic Catalogs; see test_dataset for the helpers)."""

import http.client
import io
import os
import threading
import time
import urllib.error
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from cartoagent import cli, compare as C, dataset as D, layers as L, molecules as M, summaries as S, tools
from cartoagent.dataset import open_dataset
from cartoagent.errors import AmbiguousError, UserFixableError
from test_dataset import (_fake_bucket, _runbook, _skip_network, _tsv, env, make_index, make_multi,  # noqa: F401
                          make_single, store)

BOX = (900, 4000, 1000, 4100)


# ---------------------------------------------------------------- a Catalog with two cell models

@pytest.fixture
def cells_cat(env):
    """Local Catalog: LDA t12-f4 (hex PMTiles), cell models cl (cartloader-like: cells PMTiles without labels,
    labelled boundaries) and xr. Extracts for BOX are pre-placed in the cache, so no tool runs."""
    tools.configure()
    d = env / "cells"
    d.mkdir()
    for f in ("genes_all.pmtiles", "t12-f4.pmtiles", "cl-cells.pmtiles", "cl-boundaries.pmtiles",
              "xr-cells.pmtiles", "xr-boundaries.pmtiles"):
        (d / f).write_bytes(b"")
    for m in ("cl", "xr"):
        _tsv(d / f"{m}-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[k, k, 0.1, 0.2, 0.3] for k in range(3)])
    cat = {"id": "cells", "assets": {"sge": {"all": "genes_all.pmtiles"}, "factors": [
        {"id": "t12-f4", "decode_id": "t12-f4-pixel", "pmtiles": {"hex": "t12-f4.pmtiles"}},
        {"id": "cl", "cells_id": "cl", "rgb": "cl-rgb.tsv",
         "pmtiles": {"cells": "cl-cells.pmtiles", "boundaries": "cl-boundaries.pmtiles"}},
        {"id": "xr", "cells_id": "xr", "rgb": "xr-rgb.tsv",
         "pmtiles": {"cells": "xr-cells.pmtiles", "boundaries": "xr-boundaries.pmtiles"}}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    ds = open_dataset(str(d))
    (reg,) = M.regions(bbox=BOX)
    rdir = D.paths.cache_dir() / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key
    rdir.mkdir(parents=True)
    (rdir / "genes_all.tsv").write_text("#x\ty\tgene\tcount\tcell_id\tt12-f4-pixel_K1\tt12-f4-pixel_P1\n"
                                        "910\t4010\tA\t1\tc1\t0\t1\n950\t4050\tB\t2\tc2\t1\t1\n"
                                        "990\t4090\tA\t1\tUNASSIGNED\t2\t1\n")
    unlabelled = "#x\ty\tcell_id\ttopK\n910\t4010\tc1\t\n950\t4050\tc2\tNA\n"
    (rdir / "cl-cells.box60.tsv").write_text(unlabelled)
    (rdir / "cl-cells.tsv").write_text(unlabelled)
    (rdir / "cl-outlines.tsv").write_text(
        "X\tY\tVertices\tcell_id\ttopK\n910\t4010\t[[905,4005],[915,4005],[915,4015],[905,4015]]\tc1\t2\n"
        "950\t4050\t[[945,4045],[955,4045],[955,4055],[945,4055]]\tc2\tNA\n")
    for name in ("genes_all", "cl-cells.box60", "cl-cells"):
        (rdir / f"{name}.index").write_bytes(b"")
    return ds, rdir


def test_cell_labels_fall_back_to_boundaries(cells_cat, caplog):
    """cartloader cells PMTiles carry an empty topK: the '-cell' layer and load_cells use the boundaries labels."""
    ds, _ = cells_cat
    df = M.load_molecules(ds, bbox=BOX, layers="cl-cell")
    assert df["cl-cell_K1"].tolist() == [2, -1, -1]
    (j,) = [j for j in df.attrs["joins"] if j.get("layer")]
    assert j["labeled"] == 1 and j["source"].endswith("cl-boundaries.pmtiles")
    assert "carry no cluster labels" in caplog.text
    cells = M.load_cells(ds, bbox=BOX, cell_model="cl")
    assert cells["K"].tolist() == [2, -1] and cells["name"].tolist() == ["2", "NA"]


def test_several_cell_models_ask(cells_cat):
    ds, _ = cells_cat
    assert ds.cell_model is None and ds.cell_models == ["cl", "xr"]
    for f in (ds.cells_pmtiles, ds.boundaries_pmtiles):
        with pytest.raises(AmbiguousError) as e:
            f()
        assert e.value.exit_code == 3 and e.value.choices == ["cl", "xr"]
    with pytest.raises(AmbiguousError):
        M.load_cells(ds, bbox=BOX)
    assert ds.cells_pmtiles("xr").name == "xr-cells.pmtiles"
    assert ds.describe()["cell_models"] == ["cl", "xr"]


def test_no_layers_with_several_models_asks(cells_cat):
    ds, _ = cells_cat
    ds.model = None
    with pytest.raises(AmbiguousError) as e:
        L.parse_layer_list(None, ds)
    assert e.value.choices == ds.layer_ids() and "t12-f4" in e.value.choices
    with pytest.raises(UserFixableError):
        L.parse_layer_list(None, None)


def test_load_hexes_empty_roi(cells_cat):
    """No hexagon meets the ROI: the cached table (<model>-hexagons.tsv, one row per hexagon) holds a header only,
    and load_hexes gives an empty table, no KeyError. The reader itself is tested in test_hexagons_once.py."""
    ds, rdir = cells_cat
    (rdir / "t12-f4-hexagons.tsv").write_text("id\tx\ty\ttopK\ttopP\t0\t1\t2\t3\n")
    h = M.load_hexes(ds, model="t12-f4", bbox=BOX)
    assert len(h) == 0 and list(h.columns) == ["roi", "x", "y", "topK", "topP", 0, 1, 2, 3]


def test_offline_tools_never_read_remote_pmtiles(env, monkeypatch):
    """CARTOAGENT_OFFLINE=1: a remote PMTiles extract that is not cached is refused before the tool runs."""
    tools.configure()
    monkeypatch.setattr(tools, "run", lambda *a, **k: pytest.fail("a tool ran offline"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    ds = SimpleNamespace(id="x", name="x", sample="x")
    with pytest.raises(UserFixableError, match="CARTOAGENT_OFFLINE"):
        M.export_pmtiles(ds, M.regions(bbox=BOX)[0], "s3://toy-bucket/x/genes_all.pmtiles")


# ---------------------------------------------------------------- Samples, Runbook Aliases, cache keys

@pytest.fixture
def store_0912(env, monkeypatch):
    """A Multi-sample dataset whose CartoStore id (toy-multi-0912) differs from its Sample folders (toy-multi-<key>)."""
    single = make_single(env / "data" / "single")
    multi = make_multi(env / "data" / "multi")
    index = make_index(env / "metadb", single, multi, multi_id="toy-multi-0912")
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(index))
    return {"single": single, "multi": multi}


def test_sample_by_cartostore_id(store_0912):
    ds = open_dataset("toy-multi-0912", sample="toy-multi-0912-b")
    assert ds.sample == "b" and ds.sample_id() == "toy-multi-0912-b"     # the index member id, not the folder
    assert open_dataset("toy-multi-0912", sample="toy-multi-a").sample == "a"   # the folder name still works
    with pytest.raises(UserFixableError, match="sample 'toy-multi-0912-c' not in"):
        open_dataset("toy-multi-0912", sample="toy-multi-0912-c")


def test_dataset_key(store, env):
    """Same id in two Catalog locations: different cache folders; a Sample by its own id or via its Multi-sample
    dataset: the same folder."""
    a = open_dataset(str(store["single"]))
    b = open_dataset(str(make_single(env / "elsewhere" / "single")))
    assert a.id == b.id and M.dataset_key(a) != M.dataset_key(b)
    assert M.dataset_key(open_dataset("toy-multi-b")) == M.dataset_key(open_dataset("toy-multi", sample="b"))


def test_load_for_and_load_model_use_runbook(store, checkout, monkeypatch):
    _runbook(checkout, "rb-test", {"kid": "toy-single", "multi": str(store["multi"])})
    monkeypatch.setattr(M, "load_molecules", lambda ds, **kw: pd.DataFrame())
    args = SimpleNamespace(dataset=None, dataset_pos="kid", sample=None, model=None, runbook="rb-test",
                           out=str(checkout.parent / "elsewhere" / "c"), roi=[], bbox=None, refresh=False)
    ds, _, inputs = S.load_for(args, None)
    assert ds.id == "toy-single" and ds.alias == "kid"
    ref = C.load_model("multi", None, "t12-f3", runbook="rb-test")   # shared_info: fit-level, first Sample
    assert ref.ds.sample == "a" and ref.ks == [0, 1, 2]


def test_load_model_per_sample_model_asks(store):
    """A cell model fitted per Sample (no shared_* tables) needs a Sample."""
    for s in ("a", "b"):
        sd = store["multi"] / f"toy-multi-{s}"
        cat = yaml.safe_load((sd / "catalog.yaml").read_text())
        cat["assets"]["factors"].append({"id": "xr", "cells_id": "xr", "post": "xr-pseudobulk.tsv",
                                         "rgb": "xr-rgb.tsv"})
        (sd / "catalog.yaml").write_text(yaml.safe_dump(cat))
        _tsv(sd / "xr-pseudobulk.tsv", ["gene", "0"], [["NPHS1", 1]])
        _tsv(sd / "xr-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[0, 0, 1, 0, 0]])
    with pytest.raises(AmbiguousError) as e:
        C.load_model(str(store["multi"]), None, "xr")
    assert e.value.choices == ["a", "b"]
    assert C.load_model(str(store["multi"]), "b", "xr").ds.sample == "b"


# ---------------------------------------------------------------- remote I/O

def test_offline_folder_url_uses_cached_multi_catalog(store, monkeypatch):
    _fake_bucket(monkeypatch, store["multi"].parent)
    url = "s3://toy-bucket/data/multi/"
    assert open_dataset(url, sample="a").catalog_url.endswith("multi-catalog.yaml")
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    assert open_dataset(url, sample="a").sample == "a"


def test_stale_cache_is_refreshed_or_kept(env, monkeypatch, caplog):
    body = {"v": b"one"}
    monkeypatch.setattr(D.urllib.request, "urlopen", lambda url, timeout=None: io.BytesIO(body["v"]))
    ref = "s3://toy-bucket/a/catalog.yaml"
    p = D.fetch(ref)
    body["v"] = b"two"
    assert D.fetch(ref).read_bytes() == b"one"                          # fresh: not downloaded again
    old = time.time() - (D.MAX_AGE_HOURS + 1) * 3600
    os.utime(p, (old, old))
    assert D.fetch(ref).read_bytes() == b"two"                          # stale: downloaded again
    os.utime(p, (old, old))

    def fail(url, timeout=None):
        raise urllib.error.URLError("network down")
    monkeypatch.setattr(D.urllib.request, "urlopen", fail)
    assert D.fetch(ref).read_bytes() == b"two" and "using the cached copy" in caplog.text


def test_truncated_body_is_user_fixable(env, monkeypatch):
    class Trunc(io.BytesIO):
        def read(self, *a):
            raise http.client.IncompleteRead(b"abc", 100)
    monkeypatch.setattr(D.urllib.request, "urlopen", lambda url, timeout=None: Trunc())
    with pytest.raises(UserFixableError, match="IncompleteRead"):
        D.fetch("s3://toy-bucket/a/datasets.parquet")


def test_concurrent_fetches_do_not_collide(env, monkeypatch):
    class Slow(io.BytesIO):
        def read(self, *a):
            time.sleep(0.2)
            return b"x" * 100
    monkeypatch.setattr(D.urllib.request, "urlopen", lambda url, timeout=None: Slow())
    errors = []

    def go():
        try:
            D.fetch("s3://toy-bucket/a/catalog.yaml", refresh=True)
        except Exception as e:   # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
        time.sleep(0.05)
    for t in ts:
        t.join()
    assert errors == [] and D.remote_cache_path("s3://toy-bucket/a/catalog.yaml").read_bytes() == b"x" * 100


def test_genes_pmtiles_from_catalog_bins(env):
    d = make_single(env / "bins")
    (d / "sge").mkdir()
    for b in (1, 2):
        os.replace(d / f"genes_bin{b}.pmtiles", d / "sge" / f"genes_bin{b}.pmtiles")
    cat = yaml.safe_load((d / "catalog.yaml").read_text())
    cat["assets"]["sge"]["bins"] = ["sge/genes_bin1.pmtiles", "sge/genes_bin2.pmtiles"]
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat))
    got = open_dataset(str(d)).genes_pmtiles(["UMOD"])
    assert [str(k) for k in got] == [str(d / "sge" / "genes_bin2.pmtiles")] and list(got.values()) == [["UMOD"]]
    del cat["assets"]["sge"]["bins"]                                     # no bins listed: genes_all
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat))
    assert [k.name for k in open_dataset(str(d)).genes_pmtiles(["UMOD"])] == ["genes_all.pmtiles"]


# ---------------------------------------------------------------- CLI

def test_json_on_internal_error_and_bad_counts(run_json, store, monkeypatch):
    (store["single"] / "genes_bin_counts.json").write_text("<html>not json</html>")
    code, out = run_json("info", str(store["single"]))
    assert code == 4 and out["error"] == "UserFixableError"
    from cartoagent.commands import doctor

    def boom(args):
        raise RuntimeError("boom")
    monkeypatch.setattr(doctor, "cmd_doctor", boom)
    code, out = run_json("doctor")
    assert code == 1 and out["ok"] is False and out["error"] == "RuntimeError" and out["message"] == "boom"


def test_collections_count_wording(store, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["datasets", "collections", "--multisample"])
    assert e.value.code == 0
    assert "0 Collection(s), 1 Multi-sample dataset(s)" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["datasets", "collections", "--help"])
    assert "a Multi-sample dataset is a Collection" not in capsys.readouterr().out


# ---------------------------------------------------------------- a cells PMTiles with only a few labelled cells
# (cartloader: topK empty except a handful of cells, which the CELL_MARGIN export can pick up next to one ROI and
# not another) still falls back to the boundaries PMTiles labels, for the '-cell' layer and for load_cells alike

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
    (rdir / "cl-outlines.tsv").write_text(BOUNDARIES)
    return ds, rdir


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
