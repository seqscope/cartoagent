"""Regression tests for fixer 1: markers published mode (--neighbors / --min-count / --dry-run),
`groups show --dry-run`, and strict JSON from `compare-models` when nothing matches."""

import json
from pathlib import Path

import pytest

from test_cmd_compare import cache, fake_models  # noqa: F401  (fixtures)
from test_cmd_stats import env, single  # noqa: F401  (fixtures)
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


def test_markers_published_records_ignored_min_count(single, run_json):
    out = single.parent / "out" / "mc"
    code, res = run_json("markers", str(single), "-m", "t12-f3", "--min-count", "50", "--min-gene-total", "5",
                         "-o", str(out))
    assert code == 0, res
    assert res["result"]["ignored_options"] == ["--min-gene-total", "--min-count"]
    prov = json.loads(Path(f"{out}.markers.provenance.json").read_text())
    assert prov["notes"]["ignored_options"] == ["--min-gene-total", "--min-count"]
    code, res = run_json("markers", str(single), "-m", "t12-f3", "-o", str(single.parent / "out" / "plain"))
    assert code == 0 and res["result"]["ignored_options"] == []


def test_markers_published_dry_run_writes_nothing(single, run_json):
    out = single.parent / "out" / "dry"
    code, res = run_json("--dry-run", "markers", str(single), "-m", "t12-f3", "-o", str(out))
    assert code == 0, res
    assert res["result"]["dry_run"] is True
    assert not Path(f"{out}.markers.tsv").exists()
    assert not Path(f"{out}.markers.provenance.json").exists()


# ---------------------------------------------------------------- groups show --dry-run

def test_groups_show_dry_run_writes_nothing(run_json, store, tmp_path):
    gfile = tmp_path / "g.tsv"
    gfile.write_text("layer\tlabel\tgroup\nt12-f3\t0\tPodo\n")
    out = tmp_path / "gs" / "toy"
    code, p = run_json("--dry-run", "groups", "show", "-d", "toy-single", str(gfile), "-l", "t12-f3",
                       "-o", str(out))
    assert code == 0, p
    assert p["result"]["path"] is None and p["result"]["provenance"] is None
    assert not Path(f"{out}.groups.resolved.tsv").exists()
    code, p = run_json("groups", "show", "-d", "toy-single", str(gfile), "-l", "t12-f3", "-o", str(out))
    assert code == 0 and Path(f"{out}.groups.resolved.tsv").exists() and p["result"]["provenance"]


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
