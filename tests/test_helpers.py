"""The shared test helpers (tests/helpers): toy Catalogs read through the Dataset, fake loader frames."""

import json
import sys
import types

import numpy as np
import pandas as pd
import pytest
from helpers.catalogs import make_multi, make_single, sample_folders, write_model_tables
from helpers.frames import fake_boundaries, fake_cells, fake_hexes, fake_molecules, patch_loaders

from cartoagent import layers as laymod, molecules as M, summaries as S
from cartoagent.dataset import open_dataset
from cartoagent.tsv import read_tsv

GENES = [f"G{i:03d}" for i in range(12)]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


@pytest.fixture
def single(env):
    folder = make_single(env / "single")
    paths = write_model_tables(folder, "t12-f4", K=4, genes=GENES, seed=7)
    return folder, paths


# ---------------------------------------------------------------- catalogs

def test_toy_catalog_opens(single):
    folder, _ = single
    ds = open_dataset(str(folder), model="t12-f4")
    assert ds.name == "toy-single" and not ds.remote
    assert {m["id"] for m in ds.models()} == {"t12-f3", "t12-f4", "seg"}
    assert ds.n_factors("t12-f4") == 4 and "t12-f4" in ds.layer_ids()


def test_model_matrix_reads_feature_layout(single):
    folder, paths = single
    assert paths["model"].read_text().split("\n")[0] == "Feature\t0\t1\t2\t3"
    mm = open_dataset(str(folder), model="t12-f4").model_matrix()
    assert list(mm.columns) == [0, 1, 2, 3] and list(mm.index) == GENES and mm.index.name == "gene"
    # gene i marks factor i % K
    assert [int(mm.loc[g].idxmax()) for g in GENES] == [i % 4 for i in range(len(GENES))]


def test_de_table(single):
    folder, _ = single
    ds = open_dataset(str(folder), model="t12-f4")
    de = ds.de()
    assert list(de.columns) == ["gene", "factor", "Chi2", "pval", "FoldChange", "gene_total", "log10pval"]
    assert (de["FoldChange"] >= 1).all() and set(de["factor"]) == {0, 1, 2, 3}
    top = de[de["factor"] == 1].iloc[0]
    assert int(GENES.index(top["gene"])) % 4 == 1 and top["log10pval"] > 10
    assert np.allclose(de["pval"], 10.0 ** -de["log10pval"], rtol=1e-4)
    assert ds.top_genes(n=3)[2][0] in GENES[2::4]           # info TopGene_pval follows the DE


def test_alias_tables_and_names(single):
    folder, paths = single
    ds = open_dataset(str(folder), model="t12-f4")
    assert ds.alias_table("t12-f4") == paths["alias_ai"]
    assert ds.alias_table("t12-f4", key="alias") == paths["alias"]
    assert ds.factor_names("t12-f4") == {0: "Manual0", 1: "Program1", 2: "Program2", 3: "Program3"}
    col = ds.colors("t12-f4")
    assert len(col) == 4 and col["hex"].str.match(r"^#[0-9a-fA-F]{6}$").all()


def test_pixel_pseudobulk(single):
    folder, paths = single
    ds = open_dataset(str(folder), model="t12-f4")
    p = ds.pixel_pseudobulk()
    assert p == paths["post"] and p.name.endswith(".tsv.gz")
    pb = read_tsv(p)
    assert list(pb.columns) == ["Feature", "0", "1", "2", "3"] and len(pb) == len(GENES)
    assert open_dataset(str(folder), model="t12-f3").pixel_pseudobulk() is None   # no `post` key


def test_existing_model_keeps_its_entry(env):
    folder = make_single(env / "s2")
    write_model_tables(folder, "t12-f3", K=3, genes=GENES[:6], seed=1, manual_alias=False)
    ds = open_dataset(str(folder), model="t12-f3")
    assert ds.entry()["decode_id"] == "t12-f3-pixel"                     # entry updated, not duplicated
    assert [m["id"] for m in ds.models()].count("t12-f3") == 1
    assert list(ds.model_matrix().index) == GENES[:6]


def test_multi_sample_catalog(env):
    folder = make_multi(env / "multi")
    for key, sd in sample_folders(folder).items():
        write_model_tables(sd, "t12-f4", K=4, genes=GENES, seed=ord(key))
    ds = open_dataset(str(folder), sample="b", model="t12-f4")
    assert ds.is_multi_sample and ds.sample == "b"
    assert ds.model_matrix().shape == (len(GENES), 4)
    assert ds.de() is not None                       # shared_de falls back to the per-Sample `de` key
    assert ds.pixel_pseudobulk().parent.name == "toy-multi-b"


