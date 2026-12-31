"""Figure-command fixes after the review of six agent runs: `crosstab -a/-b`, `crosstab --pool` and its agreement
numbers, and `plot panel` with images that carry a scale bar and repeated `--titles`.

Offline: the toy-single Catalog with a fake molecule table (test_cmd_tables) and synthetic tables and images
(test_cmd_plot)."""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cartoagent import nb, stats
from cartoagent.commands import plot as C
from test_cmd_tables import _read, fake  # noqa: F401  (fixture)
from test_dataset import _skip_network, env, store  # noqa: F401  (fixtures)


# ---------------------------------------------------------------- crosstab: -a / -b, --pool, agreement

def test_crosstab_short_options_from_a_notebook_step(run_json, fake):
    words = nb._option_args({"a": "t12-f3", "b": "seg-cell"})
    assert words == ["-a", "t12-f3", "-b", "seg-cell"]
    code, p = run_json("crosstab", "-d", "toy-single", "-r", fake["roi"], *words, "--no-pvalue",
                       "-o", str(fake["out"] / "s"))
    assert code == 0, p
    assert (p["result"]["a"], p["result"]["b"]) == ("t12-f3", "seg-cell")


def test_crosstab_pool_equals_sum_of_roi_tables(run_json, fake):
    base = ["crosstab", "-d", "toy-single", "-r", fake["roi"], "-a", "t12-f3", "-b", "seg-cell", "--no-pvalue"]
    code, p = run_json(*base, "-o", str(fake["out"] / "each"))
    assert code == 0, p
    code, q = run_json(*base, "--pool", "both", "-o", str(fake["out"] / "pool"))
    assert code == 0, q
    each = _read(f"{fake['out'] / 'each'}.crosstab.tsv")
    pool = _read(f"{fake['out'] / 'pool'}.crosstab.tsv")
    assert set(each["roi"]) == {"r1", "r2"} and set(pool["roi"]) == {"both"}
    want = each.groupby(["K_a", "K_b"])["joint"].sum()
    got = pool.set_index(["K_a", "K_b"])["joint"]
    assert got.reindex(want.index, fill_value=0.0).to_numpy() == pytest.approx(want.to_numpy())
    assert got.sum() == pytest.approx(want.sum())
    # expected and the shares are those of the pooled table, not sums of the per-ROI ones
    rs, cs, tot = got.groupby("K_a").sum(), got.groupby("K_b").sum(), got.sum()
    r = pool.set_index(["K_a", "K_b"])
    assert r.at[(0, 0), "expected"] == pytest.approx(rs[0] * cs[0] / tot)
    assert r.at[(0, 0), "frac_of_a"] == pytest.approx(got[(0, 0)] / rs[0])
    assert q["result"]["pool"] == "both" and q["result"]["pooled_rois"] == ["r1", "r2"]
    prov = json.loads((fake["out"] / "pool.crosstab.provenance.json").read_text())
    assert prov["params"]["pool"] == "both" and prov["params"]["pool_duplicates_dropped"] == 0
    (s,) = q["result"]["summary"]
    assert s["roi"] == "both" and 0 < s["nmi"] <= 1 and s["ari"] is not None
    code, e = run_json(*base, "--pool", "x", "--samples", "a,b", "--pool-samples", "y", "-o", str(fake["out"] / "e"))
    assert code == 4 and "--pool" in e["message"]


