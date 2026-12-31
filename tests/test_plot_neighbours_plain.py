"""`cartoagent plot neighbours`, the default figure: one plain dot plot (commands/_plot/neighbours.py draw_plain),
and each earlier behaviour reached by its option.

One panel, a dot in every cell with a share, the diagonal coloured by the self fold (grey without one), row names
with the label's share, column names at 45 degrees, the size key and the colour bar at the right and no other text.
Offline, on the small tables of tests/test_plot_neighbours_more.py (five labels, three regions, folds chosen by
hand); what was drawn is read from the figure's own text and patch objects.
"""

import json
import math

import matplotlib.colors as mcolors
import numpy as np
import pytest

from cartoagent.commands._plot import neighbours as NB
from test_plot_neighbours_more import (FOLDS, LABELS, SELF, SHARE, contacts, drawn, same_color, seen,  # noqa: F401
                                       write)

ONE = ("--order", "given", "--min-share", "0", "--roi", "R1")


def texts(fig):
    """{gid: [text objects]} of the main axes, and the tick labels of the colour bar."""
    by = {}
    for t in fig.axes[0].texts:
        by.setdefault((t.get_gid() or "").split(":")[0] + ":" + ":".join((t.get_gid() or "").split(":")[1:2]), []
                      ).append(t)
    return by, [t.get_text() for t in fig.axes[1].get_xticklabels()]


def key_dots(fig):
    return {float(p.get_gid().split(":")[1]): p for p in fig.axes[0].patches
            if (p.get_gid() or "").startswith("key-dot:")}


