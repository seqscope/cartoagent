"""`plot crosstab --style dot --legend-pos lower-left` (cartoagent/legend_corner.py): the size legend and the colour
bar in the empty corner under the row names and left of the column names, the figure without a key column.
The same option on `plot neighbours` (the plain dot plot), on a synthetic contacts table of 16 labels.

Offline: a synthetic 16 x 16 crosstab of a layer against itself at --cell-mm 2.8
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