def test_unregistered_tables(env):
    folder = env / "loose"
    paths = write_model_tables(folder, "scres1", K=3, genes=GENES[:6], register=False)
    assert not (folder / "catalog.yaml").exists() and paths["rgb"].exists()


# ---------------------------------------------------------------- frames

def test_fake_molecules_layout():
    df = fake_molecules(300, genes=["NPHS1", "UMOD"], layers={"t12-f3": 3, "seg-cell": 2}, cell_id=20, seed=3)
    assert list(df.columns) == (M.BASE_COLS + ["roi"] + laymod.k_cols("t12-f3") + laymod.k_cols("seg-cell", 1))
    assert df["gene"].dtype == "category" and df["cell_id"].dtype == "category"
    assert df["count"].dtype == np.int32 and df["t12-f3_K1"].dtype == np.int16 and df["t12-f3_P1"].dtype == np.float32
    p = df[["t12-f3_P1", "t12-f3_P2", "t12-f3_P3"]].to_numpy()
    assert (np.diff(p, axis=1) <= 0).all() and (p.sum(axis=1) <= 1 + 1e-6).all()
    k = df[["t12-f3_K1", "t12-f3_K2", "t12-f3_K3"]].to_numpy()
    assert all(len(set(r)) == 3 for r in k)
    # a cell's label is the same for all its molecules; unassigned molecules are unlabelled
    lab = df.groupby("cell_id", observed=True)["seg-cell_K1"].nunique()
    assert (lab.drop("UNASSIGNED") == 1).all()
    assert (df.loc[df["cell_id"] == "UNASSIGNED", "seg-cell_K1"] == -1).all()
    assert df.attrs["layers"] == ["t12-f3", "seg-cell"]


def test_fake_molecules_without_cell_ids_and_missing():
    df = fake_molecules(200, layers=["t12-f3:3"], missing=0.25, seed=1)
    assert df["cell_id"].isna().all()
    assert 0.1 < (df["t12-f3_K1"] == -1).mean() < 0.4
    assert (df.loc[df["t12-f3_K1"] == -1, "t12-f3_P1"] == 0).all()


def test_composition_on_fake_molecules(env):
    ds = open_dataset(str(make_single(env / "single")), model="t12-f3")
    df = fake_molecules(500, genes=["NPHS1", "UMOD"], layers={"t12-f3": 3, "seg-cell": 2}, cell_id=30,
                        roi=("a", "b"), missing=0.1, seed=5)
    comp = S.composition(ds, df, layers=["t12-f3", "seg-cell"])
    assert set(comp["roi"]) == {"a", "b"} and set(comp["layer"]) == {"t12-f3", "seg-cell"}
    sums = comp.groupby(["roi", "layer"])["fraction"].sum()
    assert np.allclose(sums, 1.0)
    cov = M.coverage(df, ["t12-f3", "seg-cell"]).set_index(["roi", "layer"])["coverage"]
    got = comp.groupby(["roi", "layer"])["coverage"].first()
    assert np.allclose(got.loc[cov.index], cov)
    names = comp[comp["layer"] == "t12-f3"].drop_duplicates("K").set_index("K")["name"]
    assert names[0] == "Podocyte"                     # the toy Catalog's AI alias (leaked prefix cleaned)


def test_fake_hexes_cells_boundaries_layout():
    hx = fake_hexes(20, K=4, pitch=12.0)
    assert list(hx.columns) == ["roi", "x", "y", "topK", "topP", 0, 1, 2, 3]
    assert np.allclose(hx[[0, 1, 2, 3]].sum(axis=1), 1) and (hx["topK"] == hx[[0, 1, 2, 3]].idxmax(axis=1)).all()
    d = np.hypot(hx["x"][1] - hx["x"][0], hx["y"][1] - hx["y"][0])
    assert d == pytest.approx(12.0)
    cells = fake_cells(30, K=3, names={0: "PT"}, missing=0.2, seed=2)
    assert list(cells.columns) == ["roi", "cell_id", "x", "y", "K", "name"]
    assert (cells.loc[cells["K"] == -1, "name"] == "NA").all() and (cells.loc[cells["K"] == 0, "name"] == "PT").all()
    bnd = fake_boundaries(cells=cells, side=4.0)
    assert list(bnd.columns) == ["roi", "cell_id", "K", "name", "x", "y", "area", "vertices"]
    ring = json.loads(bnd["vertices"][0])
    assert ring[0] == ring[-1] and len(ring) == 5 and bnd["area"][0] == 16.0
    assert list(bnd["cell_id"]) == list(cells["cell_id"])


# ---------------------------------------------------------------- patch_loaders

