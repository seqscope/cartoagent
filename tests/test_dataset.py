"""Dataset resolution and Catalog reading, offline on synthetic Catalogs (network tests are marked)."""

import io
import json
import urllib.error
from pathlib import Path

import pandas as pd
import pytest
import yaml

from cartoagent import cartostore, dataset as D
from cartoagent.dataset import open_dataset
from cartoagent.errors import AmbiguousError, UserFixableError


# ---------------------------------------------------------------- synthetic Catalogs (also used by other tests)

def _tsv(path, header, rows):
    path.write_text("\t".join(header) + "\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))


def _touch(*paths):
    for p in paths:
        p.write_bytes(b"")


def _lda_files(folder, mid="t12-f3", info_name=None):
    _tsv(folder / f"{mid}-rgb.tsv", ["Name", "Color_index", "R", "G", "B"],
         [[0, 0, 1.0, 0.0, 0.0], [1, 1, 0.0, 1.0, 0.0], [2, 2, 0.0, 0.0, 1.0]])
    _tsv(folder / f"{mid}-model.tsv", ["gene", "0", "1", "2"], [["NPHS1", 5, 1, 0], ["UMOD", 0, 9, 1]])
    _tsv(folder / (info_name or f"{mid}-info.tsv"), ["Factor", "RGB", "Weight", "PostUMI", "TopGene_pval"],
         [[0, "255,0,0", 0.5, 10, "NPHS1,PODXL"], [1, "0,255,0", 0.3, 9, "UMOD"], [2, "0,0,255", 0.2, 1, "LRP2"]])
    _tsv(folder / f"{mid}-alias-ai.tsv", ["index", "alias"], [[0, "aliasPodocyte"], [1, "ThickAscendingLimb"]])


def make_single(folder, id_="toy-single"):
    """A single-sample Catalog: an LDA model t12-f3 and a cell model seg."""
    folder.mkdir(parents=True, exist_ok=True)
    cat = {"id": id_, "assets": {
        "sge": {"all": "genes_all.pmtiles", "counts": "genes_bin_counts.json",
                "bins": ["genes_bin1.pmtiles", "genes_bin2.pmtiles"]},
        "factors": [
            {"id": "t12-f3", "model_id": "t12-f3", "decode_id": "t12-f3-pixel", "rgb": "t12-f3-rgb.tsv",
             "model": "t12-f3-model.tsv", "info": "t12-f3-info.tsv", "alias_ai": "t12-f3-alias-ai.tsv",
             "pmtiles": {"hex": "t12-f3.pmtiles", "raster": "t12-f3-raster.pmtiles"}},
            {"id": "seg", "decode_id": "seg", "cells_id": "seg", "rgb": "seg-rgb.tsv", "post": "seg-pseudobulk.tsv",
             "pmtiles": {"cells": "seg-cells.pmtiles", "boundaries": "seg-boundaries.pmtiles"}}],
        "basemap": {"sge": {"default": "dark", "dark": "sge-dark.pmtiles"}, "dapi": "dapi.pmtiles"}}}
    (folder / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    _lda_files(folder)
    _tsv(folder / "seg-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[0, 0, 1, 1, 0], [1, 1, 0, 1, 1]])
    _tsv(folder / "seg-pseudobulk.tsv", ["gene", "0", "1"], [["NPHS1", 3, 0], ["UMOD", 1, 7]])
    (folder / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": "NPHS1", "count": 10, "bin": 1}, {"gene": "UMOD", "count": 20, "bin": 2}]))
    _touch(*(folder / f for f in ("genes_all.pmtiles", "genes_bin1.pmtiles", "genes_bin2.pmtiles",
                                  "t12-f3.pmtiles", "t12-f3-raster.pmtiles", "seg-cells.pmtiles",
                                  "seg-boundaries.pmtiles", "sge-dark.pmtiles", "dapi.pmtiles")))
    (folder / "metainfo.yaml").write_text(yaml.safe_dump({
        "size": {"xmin": "0", "ymin": "0", "xmax": "100", "ymax": "50"}, "N": {"n_genes": 2, "n_count": 30.0},
        "factors": [{"display_name": "FICTURE - 3 factors"}, {"display_name": "cell: toy segmentation"}]}))
    return folder


def make_multi(folder, id_="toy-multi", samples=("a", "b")):
    """A Multi-sample Catalog: multi-catalog.yaml + one catalog.yaml per Sample in '<id>-<key>/'."""
    folder.mkdir(parents=True, exist_ok=True)
    root = {"id": id_, "analysis_type": "multi-sample", "n_samples": len(samples),
            "samples": {s: f"{id_}-{s}/catalog.yaml" for s in samples},
            "assets": {"factors": {"t12-f3": {"rgb": "t12-f3-rgb.tsv", "info": "t12-f3-info.tsv"}}}}
    (folder / "multi-catalog.yaml").write_text(yaml.safe_dump(root))
    for s in samples:
        sd = folder / f"{id_}-{s}"
        sd.mkdir(exist_ok=True)
        cat = {"id": f"{id_}-{s}", "assets": {
            "sge": {"counts": "genes_bin_counts.json"},
            "factors": [{"id": "t12-f3", "decode_id": "t12-f3-pixel", "rgb": "t12-f3-rgb.tsv",
                         "model": "t12-f3-model.tsv", "info": "t12-f3-pixel-info.tsv",
                         "shared_info": "t12-f3-info.tsv", "alias_ai": "t12-f3-alias-ai.tsv",
                         "analysis_type": "multi-sample"}]}}
        (sd / "catalog.yaml").write_text(yaml.safe_dump(cat))
        _lda_files(sd)
        _tsv(sd / "t12-f3-pixel-info.tsv", ["Factor", "RGB", "Weight", "PostUMI", "TopGene_pval"],
             [[0, "255,0,0", 0.9, 10, f"SAMPLE_{s.upper()}"]])
        (sd / "genes_bin_counts.json").write_text(json.dumps([{"gene": "NPHS1", "count": 1, "bin": 1}]))
    return folder


def make_index(folder, single, multi, single_id="toy-single", multi_id="toy-multi"):
    """datasets.parquet + collections.parquet over the synthetic Catalogs (uri = local folders)."""
    folder.mkdir(parents=True, exist_ok=True)
    common = {"tissue": "kidney", "platform": "Xenium-V1", "organism": "Human (Homo sapiens)", "yaml": "catalog.yaml",
              "N": {"n_count": 30.0, "n_genes": 2.0}, "size": {"xmin": "0", "ymin": "0", "xmax": "1", "ymax": "1"}}
    rows = [dict(common, id=single_id, name="Toy single kidney", disease="IgAN", description="a toy",
                 uri=str(single), collection="toy-coll", collections=["toy-coll"])]
    for s in ("a", "b"):
        rows.append(dict(common, id=f"{multi_id}-{s}", name=f"Toy multi {s}", disease="normal", description=None,
                         uri=str(multi / f"{multi_id}-{s}"), collection=multi_id, collections=[multi_id]))
    pd.DataFrame(rows).to_parquet(folder / "datasets.parquet")
    pd.DataFrame([
        {"collection": "toy-coll", "multisample": None, "name": "Toy collection", "description": "independent",
         "N_datasets": "1", "platform": "Xenium-V1", "tissue": "kidney", "datasets": [single_id]},
        {"collection": multi_id, "multisample": str(multi / "multi-catalog.yaml"), "name": "Toy multi-sample",
         "description": "joint fit", "N_datasets": "2", "platform": "Xenium-V1", "tissue": "kidney",
         "datasets": [f"{multi_id}-a", f"{multi_id}-b"]},
    ]).to_parquet(folder / "collections.parquet")
    return folder


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated cache and no active Runbook / offline flag."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


@pytest.fixture
def store(env, monkeypatch):
    """Synthetic Catalogs + a local CartoStore index; returns {single, multi, index}."""
    single = make_single(env / "data" / "single")
    multi = make_multi(env / "data" / "multi")
    index = make_index(env / "metadb", single, multi)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(index))
    return {"single": single, "multi": multi, "index": index}


# ---------------------------------------------------------------- ids and URLs

def test_canonical_ids():
    assert D.canonical_model_id("t12_f48_pixel") == "t12-f48"
    assert D.canonical_layer_id("xeniumranger_cell") == "xeniumranger-cell"


def test_url_forms(env, monkeypatch):
    assert D.to_https("s3://cartostore/a/b.yaml") == "https://cartostore.s3.amazonaws.com/a/b.yaml"
    monkeypatch.setenv("CARTOAGENT_S3_REGION", "us-west-2")
    assert D.to_https("s3://b/k") == "https://b.s3.us-west-2.amazonaws.com/k"
    assert D.to_s3("https://b.s3.us-west-2.amazonaws.com/k/x") == "s3://b/k/x"
    assert D.to_s3("https://b.s3.amazonaws.com/k") == "s3://b/k"
    assert D.remote_cache_path("https://b.s3.amazonaws.com/k/x.yaml") == env / "cache" / "remote" / "b" / "k" / "x.yaml"


# ---------------------------------------------------------------- local Catalogs

def test_local_dir(store):
    ds = open_dataset(str(store["single"]))
    assert ds.name == "toy-single" and ds.sample == "toy-single" and not ds.remote
    assert ds.model == "t12-f3" and ds.cell_model == "seg"       # one non-cell model -> default
    assert [m["id"] for m in ds.models()] == ["t12-f3", "seg"]
    assert ds.family("seg-cell") == "cell" and ds.family() == "lda"
    assert ds.layer_ids() == ["t12-f3", "seg", "seg-cell"]
    assert ds.n_factors() == 3 and ds.n_factors("seg-cell") == 2
    assert ds.factor_names() == {0: "Podocyte", 1: "ThickAscendingLimb", 2: "2"}   # leaked 'alias' cleaned
    assert ds.top_genes(n=1) == {0: ["NPHS1"], 1: ["UMOD"], 2: ["LRP2"]}
    assert list(ds.model_matrix().columns) == [0, 1, 2]
    assert ds.table_path("seg", "model").name == "seg-pseudobulk.tsv"
    assert ds.bbox() == (0.0, 0.0, 100.0, 50.0) and ds.n_molecules() == 30
    assert ds.hex_pmtiles().name == "t12-f3.pmtiles" and ds.cells_pmtiles().name == "seg-cells.pmtiles"
    assert ds.raster_pmtiles("sge").name == "sge-dark.pmtiles" and ds.raster_names() == ["sge", "dapi", "t12-f3"]
    assert {Path(k).name: v for k, v in ds.genes_pmtiles(["UMOD", "NPHS1"]).items()} == \
        {"genes_bin1.pmtiles": ["NPHS1"], "genes_bin2.pmtiles": ["UMOD"]}
    with pytest.raises(UserFixableError, match="did you mean UMOD"):
        ds.gene_bins(["UMODD"])
    d = ds.describe()
    assert d["multi_sample"] is False and d["models"][0]["display_name"] == "FICTURE - 3 factors"


def test_local_catalog_file_and_errors(store, env):
    ds = open_dataset(str(store["single"] / "catalog.yaml"), model="t12_f3")
    assert ds.model == "t12-f3"
    with pytest.raises(UserFixableError, match="not in toy-single"):
        open_dataset(str(store["single"]), model="t12-f99")
    (env / "empty").mkdir()
    with pytest.raises(UserFixableError, match="no catalog.yaml, multi-catalog.yaml or fic/samples here"):
        open_dataset(str(env / "empty"))
    with pytest.raises(UserFixableError, match="catalog not found"):
        open_dataset(str(env / "nope" / "catalog.yaml"))


def test_several_models_need_model(store):
    ds = open_dataset(str(store["single"]))
    ds.model = None
    with pytest.raises(AmbiguousError) as e:
        ds.entry()
    assert e.value.choices == ["t12-f3", "seg"]


def test_multi_sample_needs_sample(store):
    with pytest.raises(AmbiguousError) as e:
        open_dataset(str(store["multi"]))
    assert e.value.exit_code == 3 and e.value.choices == ["a", "b"]
    ds = open_dataset(str(store["multi"]), sample="b")
    assert ds.sample == "b" and ds.sample_id() == "toy-multi-b" and ds.is_multi_sample
    assert ds.info().shape[0] == 3                                   # fit level: shared_info
    assert ds.info(level="sample")["TopGene_pval"].tolist() == ["SAMPLE_B"]
    ds2 = open_dataset(str(store["multi"]), sample="toy-multi-a")   # the Sample's own Dataset id
    assert ds2.sample == "a"
    with pytest.raises(UserFixableError, match="sample 'c' not in"):
        open_dataset(str(store["multi"]), sample="c")


# ---------------------------------------------------------------- CartoStore ids

def test_index_ids(store):
    ds = open_dataset("toy-single")
    assert ds.id == "toy-single" and ds.description == "a toy"
    ds = open_dataset("toy-multi", sample="a")
    assert ds.catalog_url.endswith("multi-catalog.yaml") and ds.sample_id() == "toy-multi-a"
    ds = open_dataset("toy-multi-b")                                 # a Sample opened directly
    assert ds.parent == {"id": "toy-multi", "multi_catalog": str(store["multi"] / "multi-catalog.yaml"),
                         "sample": "b"}
    assert ds.sample == "b" and ds.is_multi_sample
    assert ds.describe()["multi_sample_dataset"]["id"] == "toy-multi"
    with pytest.raises(AmbiguousError) as e:
        open_dataset("toy-coll")
    assert e.value.choices == ["toy-single"]
    with pytest.raises(UserFixableError, match="did you mean toy-single"):
        open_dataset("toy-singel")


# ---------------------------------------------------------------- Runbook Aliases

def _runbook(checkout, name, datasets):
    folder = checkout.parent / "ws" / "personal" / name
    folder.mkdir(parents=True)
    (folder / "runbook.yaml").write_text(yaml.safe_dump({"name": name, "title": name, "datasets": datasets}))
    return folder


def test_runbook_alias(store, checkout, monkeypatch):
    rel = Path("..") / ".." / ".." / "data" / "multi"                 # relative to the Runbook folder (ws/personal/rb-test)
    folder = _runbook(checkout, "rb-test", {"kid": "toy-single", "multi": str(rel)})
    ds = open_dataset("kid", runbook="rb-test")
    assert ds.name == "kid" and ds.alias == "kid" and ds.id == "toy-single" and ds.runbook == "rb-test"
    assert open_dataset("multi", runbook="rb-test", sample="a").sample_id() == "toy-multi-a"
    # inferred from an --out path inside the Runbook folder
    assert open_dataset("kid", out=str(folder / "results" / "glom")).id == "toy-single"
    # from the environment
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "rb-test")
    assert open_dataset("kid").id == "toy-single"
    with pytest.raises(UserFixableError, match="Aliases of runbook rb-test: kid, multi"):
        open_dataset("kidd")
    with pytest.raises(UserFixableError, match="no runbook named 'missing-runbook'"):
        open_dataset("kid", runbook="missing-runbook")


# ---------------------------------------------------------------- remote Catalogs (fake HTTP) and offline

def _fake_bucket(monkeypatch, root, bucket="toy-bucket", prefix="data"):
    """Serve files under `root` as https://<bucket>.s3.amazonaws.com/<prefix>/...; 404 otherwise."""
    seen = []

    def urlopen(url, timeout=None):
        seen.append(url)
        base = f"https://{bucket}.s3.amazonaws.com/{prefix}/"
        p = Path(root) / url[len(base):] if url.startswith(base) else None
        if p is None or not p.is_file():
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return io.BytesIO(p.read_bytes())

    monkeypatch.setattr(D.urllib.request, "urlopen", urlopen)
    return seen


def test_remote_folder_probe(store, monkeypatch):
    seen = _fake_bucket(monkeypatch, store["multi"].parent)
    ds = open_dataset("https://toy-bucket.s3.amazonaws.com/data/multi/", sample="a")
    assert ds.catalog_url == "s3://toy-bucket/data/multi/multi-catalog.yaml" and ds.remote
    assert seen[0].endswith("/multi/catalog.yaml") and seen[1].endswith("/multi/multi-catalog.yaml")
    assert ds.hex_pmtiles() is None                                  # sample catalog has no pmtiles.hex
    assert ds.factor_names()[0] == "Podocyte"                          # fetched alias table
    assert str(ds.table_path(what="rgb")).startswith(str(D.paths.cache_dir() / "remote" / "toy-bucket"))


def test_offline(store, monkeypatch):
    _fake_bucket(monkeypatch, store["single"].parent)
    url = "s3://toy-bucket/data/single/catalog.yaml"
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    with pytest.raises(UserFixableError, match="CARTOAGENT_OFFLINE"):
        open_dataset(url)
    monkeypatch.delenv("CARTOAGENT_OFFLINE")
    assert open_dataset(url).model == "t12-f3"
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")                     # cached files still work
    assert open_dataset(url).id == "toy-single"
    assert D.fetch("s3://toy-bucket/data/single/other.yaml", cached_only=True) is None


def test_missing_remote_file(store, monkeypatch):
    _fake_bucket(monkeypatch, store["single"].parent)
    with pytest.raises(UserFixableError, match="HTTP 404"):
        open_dataset("s3://toy-bucket/data/single/missing.yaml")
    with pytest.raises(UserFixableError, match="no catalog.yaml or multi-catalog.yaml found"):
        open_dataset("s3://toy-bucket/data/nothing-here")


def test_no_network_is_a_failed_read_with_the_next_step(env, monkeypatch, caplog):
    """A name that cannot be looked up or a refused connection: exit 5 (a failed read), in plain words, with
    what to do. An answer of the server (HTTP 404) and a cut-off body stay exit 4."""
    import socket
    from cartoagent.errors import ToolFailure
    ref = "s3://toy-bucket/data/single/catalog.yaml"
    from cartoagent.dataset import NO_NETWORK_ADVICE as advice
    assert "Run the command once more" in advice and "do not copy a cache from another folder" in advice
    cases = [
        (urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided, or not known")),
         "the name of the server could not be looked up ([Errno 8] nodename nor servname provided, or not known)"),
        (urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")),
         "the connection was refused or blocked ([Errno 61] Connection refused)"),
        (urllib.error.URLError(PermissionError(1, "Operation not permitted")),
         "the connection was refused or blocked ([Errno 1] Operation not permitted)"),
        (TimeoutError("timed out"), "the server did not answer in time (timed out)"),
        (urllib.error.URLError("network down"), "the server could not be reached (network down)"),
    ]
    for raised, why in cases:
        def fail(url, timeout=None, raised=raised):
            raise raised
        monkeypatch.setattr(D.urllib.request, "urlopen", fail)
        with pytest.raises(D.NoNetwork) as e:
            D.fetch(ref)
        assert str(e.value) == f"cannot read {ref}: {why}. {advice}"
        assert e.value.exit_code == 5 and isinstance(e.value, ToolFailure) and isinstance(e.value, UserFixableError)
    with pytest.raises(D.NoNetwork):
        open_dataset(ref)
    # a cached copy is still used, with a warning that does not say to stop
    dest = D.remote_cache_path(ref)
    dest.parent.mkdir(parents=True)
    dest.write_text("x: 1\n")
    import os
    import time
    old = time.time() - (D.MAX_AGE_HOURS + 1) * 3600
    os.utime(dest, (old, old))
    assert D.fetch(ref) == dest
    assert "using the cached copy" in caplog.text and "Stop and tell the user" not in caplog.text
    assert D.network_failure(OSError("disk")) is None and D.network_failure(ValueError("x")) is None


def test_no_network_exit_code_and_json(run_json, env, monkeypatch):
    def fail(url, timeout=None):
        raise urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))
    monkeypatch.setattr(D.urllib.request, "urlopen", fail)
    code, payload = run_json("info", "s3://toy-bucket/data/single/catalog.yaml")
    assert code == 5 and payload["error"] == "NoNetwork"
    assert payload["message"].startswith("cannot read s3://toy-bucket/data/single/catalog.yaml: the connection was "
                                         "refused or blocked ([Errno 61] Connection refused). Run the command once more")


