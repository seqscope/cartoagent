"""cartoagent.plotting: helpers, orders, the dot matrix and the alluvial diagram; rendered PNGs are non-empty."""

import numpy as np
import pytest
from PIL import Image

from cartoagent import colors as colmod, plotting as P


def _png_ok(path):
    im = Image.open(path).convert("L")
    a = np.asarray(im)
    assert a.size > 0 and a.min() < 200, f"{path} looks blank"      # something darker than the background
    return im.size


def test_small_helpers():
    assert P.mm(25.4) == pytest.approx(1.0) and P.mm(25.4, 50.8) == pytest.approx((1.0, 2.0))
    assert P.label_text(3, "T cell") == "3:T cell" and P.label_text(3, "3") == "3"
    assert P.label_text(3.0, "T", mode="name") == "T" and P.label_text(3, None, mode="K") == "3"
    assert P.is_dark("#000000") and P.text_color("#ffffff") == "black"
    assert P.nice_length(730) == 500 and P.nice_length(0.3) == pytest.approx(0.2)
    t = colmod.make_table([0, 1], ["#ff0000", "#00ff00"], ["a", "b"])
    assert P.color_for(t, 1) == "#00ff00" and P.color_for(t, 9) == colmod.MISSING_HEX
    assert P.table_entries(t) == [("0:a", "#ff0000"), ("1:b", "#00ff00")]
    assert list(P.generated_colors([2, 0, -1]).K) == [0, 2]
    ys = P.spread_positions([0, 0.1, 0.2], 1.0, lo=0)
    assert ys[0] == 0 and np.all(np.diff(ys) >= 1.0 - 1e-9)


def test_orders():
    m = np.array([[5, 0, 0], [0, 0, 4], [0, 3, 0], [4, 1, 0]], dtype=float)
    rows = P.cluster_order(m)
    assert sorted(rows.tolist()) == [0, 1, 2, 3]
    pos = {r: i for i, r in enumerate(rows)}
    assert abs(pos[0] - pos[3]) == 1                                     # similar rows end up adjacent
    r, c = P.diagonal_order(m)
    assert c.tolist() == [0, 2, 1]


def test_dot_matrix_png(tmp_path):
    fig = P.figure(60, 40)
    ax = P.add_axes_mm(fig, 10, 8, 30, 24)
    color = np.array([[2.0, -1.0, np.nan], [0.5, 3.0, -2.0]])
    share = np.array([[0.8, 0.1, 0.5], [0.3, 1.0, 0.05]])
    sc, to_s, vmax = P.dot_matrix(ax, color, share, cell_mm=6)
    assert vmax >= 1.0 and len(sc.get_offsets()) == 5                   # NaN cell left empty
    assert to_s(1.0) > to_s(0.25) > 0 and to_s(2.0) == to_s(1.0)
    lax = P.add_axes_mm(fig, 45, 30, 1, 1)
    lax.set_axis_off()
    P.size_legend(lax, [0.25, 1.0], lambda v: float(to_s(v)), fmt="{:.0%}", title="share")
    P.scale_bar(ax, units_per_um=1.0, color="black")
    out = P.save_figure(fig, tmp_path / "dots", formats=("png", "pdf"))
    assert [p.endswith(e) for p, e in zip(out, ("png", "pdf"))] == [True, True]
    w, h = _png_ok(out[0])
    assert w > 100 and h > 100


def test_alluvial_png(tmp_path):
    fig = P.figure(100, 50)
    cols = [{"title": "A", "nodes": [{"key": 0, "label": "x", "color": "#1f77b4", "mass": 6, "pct": 0.6},
                                     {"key": 1, "label": "y", "color": "#ff7f0e", "mass": 4, "pct": 0.4}]},
            {"title": "B", "nodes": [{"key": 0, "label": "u", "color": "#2ca02c", "mass": 7, "pct": 0.7},
                                     {"key": 1, "label": "v", "color": "#d62728", "mass": 3, "pct": 0.3}]}]
    flows = [(0, 0, 0, 5), (0, 0, 1, 1), (0, 1, 0, 2), (0, 1, 1, 2)]
    ax, geom = P.alluvial(fig, cols, flows, 10, 8, 60, 34, footers=["cov 100%", "cov 90%"])
    (y0, y1) = geom["nodes"][(0, 0)][2:]
    assert y1 - y0 == pytest.approx(34 * 6 / 10 - 1.6 * 6 / 10, rel=0.2)
    P.categorical_legend(P.add_axes_mm(fig, 88, 30, 5, 5), colmod.generated_table(3), title="K")
    out = P.save_figure(fig, tmp_path / "flow", formats=("png",))
    _png_ok(out[0])


def test_figure_keeps_the_font_size_of_the_last_style_call():
    """P.figure() once put the default sizes back, so a command's --font-size was lost for every text made after
    its first figure (`plot crosstab --style dot --font-size 9` drew its names at 6 pt)."""
    import matplotlib.pyplot as plt
    try:
        P.style(9)
        fig = P.figure(40, 30)
        ax = fig.add_axes([0.2, 0.2, 0.6, 0.6])
        ax.set_xlabel("x")
        ax.set_xticks([0, 1], ["a", "b"])
        assert plt.rcParams["font.size"] == 9 and plt.rcParams["xtick.labelsize"] == 8.5
        assert ax.xaxis.label.get_fontsize() == 9 and ax.get_xticklabels()[0].get_fontsize() == 8.5
        plt.close(fig)
        fig = P.figure(40, 30)                       # a second figure: still 9
        assert fig.text(0.5, 0.5, "t").get_fontsize() == 9
        plt.close(fig)
        P.style()                                    # the default again, for whatever is drawn next
        fig = P.figure(40, 30)
        assert fig.text(0.5, 0.5, "t").get_fontsize() == P.FONT_SIZE
        plt.close(fig)
    finally:
        P.style()


def test_font_size_reaches_every_text_of_a_dot_crosstab(tmp_path, run_json, monkeypatch):
    from matplotlib.text import Text
    from cartoagent.commands import plot as C
    from test_legend_pos import square_table
    table = tmp_path / "t.crosstab.tsv"
    square_table(n=6, short=True).to_csv(table, sep="\t", index=False)
    sizes = []
    finish = C._finish

    def spy(fig, *a, **k):
        sizes.append(sorted({round(t.get_fontsize(), 2) for t in fig.findobj(Text) if t.get_text().strip()}))
        return finish(fig, *a, **k)
    monkeypatch.setattr(C, "_finish", spy)
    for opts in ((), ("--font-size", "9"), ("--font-size", "9", "--print-width-mm", "120")):
        code, res = run_json("plot", "crosstab", str(table), "--style", "dot", "-o", str(tmp_path / "x"), *opts)
        assert code == 0, res
    assert sizes[0] == [6.0, 6.5, 7.0]               # the default picture: as before
    assert sizes[1] == sizes[2] == [8.5, 9.0, 9.5]   # --font-size 9: every text follows, also at a set width
    P.style()