def test_patch_loaders_replaces_module_and_imported_names(env, monkeypatch):
    probe = types.ModuleType("cartoagent._helpers_probe")
    probe.load_cells = M.load_cells                     # `from cartoagent.molecules import load_cells`
    monkeypatch.setitem(sys.modules, "cartoagent._helpers_probe", probe)
    cells = fake_cells(10, roi="r1")
    hexes = fake_hexes(5, K=3)
    calls = patch_loaders(monkeypatch, cells=cells, hexes=hexes,
                          boundaries=lambda ds, **kw: fake_boundaries(4))
    ds = open_dataset(str(make_single(env / "single")), model="t12-f3")
    got = probe.load_cells(ds, cell_model="seg")
    assert got.equals(cells) and got is not cells and got.attrs["cell_model"] == "seg"
    assert M.load_hexes(ds, model="t12-f3").equals(hexes)
    assert len(M.load_boundaries(ds)) == 4
    assert calls["cells"][0]["cell_model"] == "seg" and calls["cells"][0]["ds"] is ds
    assert len(calls["hexes"]) == 1 and calls["molecules"] == []


def test_patch_loaders_filters_rois_and_genes(env, monkeypatch):
    df = fake_molecules(400, genes=["NPHS1", "UMOD", "LRP2"], roi=("a", "b"), seed=4)
    patch_loaders(monkeypatch, molecules=df)
    ds = open_dataset(str(make_single(env / "single")), model="t12-f3")
    roi_b = types.SimpleNamespace(name="b")
    got = M.load_molecules(ds, rois=[roi_b], genes=["UMOD"])
    assert set(got["roi"].astype(str)) == {"b"} and set(got["gene"].astype(str)) == {"UMOD"}
    assert got.attrs["layers"] == ["t12-f3"]
    assert len(M.load_molecules(ds)) == 400


def test_composition_command_reads_patched_molecules(env, monkeypatch, run_json):
    folder = make_single(env / "single")
    calls = patch_loaders(monkeypatch, molecules=fake_molecules(300, layers={"t12-f3": 3}, seed=9))
    out = env / "out" / "toy"
    code, payload = run_json("composition", "-d", str(folder), "-m", "t12-f3", "--layers", "t12-f3",
                             "-o", str(out))
    assert code == 0, payload
    assert len(calls["molecules"]) == 1
    tsv = next(p for p in out.parent.iterdir() if p.name.endswith("composition.tsv"))
    tab = pd.read_csv(tsv, sep="\t")
    assert np.isclose(tab["fraction"].sum(), 1.0) and set(tab["K"]) == {0, 1, 2}


# ---------------------------------------------------------------- the time limit of a network test

def test_a_stalled_wait_is_stopped_by_the_time_limit():
    """A wait for an external tool that never answers ends when the limit is over, and the tool is stopped."""
    import signal
    import subprocess
    import time
    from helpers.time_limit import time_limit
    if not hasattr(signal, "SIGALRM"):
        pytest.skip("no alarm signal on this system")
    started = time.monotonic()
    with pytest.raises(pytest.fail.Exception, match="ran longer than 0.3 s and was stopped"):
        with time_limit(0.3, "a stalled read"):
            subprocess.run([sys.executable, "-c", "import time; time.sleep(60)"])
    assert time.monotonic() - started < 20
    assert signal.getitimer(signal.ITIMER_REAL)[0] == 0          # the alarm is off again
    with time_limit(0.2):                                         # a block that ends in time is left alone
        pass
    time.sleep(0.3)
    with time_limit(0):                                           # 0: no limit
        assert signal.getitimer(signal.ITIMER_REAL)[0] == 0


def test_the_limit_is_read_from_the_environment(monkeypatch):
    from helpers.time_limit import DEFAULT_LIMIT, ENV_LIMIT, network_limit
    monkeypatch.delenv(ENV_LIMIT, raising=False)
    assert network_limit() == DEFAULT_LIMIT == 300
    for raw, want in (("45", 45), ("0", 0), ("-3", 0), ("soon", DEFAULT_LIMIT), (" ", DEFAULT_LIMIT)):
        monkeypatch.setenv(ENV_LIMIT, raw)
        assert network_limit() == want


@pytest.mark.network
def test_a_network_test_runs_under_the_time_limit():
    """Nothing is read here: the marker alone puts the test under the limit (tests/conftest.py)."""
    import signal
    from helpers.time_limit import network_limit
    if not hasattr(signal, "SIGALRM") or not network_limit():
        pytest.skip("no alarm signal on this system, or the limit was taken away")
    left = signal.getitimer(signal.ITIMER_REAL)[0]
    assert 0 < left <= network_limit()


def test_a_test_without_the_marker_has_no_time_limit():
    import signal
    if hasattr(signal, "SIGALRM"):
        assert signal.getitimer(signal.ITIMER_REAL)[0] == 0