# ---------------------------------------------------------------- real CartoStore

@pytest.mark.network
def test_network_single(env):
    ds = open_dataset("xenium-human-kidney-igan-bull2024-20260516")
    assert ds.remote and "t12-f48" in [m["id"] for m in ds.models()]
    assert ds.n_factors("t12-f48") == 48 and ds.family("xeniumranger-cell") == "cell"
    assert str(ds.hex_pmtiles("t12-f48")).startswith("s3://cartostore/")


@pytest.mark.network
def test_network_multisample(env):
    ms = "xenium-human-kidney-igan-healthy-multisample-20260717"
    with pytest.raises(AmbiguousError) as e:
        open_dataset(ms)
    assert set(e.value.choices) == {"igan", "nondiseased"}
    ds = open_dataset(ms, sample="igan")
    assert ds.sample_id() == f"{ms}-igan" and ds.is_multi_sample
    assert "t12-f48" in [m["id"] for m in ds.models()]
    direct = open_dataset(f"{ms}-igan")
    assert direct.parent and direct.parent["id"] == ms and direct.sample == "igan"


_NET = {}


def network_ok():
    """True when CartoStore answers over HTTPS (checked once) and CARTOAGENT_OFFLINE is not set."""
    if D.offline():
        return False
    if "ok" not in _NET:
        import urllib.request
        try:
            req = urllib.request.Request(cartostore.INDEX_URL + "collections.parquet", method="HEAD")
            with urllib.request.urlopen(req, timeout=10):
                _NET["ok"] = True
        except OSError:
            _NET["ok"] = False
    return _NET["ok"]


@pytest.fixture(autouse=True)
def _skip_network(request):
    if request.node.get_closest_marker("network") and not network_ok():
        pytest.skip("no anonymous HTTPS access to CartoStore")