def test_default_is_one_plain_panel_with_two_keys_at_the_right(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    code, p = run_json("plot", "neighbours", ct, *ONE, "-o", str(tmp_path / "a"))
    assert code == 0, p
    res, info, fig = p["result"], seen["info"], seen["fig"]
    assert res["bands"] == ["15"] and info["layout"] == "plain"
    assert (info["panel_cols"], info["panel_rows"]) == (1, 1) and res["rows"] == res["cols"] == LABELS
    d = drawn(tmp_path / "a")
    assert len(d) == 25 and set(d["panel"]) == {"15 µm disk"}
    # a dot in every cell with a share, the diagonal too; no frame, no mark, nothing else
    assert set(seen["cells"]) == {(0, a, b) for a in LABELS for b in LABELS}
    assert not seen["frames"] and not seen["marks"] and info["key"] == [] and info["notes"] == []
    dmax = info["dot_max_mm"]
    assert dmax == pytest.approx(0.95 * info["cell_mm"][0], abs=1e-3) and info["size_max"] == 1.0
    for (_, a, b), (kind, fc, rad) in seen["cells"].items():
        r = d[(d["a"] == a) & (d["b"] == b)].iloc[0]
        assert kind == ("self fold" if a == b else "dot")
        # area ~ the square root of the share, 100% filling the cell: the scale of `plot crosstab --style dot`
        assert rad == pytest.approx(dmax * r["row_share"] ** 0.25 / 2, rel=1e-4)
        # colour = the log2 fold clipped at +-2: the self fold on the diagonal, the pair's fold elsewhere
        fold = SELF[a] if a == b else FOLDS.get((a, b), FOLDS.get((b, a), (1.0,)))[0]
        assert same_color(fc, math.log2(fold)), (a, b)
    assert same_color(seen["cells"][(0, "0", "0")][1], 2.0)               # x5 is beyond the limit: the end colour
    assert max(v[2] for k, v in seen["cells"].items() if k[1] == k[2]) == max(v[2] for v in seen["cells"].values())
    # ---- the text on the figure: names, one small title, the two keys; nothing else
    by, ticks = texts(fig)
    rows = [t.get_text() for t in by["row-name:0"] + by["row-name:1"] + by["row-name:2"] + by["row-name:3"]
            + by["row-name:4"]]
    assert rows == [f"{k} L{k} ({100 * SHARE[k]:.1f}%)" for k in LABELS]
    cols = [t for k in LABELS for t in by[f"col-name:{k}"]]
    assert [t.get_text() for t in cols] == [f"{k} L{k}" for k in LABELS]
    assert all(t.get_rotation() == 45 and t.get_ha() == "right" for t in cols) and info["col_rotation"] == 45
    assert [t.get_text() for t in by["panel-title:0"]] == ["15 µm disk, R1"]
    assert by["panel-title:0"][0].get_fontsize() < 6.5 and by["panel-title:0"][0].get_fontweight() == "normal"
    assert [t.get_text() for t in by["key:size-title"]] == ["Neighbour share (%)"]
    assert [t.get_text() for t in by["key:size"]] == info["size_key"] == ["5%", "20%", "50%"]
    assert [t.get_text() for t in by["key:bar-title"]] == ["log$_2$ fold"]
    assert ticks == ["≤−2", "0", "≥2"] and "-" not in "".join(ticks)       # true minus signs
    assert len(fig.axes[0].texts) == 5 + 5 + 1 + 1 + 3 + 1 and len(fig.axes) == 2
    assert set(seen["texts"]) == set(rows) | {t.get_text() for t in cols} | {
        "15 µm disk, R1", "Neighbour share (%)", "5%", "20%", "50%", "log$_2$ fold"}
    # ---- both keys are at the right of the panel, the size key above the colour bar
    right = max(p.center[0] + p.radius for p in fig.axes[0].patches if (p.get_gid() or "").startswith("cell:"))
    key = by["key:size-title"] + by["key:size"] + by["key:bar-title"]
    assert all(t.get_position()[0] > right + 2 for t in key)
    bar = fig.axes[1].get_position()
    W, H = seen["size"]
    assert bar.x0 * W > right + 2 and bar.width * W == pytest.approx(NB.BAR_MM[0], abs=0.01)
    assert by["key:size-title"][0].get_position()[1] < by["key:bar-title"][0].get_position()[1] < (1 - bar.y1) * H
    assert (1 - bar.y0) * H < H - 1 and W < 80
    # ---- the key dots are drawn in the scale of the panel
    kd = key_dots(fig)
    assert sorted(kd) == [0.05, 0.2, 0.5] == info["size_steps"]
    for share, patch in kd.items():
        assert patch.radius == pytest.approx(dmax * share ** 0.25 / 2, rel=1e-6)
        assert patch.radius == pytest.approx(NB.dot_mm(share, 1.0, dmax, "sqrt") / 2)
        assert patch.center[0] > right + 2
    assert mcolors.to_hex(kd[0.5].get_facecolor()) == "#9e9e9e"
    # ---- the Record and the table
    par = json.loads((tmp_path / "a.neighbours.plot.provenance.json").read_text())["params"]
    assert par["layout"] == "plain" and par["vlim"] == 2.0 and par["size_scale"] == "sqrt"
    assert par["label_mode"] == "members:name" and par["row_share"] == "region" and par["diagonal_null"] == "labelling"
    assert set(d[d["a"] == d["b"]]["null"]) == {"labelling"} and d["label_a"].iloc[0] == "0 L0"


def test_a_table_without_self_rows_has_a_grey_diagonal_of_true_size(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=False))
    code, p = run_json("plot", "neighbours", ct, *ONE, "-o", str(tmp_path / "a"))
    assert code == 0, p
    d = drawn(tmp_path / "a")
    dmax = seen["info"]["dot_max_mm"]
    for k in LABELS:
        kind, fc, rad = seen["cells"][(0, k, k)]
        share = d[(d["a"] == k) & (d["b"] == k)].iloc[0]["row_share"]
        assert kind == "self" and mcolors.to_hex(fc) == NB.NOFOLD_FC
        assert rad == pytest.approx(dmax * share ** 0.25 / 2, rel=1e-4)
    assert same_color(seen["cells"][(0, "0", "1")][1], math.log2(3.0)) and not seen["frames"]
    assert "Grey dot: a label next to itself" in (tmp_path / "a.neighbours.caption.md").read_text()
    # the same from a table with the rows and --diagonal blank
    own = write(tmp_path, "o.contacts.tsv", contacts(own=True))
    code, p = run_json("plot", "neighbours", own, *ONE, "--diagonal", "blank", "-o", str(tmp_path / "b"))
    assert code == 0 and mcolors.to_hex(seen["cells"][(0, "0", "0")][1]) == NB.NOFOLD_FC


