"""cartoagent.sections is a thin layer over cartoagent_lite.sections (ADR 0022 step 3): every function is lite's, lite's
errors come out as cartoagent's exit-4 errors with the same text, and the review figure is lite's drawing in
cartoagent's figure style. Synthetic data only.
"""

import pickle
from pathlib import Path

import numpy as np
import pytest

from cartoagent import lite, sections as sc
from cartoagent.errors import UserFixableError

ls = lite.load("sections")


def test_wrapped_functions_are_lite_functions():
    for name in sc.SHARED:
        f = getattr(sc, name)
        assert f.__wrapped__ is getattr(ls, name), name
        assert f.__module__ == "cartoagent.sections", name
    assert pickle.loads(pickle.dumps(sc.identify)) is sc.identify
    for name in ("DetectParams", "PARAM_DOCS", "POINT_KEYS", "VALLEY_KEYS", "HEXAGON_KEYS", "GEOM", "EXCLUDED",
                 "REVIEW_COLS", "MOD"):
        assert getattr(sc, name) is getattr(ls, name), name


def test_lite_errors_become_cartoagent_errors():
    with pytest.raises(sc.SectionsError) as e:
        sc.build_catalog([], [])
    assert type(e.value) is sc.SectionsError and str(e.value) == "no sections to catalog"
    assert isinstance(e.value, UserFixableError) and isinstance(e.value, ValueError) and e.value.exit_code == 4

    none = sc.DetectParams(**{k: None for k in sc.DetectParams.__dataclass_fields__})
    with pytest.raises(sc.MissingParam) as e:
        sc.identify(25.0, none, density=np.ones((4, 4)))
    m = e.value
    assert (m.key, m.arg, m.module) == ("detect_min_count", "DetectParams.min_count", "sections")
    assert str(m) == ("missing value sections.detect_min_count (DetectParams.min_count): no default, because a value "
                      "tuned on one dataset is not a default for another; pass it explicitly")
    assert isinstance(m, UserFixableError) and m.exit_code == 4
    back = pickle.loads(pickle.dumps(m))
    assert type(back) is sc.MissingParam and str(back) == str(m)

    with pytest.raises(sc.MissingParam) as e:
        sc.count_valley(np.arange(1, 50))
    assert (e.value.key, e.value.arg) == ("count_valley_bins", "bins")

    one_group = np.random.default_rng(0).integers(20, 30, (40, 40))
    with pytest.raises(sc.NoFloor, match="--min-count-auto: one count group") as e:
        sc.floor_from_valley(one_group, bins=200, sigma=2.0, min_peak=0.05, depth=0.5)
    assert isinstance(e.value, sc.SectionsError) and e.value.exit_code == 4


def test_thin_file_holds_no_detection_code():
    src = Path(sc.__file__).read_text()
    assert len(src.splitlines()) < 200
    assert "ndimage" not in src and "cKDTree" not in src
    assert "cartoops" not in src and "import profiles" not in src and "from_profile" not in src


def test_write_detection_uses_cartoagents_review_figure(tmp_path, monkeypatch):
    d = np.zeros((40, 80), int)
    d[5:20, 5:25] = 9
    d[5:20, 50:70] = 9
    p = sc.DetectParams(min_count=1, open_px=0, close_px=0, fill_holes=True, erode_px=0, min_area_um2=1000.0,
                        row_gap_um=400.0, extent_thresh=None, core_ratio=None, merge_gap_um=0, merge_min_jump=None,
                        merge_diameter_um=None, merge_touch_um=None, merge_size_frac=None, merge_max_area_mult=None,
                        merge_frag_reach_um=None, merge_absorb_frac=None)
    res = sc.detect(25.0, p, density=d)
    calls = []

    def record(comp, sec, um, png, title="", ids=None):
        calls.append((png, title, ids))
        Path(png).write_bytes(b"png")
        return png
    monkeypatch.setattr(sc, "review_figure", record)
    out = tmp_path / "res" / "det"
    paths = sc.write_detection(res, out, 25.0, title="t")
    assert calls == [(f"{out}.review.png", "t", ["S01", "S02"])]
    assert paths["sections"] == f"{out}.sections.tsv" and Path(paths["fixture"]).is_file()
    # the real figure: cartoagent's style, lite's drawing, a section id with no pixel skipped
    monkeypatch.undo()
    sec = np.where(res["sections"] == 2, 3, res["sections"])
    png = sc.review_figure(res["components"], sec, 25.0, tmp_path / "fig.png")
    assert Path(png).stat().st_size > 0
