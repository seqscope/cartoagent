"""cartoagent-lite's Parquet reader and model families against what cartoagent used before (ADR 0022): the built-in
reader gives pandas' rows on lite's saved index, on the index the other tests write with pandas, and (network) on
the live CartoStore index; model_family is lite's and gives the table it always gave."""

import math
import urllib.request

import pandas as pd
import pytest

from cartoagent import cartostore, dataset as D, lite
from test_dataset import _skip_network, env, store  # noqa: F401  (fixtures; _skip_network skips with no network)

LITE_INDEX = lite.folder() / "tests" / "fixtures" / "cartostore" / "index"
FILES = ("datasets.parquet", "collections.parquet")


def _plain(v):
    """A pandas cell as the built-in reader gives it: NaN and NA are None, arrays are lists."""
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if hasattr(v, "tolist"):
        v = v.tolist()
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v)):
        return None
    return v


def _same_as_pandas(data, path_or_buffer):
    cols, rows = lite.load("parquet_read").read_rows(data, engine="builtin")
    df = pd.read_parquet(path_or_buffer)
    assert cols == list(df.columns) and len(rows) == len(df)
    for i, rec in enumerate(df.to_dict("records")):
        for c in cols:
            a, b = rows[i][c], _plain(rec[c])
            assert type(a) is type(b) and a == b, (i, c, a, b)
    return len(rows), len(cols)


@pytest.mark.parametrize("name", FILES)
def test_builtin_reader_equals_pandas_on_lites_fixture(name):
    p = LITE_INDEX / name
    assert _same_as_pandas(p.read_bytes(), p) == {"datasets.parquet": (7, 24), "collections.parquet": (5, 17)}[name]


@pytest.mark.parametrize("name", FILES)
def test_builtin_reader_equals_pandas_on_a_pandas_written_index(store, name):
    p = store["index"] / name
    _same_as_pandas(p.read_bytes(), p)


def test_frames_keep_the_columns_and_missing_values_of_the_index(store):
    df = cartostore.datasets()
    raw = pd.read_parquet(store["index"] / "datasets.parquet")
    assert list(df.columns) == list(raw.columns) + ["parent"]
    assert list(cartostore.collections().columns)[-1] == "id"
    empty = cartostore.search("nothing-like-this")
    assert empty.empty and list(empty.columns) == list(df.columns)
    kind, row = cartostore.lookup("toy-single")
    for c in raw.columns:          # a row dict as a DataFrame row was: a missing text is NaN, not None
        a, b = row[c], raw[raw["id"] == "toy-single"].iloc[0][c]
        assert _plain(a) == _plain(b) and (a is None) == (b is None), (c, a, b)


def test_model_family_is_lites_and_unchanged():
    assert lite.load("datasets").LDA_ID_RE.pattern == D.LDA_ID_RE.pattern
    table = [("t12-f48", None, False, "lda"), ("t12_f48_pixel", {}, False, "lda"), ("scres10", None, False, "external"),
             ("seg", {"cells_id": "seg"}, False, "cell"), ("seg", {"kind": "cell"}, False, "cell"),
             ("seg-cell", None, False, "cell"), ("x", None, True, "cell"),
             ("sq016", {"square_id": "sq016"}, False, "square"),
             ("sq", {"kind": "square", "cells_id": "x"}, False, "square"), (None, None, False, "external"),
             ("t12-f48-p12-a6", None, False, "external")]
    for mid, entry, is_cell, want in table:
        assert D.model_family(mid, entry, is_cell) == want == lite.load("datasets").model_family(mid, entry, is_cell)


@pytest.mark.network
@pytest.mark.parametrize("name", FILES)
def test_builtin_reader_equals_pandas_on_the_live_index(name, tmp_path):
    with urllib.request.urlopen(cartostore.INDEX_URL + name, timeout=60) as r:
        data = r.read()
    p = tmp_path / name
    p.write_bytes(data)
    n_rows, n_cols = _same_as_pandas(data, p)
    assert n_rows > 10 and n_cols >= 17
