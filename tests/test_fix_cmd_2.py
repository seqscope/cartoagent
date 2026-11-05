"""Regression tests for fixer 2: `de samples -r SAMPLE=path` accepts the Sample spellings --samples accepts
(the multi-catalog key or the Sample's own Dataset id)."""
from pathlib import Path

import pytest

from cartoagent.commands import de as DE
from cartoagent.errors import UserFixableError
from test_cmd_stats import _roi, env, fake_punkst, multi  # noqa: F401  (fixtures)
from test_dataset import _skip_network  # noqa: F401  (autouse fixture: skips network tests offline)

MULTI = "xenium-human-kidney-igan-healthy-multisample-20260717"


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


@pytest.mark.network
def test_de_samples_roi_by_dataset_id_real(tmp_path, run_json):
    box = _roi(tmp_path / "box.geojson", 800, 3900, 1100, 4200, "box")
    code, res = run_json("--dry-run", "de", "samples", MULTI, "-m", "t12-f48",
                         "--samples", f"{MULTI}-igan,{MULTI}-nondiseased",
                         "-r", f"{MULTI}-igan={box}", "-r", f"{MULTI}-nondiseased={box}", "-o", str(tmp_path / "x"))
    assert code == 0, res
    assert res["result"]["samples"] == ["igan", "nondiseased"]