def test_disk_shell_and_both(run_json, tmp_path, seen):
    t = contacts(own=True)
    ring = t.assign(radius="ring:15-30")
    ring["fold"] = ring["fold"] ** 0.5
    ring["log2fold"] = np.log2(ring["fold"])
    both = write(tmp_path, "t.contacts.tsv", __import__("pandas").concat([t, ring.assign(radius="30"), ring]))
    code, p = run_json("plot", "neighbours", both, *ONE, "-o", str(tmp_path / "a"))
    assert code == 0 and p["result"]["bands"] == ["15"]                    # the second-largest disk, alone
    code, p = run_json("plot", "neighbours", both, *ONE, "--band", "ring:15-30", "-o", str(tmp_path / "b"))
    assert code == 0 and p["result"]["bands"] == ["ring:15-30"] and seen["info"]["panel_cols"] == 1
    assert [t_ for t_ in seen["titles"]] == ["15–30 µm ring, R1"]
    assert same_color(seen["cells"][(0, "0", "1")][1], math.log2(3.0) / 2)
    assert "within the 15–30 µm ring" in (tmp_path / "b.neighbours.caption.md").read_text()
    # two bands when two are given: two panels with their own titles, upright names (slanted ones would run
    # under the neighbouring panel), still the two keys and nothing else
    code, p = run_json("plot", "neighbours", both, *ONE, "--band", "15,ring:15-30", "-o", str(tmp_path / "c"))
    assert code == 0 and p["result"]["bands"] == ["15", "ring:15-30"]
    assert (seen["info"]["panel_cols"], seen["info"]["col_rotation"]) == (2, 90)
    assert list(seen["titles"]) == ["15 µm disk", "15–30 µm ring"] and len(seen["cells"]) == 50
    assert seen["info"]["key"] == [] and "shares no pixel pair with the disk" in (
        tmp_path / "c.neighbours.caption.md").read_text()
    code, p = run_json("plot", "neighbours", both, *ONE, "--band", "15,ring:15-30", "--panel-cols", "1", "-o",
                       str(tmp_path / "d"))
    assert code == 0 and (seen["info"]["panel_cols"], seen["info"]["panel_rows"], seen["info"]["col_rotation"]) == (
        1, 2, 45)


