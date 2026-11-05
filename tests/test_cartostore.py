"""CartoStore index: search, lookup, cache refresh and offline use (synthetic index; network tests marked)."""

import io
import logging
import os
import urllib.error

import pytest

from cartoagent import cartostore, dataset as D
from cartoagent.errors import UserFixableError
from test_dataset import _skip_network, env, store  # noqa: F401  (fixtures)


def test_search_filters(store):
    assert list(cartostore.search("kidney")["id"]) == ["toy-single", "toy-multi-a", "toy-multi-b"]
    assert list(cartostore.search("toy multi")["id"]) == ["toy-multi-a", "toy-multi-b"]   # every word
    assert list(cartostore.search(disease="igan")["id"]) == ["toy-single"]
    assert list(cartostore.search(multisample=True)["id"]) == ["toy-multi-a", "toy-multi-b"]
    assert list(cartostore.search(multisample=False)["id"]) == ["toy-single"]
    assert list(cartostore.search(collection="toy-multi")["id"]) == ["toy-multi-a", "toy-multi-b"]
    assert list(cartostore.search("kidney", limit=1)["id"]) == ["toy-single"]
    assert cartostore.search("nothing-like-this").empty


def test_lookup_and_catalog_url(store):
    kind, row = cartostore.lookup("toy-multi")
    assert kind == "multisample" and list(row["datasets"]) == ["toy-multi-a", "toy-multi-b"]
    assert cartostore.lookup("toy-coll")[0] == "collection"
    assert cartostore.lookup("toy-single")[0] == "dataset" and cartostore.lookup("nope") is None
    assert cartostore.catalog_url("toy-single") == str(store["single"]) + "/catalog.yaml"
    assert cartostore.catalog_url("toy-multi").endswith("multi-catalog.yaml")
    assert cartostore.catalog_url("toy-coll") is None
    assert list(cartostore.multisample_datasets()["id"]) == ["toy-multi"]
    assert cartostore.datasets().set_index("id").loc["toy-multi-a", "parent"] == "toy-multi"
    assert cartostore.close_matches("toy-mult")[:1] == ["toy-multi-a"]


def _serve_index(monkeypatch, folder, calls):
    def urlopen(url, timeout=None):
        calls.append(url)
        p = folder / url.rsplit("/", 1)[1]
        if not p.is_file():
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return io.BytesIO(p.read_bytes())
    monkeypatch.setattr(D.urllib.request, "urlopen", urlopen)


def test_remote_index_cache_and_offline(store, monkeypatch, caplog):
    calls = []
    _serve_index(monkeypatch, store["index"], calls)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", "https://toy-index.s3.amazonaws.com/metadb/")
    assert cartostore.lookup("toy-single")[0] == "dataset"
    n = len(calls)
    cartostore.lookup("toy-single")                               # fresh cache: no new request
    assert len(calls) == n
    cached = D.remote_cache_path("https://toy-index.s3.amazonaws.com/metadb/datasets.parquet")
    assert cached.is_file()
    old = cached.stat().st_mtime - 2 * 24 * 3600
    os.utime(cached, (old, old))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")                  # stale + offline: cached copy, warning
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        assert len(cartostore.datasets()) == 3
    assert "offline" in caplog.text and len(calls) == n
    monkeypatch.delenv("CARTOAGENT_OFFLINE")
    cartostore.datasets()                                         # stale + online: refreshed
    assert len(calls) > n
    cached.unlink()
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    with pytest.raises(UserFixableError, match="not cached"):
        cartostore.datasets()


@pytest.mark.network
def test_network_index(env):
    kind, row = cartostore.lookup("xenium-human-kidney-igan-healthy-multisample-20260717")
    assert kind == "multisample" and row["multisample"].endswith("multi-catalog.yaml")
    hits = cartostore.search("kidney igan", multisample=True)
    assert "xenium-human-kidney-igan-healthy-multisample-20260717-igan" in set(hits["id"])
