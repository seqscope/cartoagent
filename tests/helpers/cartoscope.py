"""A toy single-sample Catalog served as an s3:// Catalog (offline), for tests that need a CartoScope launch URL.

Shared by tests/test_cartoscope.py and other test modules (the `bucket` fixture, S3_CATALOG and the CFG reader of a
rendered browser script), so no test module imports another for them. A test module that needs the fixture
imports it by name (`from helpers.cartoscope import bucket  # noqa: F401`).

https://toy-bucket.s3.amazonaws.com/<key> is served from a temporary folder by a patched urlopen, and the CartoStore
index (CARTOAGENT_INDEX_URL) is a local parquet pair. No network, no AWS credentials.
"""

import io
import json
import urllib.error

import pandas as pd
import pytest

from helpers.catalogs import make_single

BUCKET = "toy-bucket"
HOST = f"https://{BUCKET}.s3.amazonaws.com/"
S3_CATALOG = f"s3://{BUCKET}/data/single/catalog.yaml"


@pytest.fixture
def bucket(tmp_path, monkeypatch):
    """The toy Catalog served at S3_CATALOG, and a one-row CartoStore index. -> {root, single}."""
    from cartoagent import dataset as D
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION"):
        monkeypatch.delenv(v, raising=False)
    root = tmp_path / "bucket"
    single = make_single(root / "data" / "single", id_="toy-single")
    idx = tmp_path / "metadb"
    idx.mkdir()
    pd.DataFrame([{"id": "toy-single", "name": "Toy", "platform": "Xenium-V1", "uri": f"s3://{BUCKET}/data/single",
                   "yaml": "catalog.yaml", "collection": "toy", "collections": ["toy"], "description": "a toy",
                   "tissue": "kidney", "organism": "Human", "disease": "normal"}]).to_parquet(idx / "datasets.parquet")
    pd.DataFrame([{"collection": "toy", "multisample": None, "name": "Toy", "datasets": ["toy-single"],
                   "description": "d", "N_datasets": "1", "platform": "Xenium-V1", "tissue": "kidney"}]
                 ).to_parquet(idx / "collections.parquet")
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(idx))

    def urlopen(url, timeout=None):
        url = getattr(url, "full_url", url)
        if not url.startswith(HOST):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        p = root / url[len(HOST):]
        if not p.is_file():
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return io.BytesIO(p.read_bytes())
    monkeypatch.setattr(D.urllib.request, "urlopen", urlopen)
    return {"root": root, "single": single}


def script_cfg(text):
    """The `const CFG = {...}` object of a rendered browser script."""
    head = text.split("const CFG = ", 1)[1]
    cfg, _ = json.JSONDecoder().raw_decode(head)
    return cfg
