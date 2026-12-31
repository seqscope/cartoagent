"""The Expansion factor in `plot panel` (one tissue scale for images of different platforms) and the public ROI
feature reader."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cartoagent import roi as roimod

def _png(path, size, sidecar):
    Image.fromarray((np.random.default_rng(0).random((size[1], size[0], 3)) * 255).astype("uint8")).save(path)
    Path(f"{path}.json").write_text(json.dumps(sidecar))
    return str(path)


def test_panel_sizes_and_scale_bar_in_tissue_um(tmp_path, run_json):
    # an expansion-3 draw: 60 px at 5 Catalog units/px = 300 Catalog units = 100 tissue µm
    a = _png(tmp_path / "sx.png", (60, 60), {"um_per_px": 5, "bounds": [0, 0, 300, 300], "expansion": 3,
                                            "tissue_um_per_px": 5 / 3, "um_per_px_units": "catalog"})
    # the same tissue width on a platform without expansion
    b = _png(tmp_path / "xe.png", (60, 60), {"um_per_px": 5 / 3, "bounds": [0, 0, 100, 100]})
    code, res = run_json("plot", "panel", a, b, "-o", str(tmp_path / "p"))
    assert code == 0, res
    r = res["result"]
    m = r["images"]
    assert m[0]["expansion"] == 3 and m[1]["expansion"] == 1
    assert m[0]["panel_mm"] == pytest.approx(m[1]["panel_mm"])        # one tissue scale for both
    assert r["scale_bar_um"] <= 100                                   # tissue µm, not Catalog units
    assert any("Expansion factors" in w for w in res["warnings"])


def test_iter_features_keeps_duplicate_titles(tmp_path):
    sq = [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]
    doc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"title": "A"}, "geometry": {"type": "Polygon", "coordinates": sq}},
        {"type": "Feature", "properties": {"title": "A"}, "geometry": {"type": "Polygon", "coordinates": sq}}]}
    f = tmp_path / "r.geojson"
    f.write_text(json.dumps(doc))
    feats = list(roimod.iter_features(f))
    assert [n for n, _g, _p in feats] == ["A", "A"]
    assert len(roimod.load_rois(f)) == 1                               # load_rois merges them
    assert len(roimod.polygons(roimod.load_rois(f)[0].geom)) >= 1
