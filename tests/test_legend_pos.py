"""`plot crosstab --style dot --legend-pos lower-left` (cartoagent/legend_corner.py): the size legend and the colour
bar in the empty corner under the row names and left of the column names, the figure without a key column.
The same option on `plot neighbours` (the plain dot plot): a synthetic contacts table of 16 labels; the default
picture and `--layout full` are pixel for pixel what they were.

Offline: a synthetic 16 x 16 crosstab of a layer against itself (long or short names) at --cell-mm 2.8
--font-size 7, written in tmp_path. The keys are checked on the drawn figure: every piece of them inside the
corner, clear of every name, chip, dot axes, bar and of each other (a slanted name as its own turned rectangle)."""

import json

import matplotlib.text
import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import legend_corner as LC
from cartoagent.commands import plot as C

LONG = ["Proximal tubule S1 segment", "Distal convoluted tubule", "Thick ascending limb cells",
        "Podocytes, parietal cells", "Glomerular endothelium", "Mesangial and stromal cells",
        "Collecting duct principal", "Intercalated cells type A", "Peritubular capillaries",
        "Macrophages and monocytes", "T cells and NK cells", "Injured proximal tubule",
        "Interstitial fibroblasts", "Vascular smooth muscle", "B cells and plasma cells",
        "Urothelium of the pelvis"]
HEX = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f",
       "#bcbd22", "#17becf", "#aec7e8", "#ffbb78", "#98df8a", "#ff9896", "#c5b0d5", "#c49c94"]
LOOK = ("--cell-mm", "2.8", "--font-size", "7")


def square_table(short=False, n=16, seed=0):
    rng = np.random.default_rng(seed)
    J = rng.gamma(0.6, 30.0, size=(n, n)) + np.diag(rng.uniform(300, 800, n))
    rs, cs, tot = J.sum(1), J.sum(0), J.sum()
    names = [f"P{k}" for k in range(n)] if short else LONG
    rows = []
    for a in range(n):
        for b in range(n):
            ex = rs[a] * cs[b] / tot
            rows.append({"roi": "region", "layer_a": "progs", "K_a": a, "name_a": names[a], "color_a": HEX[a],
                         "layer_b": "progs", "K_b": b, "name_b": names[b], "color_b": HEX[b],
                         "joint": J[a, b], "expected": ex, "log2oe": np.log2((J[a, b] + 0.5) / (ex + 0.5)),
                         "frac_of_a": J[a, b] / rs[a], "frac_of_b": J[a, b] / cs[b], "log10p": 2.0,
                         "both_coverage": 0.9})
    return pd.DataFrame(rows)


@pytest.fixture
def long_table(tmp_path):
    p = tmp_path / "long.crosstab.tsv"
    square_table().to_csv(p, sep="\t", index=False)
    return p


@pytest.fixture
def short_table(tmp_path):
    p = tmp_path / "short.crosstab.tsv"
    square_table(short=True).to_csv(p, sep="\t", index=False)
    return p


@pytest.fixture
def seen(monkeypatch):
    """The figures `plot crosstab` saves and what `legend_corner.place` returned for them."""
    got = {"figs": [], "placed": []}
    finish, place = C._finish, LC.place

    def spy_finish(fig, *a, **k):
        got["figs"].append(fig)
        return finish(fig, *a, **k)

    def spy_place(*a, **k):
        res = place(*a, **k)
        got["placed"].append(res)
        return res
    monkeypatch.setattr(C, "_finish", spy_finish)
    monkeypatch.setattr(LC, "place", spy_place)
    return got


def dot(run_json, table, out, *opts):
    code, res = run_json("plot", "crosstab", str(table), "--style", "dot", "--same-order", "-o", str(out), *LOOK,
                         *opts)
    assert code == 0, res
    return res


def png(res):
    return res["result"]["figures"][0]["png"]


def width_mm(path, dpi=300):
    return Image.open(path).size[0] / dpi * 25.4


def pixels(path):
    return np.asarray(Image.open(path))