def test_table_agreement():
    same = stats.table_agreement([[5, 0, 0], [0, 7, 0], [0, 0, 3]])
    assert same["nmi"] == pytest.approx(1.0) and same["ari"] == pytest.approx(1.0) and same["n"] == 15
    indep = stats.table_agreement(np.outer([10, 20, 30], [5, 15]))
    assert indep["nmi"] == pytest.approx(0.0, abs=1e-12) and abs(indep["ari"]) < 0.01
    # against the usual definitions on a small table of hard labels
    t = np.array([[3, 1], [1, 3], [0, 2]], float)
    a = np.repeat([0, 0, 1, 1, 2], [3, 1, 1, 3, 2])
    b = np.repeat([0, 1, 0, 1, 1], [3, 1, 1, 3, 2])
    from cartoagent.modelqc import adjusted_rand
    got = stats.table_agreement(t)
    assert got["ari"] == pytest.approx(adjusted_rand(a, b))
    p = t / t.sum()
    pa, pb = p.sum(1), p.sum(0)
    mi = sum(p[i, j] * math.log(p[i, j] / (pa[i] * pb[j])) for i in range(3) for j in range(2) if p[i, j] > 0)
    h = lambda q: -sum(x * math.log(x) for x in q)   # noqa: E731
    assert got["nmi"] == pytest.approx(2 * mi / (h(pa) + h(pb)))
    one = stats.table_agreement([[4, 6]])                    # one label on a side: no agreement number
    assert math.isnan(one["nmi"]) and math.isnan(one["ari"])
    assert math.isnan(stats.table_agreement([[0, 0], [0, 0]])["nmi"])


# ---------------------------------------------------------------- plot panel: own scale bars, repeated --titles

def _images(tmp_path, bars):
    out = []
    for i, bar in enumerate(bars):
        png = tmp_path / f"map{i}.png"
        Image.fromarray((np.random.default_rng(i).random((60, 80, 3)) * 255).astype("uint8")).save(png)
        side = {"um_per_px": 0.5, "bounds": [100, 200, 140, 230]}
        if bar:
            side["scalebar"] = {"tissue_um": 10.0, "units": 10.0}
        Path(f"{png}.json").write_text(json.dumps(side))
        out.append(str(png))
    return out


def test_panel_skips_its_bar_on_images_that_carry_one(tmp_path, run_json):
    imgs = _images(tmp_path, (True, True))
    code, res = run_json("plot", "panel", *imgs, "-o", str(tmp_path / "p"))
    assert code == 0, res
    r = res["result"]
    assert r["scale_bar_um"] is None and [Path(q).name for q in r["images_with_own_scale_bar"]] == ["map0.png",
                                                                                                    "map1.png"]
    # one image without a bar: the panel's bar goes there, not on the last image
    imgs = _images(tmp_path, (False, True))
    code, res = run_json("plot", "panel", *imgs, "-o", str(tmp_path / "q"))
    assert code == 0 and res["result"]["scale_bar_um"] == 10
    assert [Path(q).name for q in res["result"]["images_with_own_scale_bar"]] == ["map1.png"]


def test_panel_reads_the_bar_from_an_older_draw_record(tmp_path):
    (png,) = _images(tmp_path, (False,))
    assert C.image_scale(png)["scalebar"] is None
    (tmp_path / "maps.factors.provenance.json").write_text(json.dumps(
        {"notes": {"images": [{"path": "results/map0.png", "scalebar": {"tissue_um": 50.0, "units": 50.0}}]}}))
    assert C.image_scale(png)["scalebar"] == {"tissue_um": 50.0, "units": 50.0}


def test_panel_titles_repeated_keep_commas(tmp_path, run_json):
    imgs = _images(tmp_path, (False, False))
    code, res = run_json("plot", "panel", *imgs, "--titles", "Genes A, B, C", "--titles", "Cells", "-o",
                         str(tmp_path / "r"))
    assert code == 0, res
    assert res["result"]["titles"] == ["Genes A, B, C", "Cells"]
    code, res = run_json("plot", "panel", *imgs, "--titles", "one,two", "-o", str(tmp_path / "s"))
    assert code == 0 and res["result"]["titles"] == ["one", "two"]
    code, res = run_json("plot", "panel", *imgs, "--titles", "Genes A, B, C,Cells", "-o", str(tmp_path / "t"))
    assert code == 4 and "once per image" in res["message"]


def test_draw_sidecar_notes_the_scale_bar():
    src = Path(C.__file__).with_name("draw.py").read_text()
    assert 'extra["scalebar"] = info["scalebar"]' in src
