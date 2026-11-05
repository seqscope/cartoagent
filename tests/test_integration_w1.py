"""Cross-package wiring added when wave 1 was integrated: Expansion factor in `plot panel` and `info`, group
members in `draw --groups` legends, the public ROI feature reader, and mapping Aliases in report specs."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from cartoagent import groups as G, roi as roimod
from cartoagent.commands import draw as Dr, info as I, report as R

GROUPS = ("group\tcolor\torder\tbackground\nMacrophage\t#d4a6ff\t1\tfalse\nAll other\t#a6a6a6\t2\ttrue\n\n"
          "layer\tlabel\tgroup\nt12-f5\t0\tMacrophage\nt12-f5\t1\tMacrophage\n*\t*\tAll other\n")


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


def test_group_legend_rows_carry_members(tmp_path):
    p = tmp_path / "g.groups.tsv"
    p.write_text(GROUPS)
    g = G.load_groups(p)
    lay = SimpleNamespace(id="t12-f5", names={0: "Mac A", 1: "Mac B", 2: "Fibro"}, n_labels=3)
    _, legend = Dr.group_colors(g, lay)
    rows = Dr.group_legend_extra(g, lay, [{"image": "x.png", "layer": lay.id, "K": k, "name": n, "color": h}
                                          for k, n, h in legend])
    by = {r["name"]: r for r in rows}
    assert by["Macrophage"]["members"] == "0,1" and by["Macrophage"]["background"] is False
    assert by["All other"]["members"] == "" and by["All other"]["background"] is True


def test_info_text_shows_expansion_and_context():
    d = {"name": "sx", "catalog": "c.yaml", "multi_sample_dataset": None, "sample": "s", "multi_sample": False,
         "cell_model": None, "cell_models": [], "model": "m", "models": [], "bbox": [0, 0, 300, 300],
         "platform": "Seq-Scope-X", "expansion": {"factor": 3.0, "source": "platform Seq-Scope-X"},
         "organism": "mouse", "tissue": "liver", "layers": [], "assets": {}}
    text = I._fmt_text(d)
    assert "expansion 3x (platform Seq-Scope-X): coordinates are tissue um x 3" in text
    assert "organism mouse   tissue liver" in text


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


def test_report_context_lines_read_mapping_alias():
    meta = {"datasets": {"liver": {"ref": "seqscopex-liver", "expansion": 3}, "kid": "kidney-id"}}
    text = R._context_lines(meta, None)
    assert "`seqscopex-liver`" in text and "`kidney-id`" in text and "expansion" not in text