def test_title_row_share_label_mode_and_vlim(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    code, p = run_json("plot", "neighbours", ct, *ONE, "--title", "", "--row-share", "none", "--label-mode", "K:name",
                       "--vlim", "1", "-o", str(tmp_path / "a"))
    assert code == 0, p
    by, ticks = texts(seen["fig"])
    assert "panel-title:0" not in by and not seen["titles"] and ticks == ["≤−1", "0", "≥1"]
    assert [t.get_text() for t in by["row-name:0"]] == ["0:L0"]
    assert same_color(seen["cells"][(0, "0", "1")][1], 2.0)                # x3 is beyond +-1: the end colour
    assert np.allclose(seen["cells"][(0, "1", "4")][1], NB.fold_color(math.log2(1.6), 1.0))
    assert "clipped at ×0.5 and ×2" in (tmp_path / "a.neighbours.caption.md").read_text()
    code, p = run_json("plot", "neighbours", ct, *ONE, "--title", "Mine", "-o", str(tmp_path / "b"))
    assert code == 0 and list(seen["titles"]) == ["Mine"]
    for bad in ("0", "-1"):
        code, p = run_json("plot", "neighbours", ct, *ONE, "--vlim", bad, "-o", str(tmp_path / "c"))
        assert code == 4 and "--vlim" in p["message"]
    # all regions together: the share after a row name is the mean over the regions, the title says how many
    code, p = run_json("plot", "neighbours", ct, "--order", "given", "--min-share", "0", "-o", str(tmp_path / "d"))
    assert code == 0 and list(seen["titles"]) == ["15 µm disk, 3 regions"]
    assert "(the mean over the regions)" in (tmp_path / "d.neighbours.caption.md").read_text()


def test_median_by_roi_share_of_others_and_sizes_on_the_plain_figure(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    base = ("plot", "neighbours", ct, "--order", "given", "--min-share", "0")
    # --summary median: a fold in one region only is no median: a light grey dot (a ring with --mark unsupported)
    code, p = run_json(*base, "--summary", "median", "--mark", "agree", "-o", str(tmp_path / "a"))
    assert code == 0 and p["result"]["summary"] == "median" and list(seen["titles"]) == [
        "15 µm disk, the median of 3 regions"]
    kind, fc, _ = seen["cells"][(0, "1", "4")]
    assert kind == "unsupported" and mcolors.to_hex(fc) == NB.NOFOLD_FC
    assert same_color(seen["cells"][(0, "0", "1")][1], math.log2(2.5)) and (0, "0", "1") in seen["marks"]
    assert seen["info"]["key"] == ["the regions agree"]
    assert "They are drawn as light grey dots, without a fold" in (tmp_path / "a.neighbours.caption.md").read_text()
    # --by-roi: one panel per region, titles with the window counts, upright names
    code, p = run_json(*base, "--by-roi", "-o", str(tmp_path / "b"))
    assert code == 0 and list(seen["titles"]) == ["R1 (14 windows)", "R2 (9 windows)", "R3 (1 window)"]
    assert seen["info"]["panel_cols"] == 3 and seen["info"]["col_rotation"] == 90 and len(seen["cells"]) == 75
    # --share-of others: no dot on the diagonal, the other dots are shares of the other neighbours
    code, p = run_json(*base, "--roi", "R1", "--share-of", "others", "-o", str(tmp_path / "c"))
    assert code == 0 and not any(a == b for _, a, b in seen["cells"]) and len(seen["cells"]) == 20
    assert "Share of other neighbours (%)" in seen["texts"] and not seen["frames"]
    d = drawn(tmp_path / "c")
    assert d.groupby("a")["row_share"].sum().to_numpy() == pytest.approx(1.0, abs=1e-4)
    cap = (tmp_path / "c.neighbours.caption.md").read_text()
    assert "its cell is shaded)" in cap and "Its fold is measured" not in cap
    code, p = run_json(*base, "--roi", "R1", "--share-of", "others", "--diagonal", "framed", "-o", str(tmp_path / "d"))
    assert code == 0 and seen["frames"] == {(0, k, k) for k in LABELS}
    assert seen["cells"][(0, "0", "0")][0] == "self fold" and seen["cells"][(0, "0", "0")][2] is None    # a square
    # sizes: linear, the largest share of another label as the largest dot ('auto'), a cap given by hand
    code, p = run_json(*base, "--roi", "R1", "--size-scale", "linear", "--size-max", "auto", "-o", str(tmp_path / "e"))
    smax = p["result"]["size_max"]
    d = drawn(tmp_path / "e")
    assert code == 0 and d[d["kind"] == "dot"]["row_share"].max() <= smax < d[d["kind"] == "self fold"]["row_share"].max()
    assert seen["info"]["size_key"][-1] == f"≥{100 * smax:g}%"
    kd = key_dots(seen["fig"])
    assert kd[smax].radius == pytest.approx(seen["info"]["dot_max_mm"] / 2)
    r = d[(d["a"] == "0") & (d["b"] == "1")].iloc[0]
    assert seen["cells"][(0, "0", "1")][2] == pytest.approx(
        seen["info"]["dot_max_mm"] * math.sqrt(r["row_share"] / smax) / 2, rel=1e-4)
    code, p = run_json(*base, "--roi", "R1", "--size-max", "0.5", "-o", str(tmp_path / "f"))
    assert code == 0 and p["result"]["size_max"] == 0.5
    for bad in ("3", "big"):
        code, p = run_json(*base, "--size-max", bad, "-o", str(tmp_path / "g"))
        assert code == 4 and "--size-max" in p["message"]


def test_set_width_counts_the_keys_and_too_narrow_is_refused(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    code, p = run_json("plot", "neighbours", ct, *ONE, "--print-width-mm", "89", "-o", str(tmp_path / "a"))
    assert code == 0 and p["result"]["size_mm"][0] == pytest.approx(89.0)
    from PIL import Image
    with Image.open(tmp_path / "a.neighbours.png") as im:
        assert im.size[0] == pytest.approx(89 / 25.4 * 300, abs=2)
    bar = seen["fig"].axes[1].get_position()
    assert bar.x1 * 89 < 89 - 0.5 and seen["info"]["cell_mm"][0] > 3.2
    code, p = run_json("plot", "neighbours", ct, *ONE, "--print-width-mm", "30", "-o", str(tmp_path / "b"))
    assert code == 4 and "wider" in p["message"]
