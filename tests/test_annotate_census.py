"""CELLxGENE Census reference builder (cartoagent.annotate.census, `annotate reference build`). Offline: a stand-in
for the Census SOMA store with the same reads (census_info/datasets, obs, var, X/raw). The reference it writes is read
by `annotate reference` unchanged (TSV plus sidecar JSON).

The one network test reads the real Census anonymously; it is opt-in (CARTOAGENT_NETWORK_TESTS=1) and needs the
optional `census` dependency. ms_sc_reference.py had no tests."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cartoagent import tools
from cartoagent.annotate import census as C, refproj as R, scheme as S
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_single, model_genes, write_model_tables

N_GENES = 64


# ---------------------------------------------------------------- a stand-in Census

class _Read:
    def __init__(self, df):
        self.df = df

    def concat(self):
        return self

    def to_pandas(self):
        return self.df.copy()


class _Table:
    def __init__(self, df):
        self.df = df
        self.filters = []

    def read(self, value_filter=None, column_names=None):
        self.filters.append(value_filter)
        df = self.df
        if column_names is not None:
            missing = [c for c in column_names if c not in df.columns]
            if missing:
                raise KeyError(f"no column {missing}")
            df = df[column_names]
        return _Read(df)


class _X:
    """Raw counts, dense (cells x features by soma_joinid); reads return COO chunks like SOMA tables()."""

    def __init__(self, dense):
        self.dense = dense
        self.reads = []

    def read(self, coords):
        cid, gid = (np.asarray(c, dtype=np.int64) for c in coords)
        self.reads.append(cid.copy())
        sub = self.dense[np.ix_(cid, gid)]
        i, j = np.nonzero(sub)
        df = pd.DataFrame({"soma_dim_0": cid[i], "soma_dim_1": gid[j], "soma_data": sub[i, j].astype(np.float32)})
        half = len(df) // 2
        return SimpleNamespace(tables=lambda: iter([df.iloc[:half], df.iloc[half:]]))


def fake_census(profiles, n_per_type=30, donors=2, seed=0, case_gene=None, dup_gene=None, disease_types=()):
    """A stand-in Census: collection 'Toy atlas' (two datasets) whose primary nuclei of type Tk draw Poisson counts
    from profiles[:, k]; plus a decoy collection and non-primary nuclei that must not be read.

    profiles: gene x type DataFrame. case_gene: a gene stored lower-case in the Census features; dup_gene: a gene
    stored under two feature ids (counts split between them). Returns (census, truth) with truth the summed raw
    counts per gene x type over the primary nuclei of the collection."""
    rng = np.random.default_rng(seed)
    genes = list(profiles.index)
    feats = genes + ["NOTPANEL1", "NOTPANEL2"] + ([dup_gene] if dup_gene else [])
    names = [g.lower() if g == case_gene else g for g in feats]
    var_ids = rng.permutation(len(feats)) * 3 + 5           # non-contiguous, unsorted feature ids
    var = pd.DataFrame({"soma_joinid": var_ids, "feature_name": names})
    rows, cells = [], []
    types = list(profiles.columns)
    for dataset, primary, coll_ok in (("d1", True, True), ("d2", True, True), ("d1", False, True),
                                      ("x9", True, False)):
        for t in types:
            for c in range(n_per_type // 2):
                lam = profiles[t].to_numpy() / profiles[t].sum() * 200.0
                cnt = rng.poisson(lam)
                rows.append({"dataset_id": dataset, "is_primary_data": primary, "cell_type": t,
                             "donor_id": f"{dataset}-don{c % donors}",
                             "disease": "lupus" if (t in disease_types and c % 2) else "normal"})
                cells.append(cnt)
    obs = pd.DataFrame(rows)
    obs["soma_joinid"] = np.arange(len(obs)) + 1000
    obs = obs.sample(frac=1.0, random_state=1).reset_index(drop=True)   # storage order is not type order
    n_ids = int(obs["soma_joinid"].max()) + 1
    dense = np.zeros((n_ids, int(var_ids.max()) + 1))
    order = obs.sort_values("soma_joinid")
    cells_by_id = {1000 + i: c for i, c in enumerate(cells)}
    for sid in order["soma_joinid"]:
        cnt = cells_by_id[sid]
        for gi, g in enumerate(genes):
            dense[sid, var_ids[gi]] = cnt[gi]
        if dup_gene:                                         # half of dup_gene's counts on the second feature id
            gi = genes.index(dup_gene)
            dense[sid, var_ids[-1]] = cnt[gi] // 2
            dense[sid, var_ids[gi]] = cnt[gi] - cnt[gi] // 2
    ds = pd.DataFrame({"dataset_id": ["d1", "d2", "x9"], "collection_name": ["Toy atlas", "Toy atlas", "Other"],
                       "dataset_title": ["Toy atlas - kidney", "Toy atlas - lung", "Other - x"],
                       "dataset_total_cell_count": [100, 100, 50]})
    X = _X(dense)
    exp = SimpleNamespace(obs=_Table(obs), ms={"RNA": _MS(_Table(var), X)})
    census = {"census_info": {"datasets": _Table(ds)}, "census_data": {"homo_sapiens": exp}}
    keep = obs[obs["is_primary_data"] & obs["dataset_id"].isin(["d1", "d2"])]
    truth = pd.DataFrame(0.0, index=genes, columns=types)
    for sid, t in zip(keep["soma_joinid"], keep["cell_type"]):
        truth[t] += cells_by_id[sid]
    return census, truth


class _MS:
    def __init__(self, var, X):
        self.var = var
        self._x = {"X": {"raw": X}}

    def __getitem__(self, k):
        return self._x[k]


def _profiles(n_genes=N_GENES, n_types=3, seed=0):
    rng = np.random.default_rng(seed)
    genes = model_genes(n_genes)
    m = rng.gamma(2.0, 1.0, size=(n_genes, n_types))
    for i in range(n_genes):
        m[i, i % n_types] += 40.0
    return pd.DataFrame(m, index=genes, columns=[f"T{k}" for k in range(n_types)])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


# ---------------------------------------------------------------- library

def test_pick_blocks_do_not_overlap_and_cover_when_asked():
    st = C.pick_blocks(1000, 100, 4, seed=0)
    assert len(st) == 4 and all(s % 100 == 0 for s in st) and list(st) == sorted(st)
    assert list(C.pick_blocks(1000, 100, 4, seed=0)) == list(st)          # fixed seed
    assert list(C.pick_blocks(250, 100, 30, seed=0)) == [0, 100, 200]       # every block, last one partial
    assert len(C.pick_blocks(0, 100, 3, seed=0)) == 0


def test_build_sums_primary_nuclei_of_the_collection_only():
    prof = _profiles()
    c, truth = fake_census(prof, case_gene="G005", dup_gene="G007")
    genes = list(prof.index) + ["MISSING1"]
    cp10k, meta = C.build(c, "homo_sapiens", "Toy atlas", genes, blocks=100, block=7, seed=3)
    exp = truth / truth.sum(axis=0) * 1e4
    assert list(cp10k.columns) == ["T0", "T1", "T2"]
    assert list(cp10k.index) == sorted(prof.index)                           # panel spelling, G005 included
    assert np.allclose(cp10k.loc[exp.index, exp.columns].to_numpy(), exp.to_numpy())
    assert meta["panel_genes_missing_from_reference"] == ["MISSING1"]
    assert meta["nuclei_read"] == meta["nuclei_primary"] == 2 * 3 * 15
    assert meta["types"]["T0"] == {"nuclei": 30, "donors": 4, "available": 30}
    assert {d["dataset_id"] for d in meta["datasets"]} == {"d1", "d2"}
    f = c["census_data"]["homo_sapiens"].obs.filters[0]
    assert "d1" in f and "d2" in f and "x9" not in f and "is_primary_data == True" in f


def test_build_samples_blocks_title_split_and_min_nuclei():
    prof = _profiles()
    c, _ = fake_census(prof, n_per_type=40, disease_types=("T1",))
    X = c["census_data"]["homo_sapiens"].ms["RNA"]["X"]["raw"]
    cp, meta = C.build(c, "homo_sapiens", "Toy atlas", list(prof.index), blocks=2, block=10, seed=0)
    assert meta["blocks"] == 2 and meta["nuclei_read"] == 20 < meta["nuclei_primary"]
    read = np.concatenate(X.reads)
    assert len(read) == len(set(read)) == 20                                 # no nucleus read twice
    cp, meta = C.build(c, "homo_sapiens", "Toy atlas", list(prof.index), title="Toy atlas - kidney", blocks=99,
                       block=50)
    assert [d["dataset_id"] for d in meta["datasets"]] == ["d1"] and meta["nuclei_read"] == 60
    cp, meta = C.build(c, "homo_sapiens", "Toy atlas", list(prof.index), split="disease", blocks=99, block=50)
    assert set(cp.columns) == {"T0 | normal", "T1 | normal", "T1 | disease", "T2 | normal"}
    cp, meta = C.build(c, "homo_sapiens", "Toy atlas", list(prof.index), split="disease", blocks=99, block=50,
                       min_nuclei=30)
    assert set(cp.columns) == {"T0 | normal", "T2 | normal"}
    assert meta["types_dropped_min_nuclei"] == ["T1 | disease", "T1 | normal"]


def test_build_errors():
    prof = _profiles()
    c, _ = fake_census(prof)
    with pytest.raises(UserFixableError, match="no Census collection starts with 'Nope'"):
        C.build(c, "homo_sapiens", "Nope", list(prof.index))
    with pytest.raises(UserFixableError, match="none of the 2 genes"):
        C.build(c, "homo_sapiens", "Toy atlas", ["ZZZ1", "ZZZ2"])
    with pytest.raises(UserFixableError, match="mus_musculus"):
        C.build(c, "mus_musculus", "Toy atlas", list(prof.index))
    with pytest.raises(UserFixableError, match="cell-type-col"):
        C.build(c, "homo_sapiens", "Toy atlas", list(prof.index), cell_type_col="nope")
    with pytest.raises(UserFixableError, match="release date"):
        C.check_release("stable")
    assert C.organism("Mouse") == "mus_musculus"
    with pytest.raises(UserFixableError):
        C.organism("rat")


def test_output_paths_and_gene_file(tmp_path):
    assert C.output_paths(tmp_path / "ref", "x") == (tmp_path / "ref.tsv", tmp_path / "ref.json")
    assert C.output_paths(str(tmp_path) + "/", "x") == (tmp_path / "x.tsv", tmp_path / "x.json")
    assert C.output_paths(tmp_path / "ref.tsv", "x")[1] == tmp_path / "ref.json"
    assert C.default_name("Toy atlas", "Toy atlas - kidney") == "census-toy-atlas-toy-atlas-kidney"
    f = tmp_path / "genes.txt"
    f.write_text("gene\nA  # comment\nB\tx\n\nA\n")
    assert C.read_gene_file(f) == ["A", "B"]


def test_missing_dependency_exits_4(monkeypatch):
    import builtins
    real = builtins.__import__

    def no_soma(name, *a, **kw):
        if name == "tiledbsoma":
            raise ImportError("no tiledbsoma")
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_soma)
    with pytest.raises(UserFixableError, match=r"pip install '\.\[census\]'"):
        C.open_census("2025-11-10")


# ---------------------------------------------------------------- the command, and `annotate reference` reading it

@pytest.fixture
def single(env):
    folder = make_single(env / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(N_GENES), seed=1)
    return folder


@pytest.fixture
def stand_in(monkeypatch, single):
    """`annotate reference build` reads a stand-in Census whose type Tk follows factor k of t12-f6."""
    mat = S.read_gene_by_factor(Path(single) / "t12-f6-model.tsv")
    prof = pd.DataFrame({f"T{c}": mat[c].to_numpy() for c in mat.columns}, index=list(mat.index))
    c, truth = fake_census(prof, n_per_type=20, case_gene="G010")
    opened = []
    monkeypatch.setattr(C, "require_soma", lambda: None)
    monkeypatch.setattr(C, "open_census", lambda release: opened.append(release) or c)
    return SimpleNamespace(census=c, truth=truth, opened=opened)


def test_build_command_then_projection_reads_it_unchanged(single, stand_in, run_json, env):
    out = env / "ref" / "toyref"
    code, js = run_json("annotate", "reference", "build", str(single), "--genes", "catalog", "-l", "t12-f6",
                        "--census", "2025-11-10", "--organism", "human", "--collection", "Toy atlas",
                        "--blocks", "99", "--block", "16", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert stand_in.opened == ["2025-11-10"] and r["n_types"] == 6 and r["n_genes"] == N_GENES
    tsv, side = Path(f"{out}.tsv"), Path(f"{out}.json")
    assert r["outputs"] == [str(tsv), str(side)]
    meta = json.loads(side.read_text())
    assert meta["census"] == "2025-11-10" and meta["organism"] == "homo_sapiens"
    assert meta["collection"] == "Toy atlas" and meta["title"] is None
    assert set(meta["types"]) == {f"T{k}" for k in range(6)} and meta["types"]["T0"]["nuclei"] == 20
    assert meta["panel_genes_missing_from_reference"] == []
    assert meta["uri"] == "s3://cellxgene-census-public-us-west-2/cell-census/2025-11-10/soma/"
    prov = json.loads(Path(f"{out}.census.provenance.json").read_text())
    assert prov["inputs"]["census"] == "2025-11-10" and prov["inputs"]["dataset"]["layer"] == "t12-f6"
    # refproj reads the TSV and the sidecar unchanged
    ref = R.read_reference(tsv)
    assert ref.shape == (N_GENES, 6) and np.allclose(ref.sum(axis=0), 1e4, rtol=1e-4)
    assert R.read_sidecar(tsv)["types"]["T3"]["donors"] == 4
    proj = env / "res" / "proj"
    code, js = run_json("annotate", "reference", str(single), "-l", "t12-f6", "--reference", str(tsv),
                        "--min-r", "0.3", "--min-margin", "0.05", "--min-weight", "0.6", "--min-nuclei", "10",
                        "-o", str(proj))
    assert code == 0, js
    df = pd.read_csv(f"{proj}.reference.tsv", sep="\t", dtype={"factor": str})
    assert list(df["best_type"]) == [f"T{k}" for k in range(6)]
    assert js["result"]["reference"]["source"]["census"] == "2025-11-10"
    code, js = run_json("annotate", "reference", str(single), "-l", "t12-f6", "--reference", str(tsv), "--no-call",
                        "--min-nuclei", "21", "-o", str(proj) + "2")
    assert code == 4 and "at least two cell types" in js["message"]          # every type has 20 nuclei


def test_build_command_gene_file_dir_out_and_usage(single, stand_in, run_json, env):
    genes = env / "genes.txt"
    genes.write_text("\n".join(model_genes(N_GENES)[:60] + ["NOPE"]) + "\n")
    base = ["annotate", "reference", "build", "--census", "2025-11-10", "--organism", "homo_sapiens",
            "--collection", "Toy", "--title", "Toy atlas - lung", "--genes", str(genes), "--blocks", "99"]
    code, js = run_json(*base, "--name", "lung", "-o", str(env / "refs") + "/")
    assert code == 0, js
    assert js["result"]["outputs"][0] == str(env / "refs" / "lung.tsv")
    assert js["result"]["genes_missing"] == ["NOPE"] and js["result"]["n_genes"] == 60
    assert [d["dataset_id"] for d in js["result"]["datasets"]] == ["d2"]
    code, js = run_json(*[a for a in base if a not in ("--census", "2025-11-10")], "-o", str(env / "x"))
    assert code == 2 and "--census" in js["message"]
    code, js = run_json(*base, "--reference", "r.tsv", "-o", str(env / "x"))
    assert code == 2 and "--reference" in js["message"]
    code, js = run_json(*base, str(single), "-o", str(env / "x"))
    assert code == 2 and "--genes catalog" in js["message"]
    code, js = run_json("annotate", "reference", str(single), "-l", "t12-f6", "--census", "2025-11-10",
                        "-o", str(env / "x"))
    assert code == 2 and "annotate reference build" in js["message"]
    code, js = run_json("annotate", "reference", str(single), "-l", "t12-f6", "-o", str(env / "x"))
    assert code == 2 and "--reference" in js["message"]


def test_build_command_without_the_dependency(single, run_json, env, monkeypatch):
    def missing():
        raise UserFixableError(C.INSTALL_HINT)

    monkeypatch.setattr(C, "require_soma", missing)
    code, js = run_json("annotate", "reference", "build", str(single), "--genes", "catalog", "--census",
                        "2025-11-10", "--organism", "human", "--collection", "Toy", "-o", str(env / "x"))
    assert code == 4 and "pip install '.[census]'" in js["message"]


# ---------------------------------------------------------------- opt-in network test

@pytest.mark.network
@pytest.mark.skipif(os.environ.get("CARTOAGENT_NETWORK_TESTS") != "1",
                    reason="network test: set CARTOAGENT_NETWORK_TESTS=1 (and install '.[census]') to run")
def test_network_census_build(env):
    pytest.importorskip("tiledbsoma")
    c = C.open_census(os.environ.get("CARTOAGENT_TEST_CENSUS", "2025-11-10"))
    try:
        genes = ["GFAP", "AQP4", "SLC17A7", "GAD1", "MBP", "PLP1", "CSF1R", "P2RY12", "PDGFRA", "CLDN5", "NOTAGENE"]
        cp, meta = C.build(c, "homo_sapiens", "Molecular characterization of selectively vulnerable neurons", genes,
                           blocks=1, block=2000)
    finally:
        c.close()
    assert cp.shape[1] >= 2 and meta["nuclei_read"] == 2000 and set(cp.index) <= set(genes)
    assert meta["panel_genes_missing_from_reference"] == ["NOTAGENE"]