def check_keys(fig, placed):
    """Every key piece inside the corner and clear of everything drawn and of the other pieces."""
    pieces = placed["artists"]
    shapes = LC.obstacles_mm(fig, skip=pieces, shapes=True)
    boxes = [LC._box(fig, [a]) for a in pieces]
    x0, y0, x1, y1 = placed["corner_mm"]
    dots = fig.axes[0]
    W, H = (v * 25.4 for v in fig.get_size_inches())
    assert x1 <= dots.get_position().x0 * W + 0.01 and y1 <= dots.get_position().y0 * H + 0.01   # (rounded)
    for b in boxes:
        assert x0 - 0.01 <= b[0] and b[2] <= x1 and y0 - 0.01 <= b[1] and b[3] <= y1, (b, placed["corner_mm"])
        assert not LC.overlaps(b, shapes, gap=0.5), b      # a little less than the gap kept
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not LC.overlaps(a, [np.array([[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]])]), (a, b)
    # the upright boxes of everything but the slanted column names: no overlap either
    upright = LC.obstacles_mm(fig, skip=pieces + list(fig.axes[2].get_xticklabels()))
    for b in boxes:
        assert not any(b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3] for o in upright), b


def test_lower_left_is_narrower_by_the_key_column(tmp_path, long_table, run_json, seen):
    right = dot(run_json, long_table, tmp_path / "r", "--col-rotation", "45")
    ll = dot(run_json, long_table, tmp_path / "ll", "--col-rotation", "45", "--legend-pos", "lower-left")
    saved = width_mm(png(right)) - width_mm(png(ll))
    assert 20.0 < saved < 40.0, saved                 # the key column, about 25 mm
    placed = seen["placed"][-1]
    assert placed is not None and placed["rotate"] == 0
    blk = ll["result"]["blocks"][0]
    assert blk["legend_pos"] == "lower-left" and blk["legend_rotate"] == 0
    assert not ll.get("warnings")
    check_keys(seen["figs"][-1], placed)
    # the key dots are drawn in the same scale as the plot's dots: 50% of a row's mass, the same scatter size
    leg = [a for a in placed["artists"] if a in seen["figs"][-1].legends][0]
    sizes = [h.get_markersize() ** 2 for h in leg.legend_handles]
    s50 = (0.95 * 2.8 / 25.4 * 72) ** 2 * np.sqrt(0.5)               # dot_matrix: area ~ sqrt(share)
    assert [t.get_text() for t in leg.get_texts()] == ["1%", "5%", "20%", "50%"]
    assert sizes[-1] == pytest.approx(s50, rel=1e-6)


def test_keys_clear_of_bars_and_upright_names(tmp_path, long_table, run_json, seen):
    res = dot(run_json, long_table, tmp_path / "b", "--bars", "top,right", "--col-rotation", "45",
              "--legend-pos", "lower-left", "--coverage")
    placed = seen["placed"][-1]
    assert placed is not None, res.get("warnings")
    check_keys(seen["figs"][-1], placed)
    right = dot(run_json, long_table, tmp_path / "br", "--bars", "top,right", "--col-rotation", "45", "--coverage")
    assert width_mm(png(right)) - width_mm(png(res)) > 15.0
    dot(run_json, long_table, tmp_path / "u", "--legend-pos", "lower-left")          # upright column names
    assert seen["placed"][-1] is not None
    check_keys(seen["figs"][-1], seen["placed"][-1])


def test_short_row_names_fall_back_to_the_right_with_a_warning(tmp_path, short_table, run_json, seen):
    ll = dot(run_json, short_table, tmp_path / "ll", "--col-rotation", "45", "--legend-pos", "lower-left")
    assert seen["placed"][-1] is None
    assert any("do not fit the empty corner" in w for w in ll["warnings"]), ll.get("warnings")
    assert ll["result"]["blocks"][0]["legend_pos"] == "right"
    right = dot(run_json, short_table, tmp_path / "r", "--col-rotation", "45")
    assert np.array_equal(pixels(png(ll)), pixels(png(right)))       # exactly the figure with the keys at the right


