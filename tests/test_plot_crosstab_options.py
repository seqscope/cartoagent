"""`plot crosstab --style dot` print options: --bar-labels top:share (with --composition), --col-rotation,
--row-mm, --dot-max-mm, --bar-titles, --size-title, --color-title, --legend-below, --grid and
--right-bar-mm.

Offline: a hand-made 3 x 3 crosstab table whose column shares are known (62%, 33.3%, 4.7%) and a matching
composition table, written in tmp_path. The figures are read back from the matplotlib objects (captured before
they are saved) and from the PDF text."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent.commands import plot as C

MM_PER_IN = 25.4

# joint mass of rows (layer a) x columns (layer b); column sums 620, 333, 47 of 1000
JOINT = np.array([[400.0, 30.0, 10.0],
                  [150.0, 290.0, 7.0],
                  [70.0, 13.0, 30.0]])


def crosstab_table(roi="region"):
    rs, cs, tot = JOINT.sum(1), JOINT.sum(0), JOINT.sum()
    rows = []
    for a in range(3):
        for b in range(3):
            ex = rs[a] * cs[b] / tot
            rows.append({"roi": roi, "layer_a": "cells", "K_a": a, "name_a": f"Cluster {a}", "color_a": "#1b9e77",
                         "layer_b": "progs", "K_b": b, "name_b": f"Program {b}", "color_b": "#d95f02",
                         "joint": JOINT[a, b], "expected": ex, "log2oe": np.log2((JOINT[a, b] + 0.5) / (ex + 0.5)),
                         "frac_of_a": JOINT[a, b] / rs[a], "frac_of_b": JOINT[a, b] / cs[b], "log10p": 2.0,
                         "both_coverage": 0.9})
    return pd.DataFrame(rows)


@pytest.fixture
def table(tmp_path):
    p = tmp_path / "x.crosstab.tsv"
    crosstab_table().to_csv(p, sep="\t", index=False)
    return p


@pytest.fixture
def figs(monkeypatch):
    """The figures `plot crosstab` draws, captured before they are saved and closed."""
    seen = []
    orig = C._finish

    def spy(fig, prefix, *a, **k):
        seen.append(fig)
        return orig(fig, prefix, *a, **k)
    monkeypatch.setattr(C, "_finish", spy)
    return seen


def run(run_json, table, out, *opts):
    code, res = run_json("plot", "crosstab", str(table), "--style", "dot", "--cols", "0,1,2", "--rows", "0,1,2",
                         "-o", str(out), *opts)
    return code, res


def size_mm(fig, ax):
    W, H = (v * MM_PER_IN for v in fig.get_size_inches())
    b = ax.get_position()
    return b.width * W, b.height * H


def axes_of(fig, bars=True):
    """(dots, row chips, column chips, top bars, right bars) of a dot crosstab (the order they are added)."""
    a = fig.axes
    return a[0], a[1], a[2], (a[3] if bars else None), (a[4] if bars else None)


def colorbar_axes(fig):
    return fig.axes[-1]                       # the colour bar's axes are added last


# ---------------------------------------------------------------- pure helpers

def test_share_text_formats():
    assert C.share_text(0.62) == "62" and C.share_text(0.333) == "33" and C.share_text(0.10) == "10"
    assert C.share_text(0.047) == "4.7" and C.share_text(0.0004) == "0.0" and C.share_text(0.095) == "9.5"


def test_math_text_and_minus():
    assert C.math_text("log₂FC") == "log$_{\\mathregular{2}}$FC"
    assert C.math_text("µm²") == "µm$^{\\mathregular{2}}$"
    assert C.math_text("$\\log_2$ FC") == "$\\log_2$ FC"                 # a formula is left as written
    assert C.math_text("Share\\nof cluster") == "Share\nof cluster"
    assert C.true_minus("≤-4") == "≤−4"


def test_bar_titles_parse():
    assert C.bar_titles(None, "T", "R") == ("T", "R")
    assert C.bar_titles("A\\nB;C", "T", "R") == ("A\nB", "C")
    assert C.bar_titles(";C", "T", "R") == ("T", "C")
    with pytest.raises(C.UserFixableError):
        C.bar_titles("a;b;c", "T", "R")


# ---------------------------------------------------------------- the command

def test_bar_labels_share_from_crosstab(tmp_path, table, run_json, figs):
    code, res = run(run_json, table, tmp_path / "s", "--bars", "top", "--bar-labels", "top:share", "--cell-mm", "5")
    assert code == 0, res
    fig = figs[-1]
    axt = fig.axes[3]
    assert [t.get_text() for t in axt.texts] == ["62", "33", "4.7"]
    assert {t.get_rotation() for t in axt.texts} == {0.0}
    (b,) = res["result"]["blocks"]
    assert b["col_share"] == {"0": pytest.approx(0.62), "1": pytest.approx(0.333), "2": pytest.approx(0.047)}
    assert "column mass" in b["col_share_source"]
    prov = json.loads(Path(f"{tmp_path / 's'}.crosstab.plot.provenance.json").read_text())
    assert prov["params"]["bar_labels"] == "top:share" and prov["notes"]["top_bar_labels"]["share"]["2"] == 0.047
    # narrow columns: the labels turn upright
    code, res = run(run_json, table, tmp_path / "s2", "--bars", "top", "--bar-labels", "top:share",
                    "--cell-mm", "2")
    assert code == 0, res
    assert {t.get_rotation() for t in figs[-1].axes[3].texts} == {90.0}
    # top bars are needed
    code, res = run(run_json, table, tmp_path / "s3", "--bar-labels", "top:share")
    assert code == 4 and "--bars top" in res["message"]


def test_bar_labels_share_from_composition(tmp_path, table, run_json, figs):
    comp = pd.DataFrame({"roi": "region", "layer": "progs", "K": [0, 1, 2], "name": ["a", "b", "c"],
                         "color": "#000000", "mass": [250, 123, 50], "n_molecules": [250, 123, 50],
                         "fraction": [0.25, 0.123, 0.05], "coverage": 0.8})
    cp = tmp_path / "x.composition.tsv"
    comp.to_csv(cp, sep="\t", index=False)
    code, res = run(run_json, table, tmp_path / "c", "--bars", "top", "--bar-labels", "top:share",
                    "--composition", str(cp))
    assert code == 0, res
    assert [t.get_text() for t in figs[-1].axes[3].texts] == ["25", "12", "5.0"]
    assert str(cp) in res["result"]["blocks"][0]["col_share_source"]
    other = comp.assign(roi="elsewhere")
    other.to_csv(cp, sep="\t", index=False)
    code, res = run(run_json, table, tmp_path / "c2", "--bars", "top", "--bar-labels", "top:share",
                    "--composition", str(cp))
    assert code == 4 and "no rows of ROI region" in res["message"]


def test_rotation_row_height_dot_size_bar_width(tmp_path, table, run_json, figs):
    code, res = run(run_json, table, tmp_path / "r", "--bars", "top,right", "--col-rotation", "45",
                    "--cell-mm", "5.1", "--row-mm", "2.9", "--dot-max-mm", "2.6", "--right-bar-mm", "24")
    assert code == 0, res
    fig = figs[-1]
    ax, rs, cs_, axt, axr = axes_of(fig)
    labs = cs_.get_xticklabels()
    assert [t.get_rotation() for t in labs] == [45.0] * 3
    assert {t.get_ha() for t in labs} == {"right"} and {t.get_rotation_mode() for t in labs} == {"anchor"}
    assert size_mm(fig, ax) == pytest.approx((3 * 5.1, 3 * 2.9), abs=0.01)
    assert size_mm(fig, axr)[0] == pytest.approx(24.0, abs=0.01)
    sizes = ax.collections[0].get_sizes()                                       # points^2, area ~ sqrt(share)
    fa = (JOINT / JOINT.sum(1, keepdims=True)).ravel()
    expect = (2.6 / MM_PER_IN * 72) ** 2 * np.sqrt(fa)
    assert np.sort(sizes) == pytest.approx(np.sort(expect), rel=1e-6)
    # --row-mm alone: the largest dot fits the smaller side
    code, res = run(run_json, table, tmp_path / "r2", "--cell-mm", "5.1", "--row-mm", "2.9")
    assert code == 0, res
    s2 = figs[-1].axes[0].collections[0].get_sizes()
    assert s2.max() == pytest.approx((0.95 * 2.9 / MM_PER_IN * 72) ** 2 * np.sqrt(fa.max()), rel=1e-6)
    prov = json.loads(Path(f"{tmp_path / 'r'}.crosstab.plot.provenance.json").read_text())
    assert prov["params"]["col_rotation"] == 45.0 and prov["params"]["row_mm"] == 2.9
    assert prov["params"]["dot_max_mm"] == 2.6 and prov["params"]["right_bar_mm"] == 24.0
    assert "2.6 mm across" in prov["notes"]["dot_area"]
    code, res = run(run_json, table, tmp_path / "bad", "--col-rotation", "120")
    assert code == 4


def test_legend_below_and_grid(tmp_path, table, run_json, figs):
    code, res = run(run_json, table, tmp_path / "l", "--bars", "top,right", "--legend-below", "--grid", "rows",
                    "--coverage")
    assert code == 0, res
    fig = figs[-1]
    ax, rs, cs_, axt, axr = axes_of(fig)
    W, H = (v * MM_PER_IN for v in fig.get_size_inches())
    leg = fig.legends[0].get_bbox_to_anchor().transformed(fig.transFigure.inverted())
    rb = axr.get_position()
    assert leg.x0 == pytest.approx(rb.x0, abs=1e-6)                             # under the right bars
    assert leg.y1 < ax.get_position().y0
    assert colorbar_axes(fig).get_position().y1 < ax.get_position().y0
    assert len(ax.lines) == 3                                                   # rows only
    code, res = run(run_json, table, tmp_path / "g", "--grid", "none")
    assert code == 0 and len(figs[-1].axes[0].lines) == 0
    code, res = run(run_json, table, tmp_path / "g2", "--grid", "columns")
    assert code == 0 and len(figs[-1].axes[0].lines) == 3


def test_level_column_names_unused_composition_and_zero_bar_width(tmp_path, table, run_json, figs):
    # --col-rotation 0: names are centred under their chips (not ending at them), and the overlap is said
    code, res = run(run_json, table, tmp_path / "l", "--col-rotation", "0")
    assert code == 0, res
    labs = [t for ax in figs[-1].axes for t in ax.get_xticklabels() if t.get_text().endswith("Program 0")]
    assert labs and labs[0].get_rotation() == 0 and labs[0].get_ha() == "center"
    assert any("--col-rotation 0" in w for w in res["warnings"])
    # --composition without --bar-labels is said, not silently dropped
    comp = tmp_path / "c.composition.tsv"
    comp.write_text("roi\tlayer\tK\tname\tcolor\tmass\tn_molecules\tfraction\tcoverage\n")
    code, res = run(run_json, table, tmp_path / "c", "--composition", str(comp))
    assert code == 0 and any("--composition" in w and "not used" in w for w in res["warnings"]), res
    code, res = run(run_json, table, tmp_path / "z", "--bars", "right", "--right-bar-mm", "0")
    assert code == 4 and "--right-bar-mm" in res["message"]
