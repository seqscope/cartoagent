"""Regression tests of command fixes: `markers` in published mode refuses --neighbors, `compare-models` writes
strict JSON when nothing matches, and `de samples -r SAMPLE=path` accepts the Sample spellings --samples accepts
(the multi-catalog key or the Sample's own Dataset id)."""

import json
from pathlib import Path

import pytest

from cartoagent.commands import de as DE
from cartoagent.errors import UserFixableError
from test_cmd_compare import cache, fake_models  # noqa: F401  (fixtures)
from test_cmd_stats import _roi, env, fake_punkst, multi, single  # noqa: F401  (fixtures)
from test_dataset import store  # noqa: F401  (fixture)


def _strict(payload):
    """Re-serialize with allow_nan=False: raises on NaN / Infinity anywhere in the --json payload."""
    return json.dumps(payload, allow_nan=False)


# ---------------------------------------------------------------- markers (published mode)

def test_markers_published_rejects_neighbors(single, run_json):
    out = single.parent / "out" / "nb"
    code, res = run_json("markers", str(single), "-m", "t12-f3", "--neighbors", "3", "-o", str(out))
    assert code == 4 and "--neighbors" in res["message"] and "--roi" in res["message"]
    assert not Path(f"{out}.markers.tsv").exists()


# ---------------------------------------------------------------- compare-models: strict JSON

def test_compare_models_no_match_is_strict_json(fake_models, tmp_path, run_json, capsys):
    o = tmp_path / "cmp" / "none"
    code, js = run_json("compare-models", "--a", "dsA:t1-f4", "--b", "dsB:t1-f5", "--no-plot",
                        "--min-similarity", "1.01", "-o", str(o))
    assert code == 0, js
    r = js["result"]
    assert r["matched"] == [] and r["median_matched_similarity"] is None
    _strict(js)
    _strict(json.loads(Path(f"{o}.compare-models.provenance.json").read_text()))


# ---------------------------------------------------------------- de samples: the Sample spellings of -r

def test_parse_sample_rois_aliases(tmp_path):
    r = _roi(tmp_path / "box.geojson", 0, 0, 10, 10, "box")
    aliases = {"m-a": "a", "m-b": "b"}
    out = DE._parse_sample_rois([f"m-a={r}", f"b={r}"], ["a", "b"], aliases)
    assert list(out) == ["a", "b"]
    with pytest.raises(UserFixableError, match="several ROIs"):
        DE._parse_sample_rois([f"m-a={r}", f"a={r}"], ["a", "b"], aliases)
    with pytest.raises(UserFixableError, match="not one of a, b"):
        DE._parse_sample_rois([f"m-c={r}"], ["a", "b"], aliases)


def test_de_samples_roi_by_dataset_id(multi, fake_punkst, run_json):  # noqa: F811
    a = _roi(multi.parent / "ra.geojson", 10, 10, 30, 30, "ra")
    b = _roi(multi.parent / "rb.geojson", 50, 10, 70, 30, "rb")
    out = multi.parent / "out" / "ids"
    # --samples by Dataset id, -r by the same Dataset ids
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--samples", "toy-multi-a,toy-multi-b",
                         "-r", f"toy-multi-a={a}", "-r", f"toy-multi-b={b}", "-o", str(out))
    assert code == 0, res
    assert res["result"]["samples"] == ["a", "b"]
    rows = Path(f"{out}.contrast.tsv").read_text().splitlines()
    assert rows[1].endswith("\ta\t-1") and rows[2].endswith("\tb\t1")
    # mixed: --samples by key, -r by Dataset id
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--samples", "a,b",
                         "-r", f"toy-multi-a={a}", "-r", f"b={b}", "-o", str(multi.parent / "out" / "mix"))
    assert code == 0, res
    # an unknown Sample still fails with the keys listed
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "-r", f"toy-multi-c={a}", "-r", f"b={b}",
                         "-o", str(multi.parent / "out" / "bad"))
    assert code == 4 and "not one of a, b" in res["message"]