def test_legend_rotate(tmp_path, long_table, run_json, seen):
    dot(run_json, long_table, tmp_path / "r90", "--legend-pos", "lower-left", "--legend-rotate", "90", "--coverage")
    placed = seen["placed"][-1]
    assert placed is not None and placed["rotate"] == 90
    fig = seen["figs"][-1]
    check_keys(fig, placed)
    cax = [a for a in placed["artists"] if a in fig.axes][0]
    W, H = (v * 25.4 for v in fig.get_size_inches())
    p = cax.get_position()
    assert p.height * H > 5 * p.width * W                            # a standing colour bar
    titles = [a for a in placed["artists"] if a in fig.texts and a.get_rotation() == 90]
    assert len(titles) == 2                                          # both key titles turned
    dot(run_json, long_table, tmp_path / "r0", "--legend-pos", "lower-left", "--legend-rotate", "0")
    assert seen["placed"][-1]["rotate"] == 0
    check_keys(seen["figs"][-1], seen["placed"][-1])


def test_print_width_and_trim_keep_the_exact_width(tmp_path, long_table, run_json, seen):
    code, res = run_json("plot", "crosstab", str(long_table), "--style", "dot", "--same-order", "--font-size", "7",
                         "--col-rotation", "45", "--legend-pos", "lower-left", "--print-width-mm", "100", "--trim",
                         "-o", str(tmp_path / "p"))
    assert code == 0, res
    assert seen["placed"][-1] is not None
    assert width_mm(png(res)) == pytest.approx(100.0, abs=0.1)
    check_keys(seen["figs"][-1], seen["placed"][-1])
    code, res = run_json("plot", "crosstab", str(long_table), "--style", "dot", "--same-order", "--font-size", "7",
                         "--col-rotation", "45", "--legend-pos", "lower-left", "--print-width-mm", "100",
                         "-o", str(tmp_path / "q"))
    assert code == 0, res
    assert width_mm(png(res)) == pytest.approx(100.0, abs=0.1)
    narrow_cell = res["result"]["blocks"][0]["cell_mm"]
    code, res = run_json("plot", "crosstab", str(long_table), "--style", "dot", "--same-order", "--font-size", "7",
                         "--col-rotation", "45", "--print-width-mm", "100", "-o", str(tmp_path / "w"))
    assert code == 0, res
    assert narrow_cell > res["result"]["blocks"][0]["cell_mm"] + 1.0  # the key column's width went to the cells


def six_table(tmp_path):
    p = tmp_path / "six.crosstab.tsv"
    square_table(n=6).to_csv(p, sep="\t", index=False)
    return p


def test_print_width_search_keeps_one_layout(tmp_path, run_json, seen):
    # six columns in an 89 mm figure: the columns, and with them the key dots, grow until the keys no longer fit
    # the corner. A fall-back inside the search for the width left the figure 71 mm wide in an 89 mm page; now
    # the figure is the one of --legend-pos right, exactly, at the full width, with one warning
    table = six_table(tmp_path)
    opts = ("--style", "dot", "--same-order", "--font-size", "7", "--col-rotation", "45", "--print-width-mm", "89",
            "--trim")
    code, ll = run_json("plot", "crosstab", str(table), *opts, "--legend-pos", "lower-left", "-o", str(tmp_path / "a"))
    assert code == 0, ll
    assert ll["result"]["blocks"][0]["legend_pos"] == "right"
    assert sum("do not fit the empty corner" in w for w in ll["warnings"]) == 1, ll["warnings"]
    assert not any("the rest is white" in w for w in ll["warnings"]), ll["warnings"]
    assert width_mm(png(ll)) == pytest.approx(89.0, abs=0.1)
    code, right = run_json("plot", "crosstab", str(table), *opts, "-o", str(tmp_path / "b"))
    assert code == 0, right
    assert ll["result"]["blocks"][0]["cell_mm"] == right["result"]["blocks"][0]["cell_mm"]
    assert np.array_equal(pixels(png(ll)), pixels(png(right)))
    # what the warning proposes fits this figure: smaller dots, upright names (not the slanted names it has)
    msg = [w for w in ll["warnings"] if "do not fit the empty corner" in w][0]
    assert "--dot-max-mm" in msg and "--col-rotation 90" in msg and "--col-rotation 45" not in msg
    assert "slanted names reach into it" in msg


def test_no_place_for_the_keys_at_a_print_width_is_one_error(tmp_path, short_table, run_json):
    # short row names: no corner. 45 mm holds the names and the grid, not a key column: exit 4 that says both
    code, res = run_json("plot", "crosstab", str(short_table), "--style", "dot", "--same-order", "--font-size", "7",
                         "--print-width-mm", "45", "--legend-pos", "lower-left", "-o", str(tmp_path / "x"))
    assert code == 4, res
    assert "do not fit the empty corner" in res["message"] and "too wide" in res["message"]
    assert "--col-rotation 90" not in res["message"]             # the names are upright already


