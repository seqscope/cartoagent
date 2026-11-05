import json
import math

import numpy as np

from cartoagent import tools


def test_json_safe_replaces_non_finite():
    obj = {"a": float("nan"), "b": [1.0, float("inf"), np.float32("nan")], "c": np.float64(2.5), "d": "x"}
    out = tools.json_safe(obj)
    assert out == {"a": None, "b": [1.0, None, None], "c": 2.5, "d": "x"}
    json.dumps(out, allow_nan=False)


def test_provenance_is_strict_json(tmp_path):
    p = tools.write_provenance(tmp_path / "x", params={"coverage": math.nan})
    assert json.loads(p.read_text())["params"]["coverage"] is None