def test_key_dots_in_a_column_do_not_run_into_each_other(tmp_path, long_table, run_json, seen):
    # large dots (7 mm columns): a legend row must be as tall as its dot, and the legend's box hold every dot
    code, res = run_json("plot", "crosstab", str(long_table), "--style", "dot", "--same-order", "--font-size", "7",
                         "--cell-mm", "7", "--legend-pos", "lower-left", "--legend-rotate", "90",
                         "-o", str(tmp_path / "big"))
    assert code == 0, res
    placed, fig = seen["placed"][-1], seen["figs"][-1]
    assert placed is not None and placed["rotate"] == 90, res.get("warnings")
    check_keys(fig, placed)
    leg = [a for a in placed["artists"] if a in fig.legends][0]
    r = LC._renderer(fig)
    fig.canvas.draw()
    box = leg.get_window_extent(r)
    px = fig.dpi / 72
    dots = []
    for h in leg.legend_handles:
        b = h.get_window_extent(r)
        rad = (h.get_markersize() + h.get_markeredgewidth()) / 2 * px
        dots.append(((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2, rad))
    assert max(d[2] for d in dots) * 2 / fig.dpi * 25.4 > 5.0        # the 50% dot of a 7 mm column
    for (x0, y0, r0), (x1, y1, r1) in zip(dots, dots[1:]):
        assert abs(x0 - x1) < 0.5 and y0 - y1 > r0 + r1, (dots, "dots of the column overlap")
    for x, y, rad in dots:
        assert box.x0 <= x - rad + 0.5 and x + rad <= box.x1 + 0.5 and box.y0 <= y - rad + 0.5 \
            and y + rad <= box.y1 + 0.5, (x, y, rad, box.extents)


def test_right_and_below_are_the_figures_of_before(tmp_path, long_table, run_json):
    base = dot(run_json, long_table, tmp_path / "a", "--bars", "top,right", "--coverage")
    same = dot(run_json, long_table, tmp_path / "b", "--bars", "top,right", "--coverage", "--legend-pos", "right")
    assert np.array_equal(pixels(png(base)), pixels(png(same)))
    below = dot(run_json, long_table, tmp_path / "c", "--bars", "top,right", "--legend-below")
    alias = dot(run_json, long_table, tmp_path / "d", "--bars", "top,right", "--legend-pos", "below")
    assert np.array_equal(pixels(png(below)), pixels(png(alias)))
    assert "legend_pos" not in base["result"]["blocks"][0]


def test_option_errors_and_warnings(tmp_path, long_table, run_json):
    code, res = run_json("plot", "crosstab", str(long_table), "--style", "dot", "--legend-below",
                         "--legend-pos", "lower-left", "-o", str(tmp_path / "x"))
    assert code == 4 and "--legend-below" in res["message"]
    res = dot(run_json, long_table, tmp_path / "y", "--legend-rotate", "90")
    assert any("--legend-rotate" in w for w in res["warnings"])
    code, res = run_json("plot", "crosstab", str(long_table), "--legend-pos", "lower-left", "-o", str(tmp_path / "h"))
    assert code == 0 and any("--legend-pos" in w and "dot style" in w for w in res["warnings"])


def test_overlaps_uses_the_turned_shape():
    # a name slanted at 45 degrees: its upright box covers the triangle under it, its own shape does not
    th = np.radians(45)
    w, h = 20.0, 2.0
    pts = np.array([[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]])
    shape = pts @ np.array([[np.cos(th), np.sin(th)], [-np.sin(th), np.cos(th)]]) + [20.0, 20.0]
    lo, hi = shape.min(0), shape.max(0)
    corner = (lo[0], hi[1] - 3.0, lo[0] + 3.0, hi[1])    # the upper-left of its upright box: away from the name
    assert not LC.overlaps(corner, [shape])
    assert LC.overlaps((19.0, 19.0, 21.0, 21.0), [shape])


# ---------------------------------------------------------------- plot neighbours (the plain dot plot)

def contacts_table(names=LONG, n=16, seed=3):
    """A contacts table of `cartoagent coloc --contacts-table`: n labels in one region, with the self folds."""
    rng = np.random.default_rng(seed)
    share = rng.dirichlet(np.ones(n) * 2)
    F = np.exp(rng.normal(0, 0.7, size=(n, n)))
    F = (F + F.T) / 2
    fold = lambda a, b: F[a, b] if a != b else 6 * F[a, a]                      # noqa: E731
    obs = np.array([[1e6 * share[a] * share[b] * fold(a, b) for b in range(n)] for a in range(n)])
    tot = obs.sum(1)
    rows = []
    for a in range(n):
        for b in range(n):
            f = fold(a, b)
            rows.append({"roi": "R1", "a": str(a), "b": str(b), "name_a": names[a], "name_b": names[b],
                         "radius": "15", "obs": obs[a, b], "row_total": tot[a], "row_share": obs[a, b] / tot[a],
                         "exp": obs[a, b] / f, "fold": f, "log2fold": np.log2(f), "ci_lo": f * 0.9, "ci_hi": f * 1.1,
                         "n_windows": 12, "windows_used": 12, "supported": 1, "ci_reliable": 1,
                         "share_a": share[a], "share_b": share[b], "mode": "soft", "expect": "qi", "layer": "L",
                         "null": "labelling" if a == b else "qi"})
    return pd.DataFrame(rows)


LONGER = [f"{s} of the kidney cortex" for s in LONG]       # row names long enough for a roomy corner
SHORT = [f"P{k}" for k in range(16)]


def neighbours(run_json, tmp_path, name, *opts, names=LONGER, n=16):
    table = tmp_path / f"{name}.contacts.tsv"
    contacts_table(names, n).to_csv(table, sep="\t", index=False, float_format="%.8g")
    code, res = run_json("plot", "neighbours", str(table), "--min-share", "0", "-o", str(tmp_path / name), *opts)
    assert code == 0, res
    return res


def check_corner_keys(fig, placed, gap=0.5):
    """Every key piece inside the corner and clear of everything else drawn and of the other pieces."""
    pieces = placed["artists"]
    shapes = LC.obstacles_mm(fig, skip=pieces, shapes=True)
    boxes = [LC._box(fig, [a]) for a in pieces]
    x0, y0, x1, y1 = placed["corner_mm"]
    for b in boxes:
        assert x0 - 0.01 <= b[0] and b[2] <= x1 and y0 - 0.01 <= b[1] and b[3] <= y1, (b, placed["corner_mm"])
        assert not LC.overlaps(b, shapes, gap=gap), b
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not LC.overlaps(a, [np.array([[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]])]), (a, b)


def test_neighbours_keys_in_the_corner_make_the_figure_narrower(tmp_path, run_json, seen):
    right = neighbours(run_json, tmp_path, "r")
    again = neighbours(run_json, tmp_path, "r2", "--legend-pos", "right")
    assert seen["placed"] == []                                   # the default never measures a corner
    assert (pixels(png(right)) == pixels(png(again))).all()       # right is the picture of before
    res = neighbours(run_json, tmp_path, "c", "--legend-pos", "lower-left")
    placed, fig = seen["placed"][-1], seen["figs"][-1]
    assert placed is not None and res["result"]["legend_pos"] == "lower-left"
    assert res["result"]["legend_rotate"] == placed["rotate"] == 0 and "legend_fallback" not in res["result"]
    check_corner_keys(fig, placed)
    # the keys: the size dots in the plot's own scale, with the same titles and steps as at the right
    texts = [t.get_text() for a in placed["artists"] for t in a.findobj(matplotlib.text.Text)]
    for want in ("Neighbour share (%)", "5%", "20%", "50%", "≥2"):
        assert want in texts, (want, texts)
    assert any("fold" in t for t in texts)
    saved = width_mm(png(right)) - width_mm(png(res))
    assert 25 < saved < 40, saved                                 # the key column and its gap are gone
    assert res["result"]["size_mm"][1] == pytest.approx(right["result"]["size_mm"][1], abs=6)
    rec = json.loads(open(res["result"]["figures"][0]["provenance"]).read())
    assert rec["params"]["legend_pos"] == "lower-left" and rec["notes"]["legend_corner"]["arrangement"] == "stacked"
    assert "legend_pos" not in json.loads(open(right["result"]["figures"][0]["provenance"]).read())["params"]


def test_neighbours_short_names_fall_back_to_the_right_with_a_warning(tmp_path, run_json, seen):
    right = neighbours(run_json, tmp_path, "r", names=SHORT)
    res = neighbours(run_json, tmp_path, "c", "--legend-pos", "lower-left", names=SHORT)
    assert seen["placed"][-1] is None
    assert any("do not fit the empty corner" in w and "drawn at the right instead" in w for w in res["warnings"])
    assert res["result"]["legend_pos"] == "right" and "do not fit" in res["result"]["legend_fallback"]
    assert (pixels(png(right)) == pixels(png(res))).all()
    rec = json.loads(open(res["result"]["figures"][0]["provenance"]).read())
    assert rec["params"]["legend_pos"] == "right" and "do not fit" in rec["notes"]["legend_fallback"]


def test_neighbours_legend_rotate(tmp_path, run_json, seen):
    res = neighbours(run_json, tmp_path, "t", "--legend-pos", "lower-left", "--legend-rotate", "90")
    placed, fig = seen["placed"][-1], seen["figs"][-1]
    assert placed is not None and placed["rotate"] == 90 and res["result"]["legend_rotate"] == 90
    check_corner_keys(fig, placed)
    turned = [t for a in placed["artists"] for t in a.findobj(matplotlib.text.Text)
              if t.get_rotation() == 90 and t.get_text().strip()]
    assert len(turned) == 2                                        # the two titles
    res = neighbours(run_json, tmp_path, "l", "--legend-pos", "lower-left", "--legend-rotate", "0")
    assert seen["placed"][-1]["rotate"] == 0
    res = neighbours(run_json, tmp_path, "f", "--legend-pos", "lower-left", "--legend-rotate", "90", names=SHORT)
    assert res["result"]["legend_pos"] == "right"
    assert any("only --legend-rotate 90 was tried" in w for w in res["warnings"])
    res = neighbours(run_json, tmp_path, "g", "--legend-rotate", "90")
    assert any("not used with --legend-pos right" in w for w in res["warnings"])


def test_neighbours_corner_keys_with_print_width_and_trim(tmp_path, run_json, seen):
    res = neighbours(run_json, tmp_path, "w", "--legend-pos", "lower-left", "--print-width-mm", "110")
    assert seen["placed"][-1] is not None and width_mm(png(res)) == pytest.approx(110, abs=0.1)
    seen["placed"].clear()
    res = neighbours(run_json, tmp_path, "t", "--legend-pos", "lower-left", "--print-width-mm", "110", "--trim")
    assert seen["placed"] and all(p is not None for p in seen["placed"])        # one layout at every width tried
    assert res["result"]["legend_pos"] == "lower-left"
    check_corner_keys(seen["figs"][-1], seen["placed"][-1])
    a = pixels(png(res))[..., :3]
    ink = (a != 255).any(axis=2)
    assert width_mm(png(res)) == pytest.approx(110, abs=0.1)
    assert ink[:, :2].any() and ink[:, -2:].any() and ink[0].any() and ink[-1].any()   # no blank border
    # too narrow for the corner: the search is run again with the keys at the right, at the same exact width
    res = neighbours(run_json, tmp_path, "s", "--legend-pos", "lower-left", "--print-width-mm", "100", "--trim",
                     names=SHORT)
    assert res["result"]["legend_pos"] == "right" and width_mm(png(res)) == pytest.approx(100, abs=0.1)


def test_neighbours_full_layout_and_heatmap_keep_their_key(tmp_path, run_json, seen):
    full = neighbours(run_json, tmp_path, "a", "--layout", "full")
    res = neighbours(run_json, tmp_path, "b", "--layout", "full", "--legend-pos", "lower-left")
    assert any("--layout full has its key under the panels" in w for w in res["warnings"]) and seen["placed"] == []
    assert (pixels(png(full)) == pixels(png(res))).all() and "legend_pos" not in res["result"]
    code, bad = run_json("plot", "neighbours", "x.contacts.tsv", "--legend-pos", "below", "-o", str(tmp_path / "z"))
    assert code == 2                                               # this figure has no 'below'
