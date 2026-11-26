"""`plot composition`: the looks added for small bar charts (--legend-pos, --legend-title, --no-coverage, --xlabel,
--segment-order, --bar-labels) and two fixes (--label-mode K on a grouped table, --trim and the 'coverage' heading).
Synthetic tables only."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import plotting as P

HEX = {0: "#e41a1c", 1: "#377eb8", 2: "#4daf4a", 3: "#984ea3", 4: "#ff7f00", 5: "#a65628"}
NAMES = {0: "Podocyte", 1: "Endothelium", 2: "Mesangium", 3: "Proximal tubule", 4: "Immune", 5: "Stroma"}
CELLS = {"glom": 12034, "tubule": 503, "tumor": 88}
GROUPS = ("group\tcolor\torder\tbackground\nOther\t#bdbdbd\t0\ttrue\nGlomerular\t#d62ad6\t1\tfalse\n"
          "Tubular\t#00b4d8\t2\tfalse\n\nlayer\tlabel\tgroup\n*\t0\tGlomerular\n*\t1\tGlomerular\n*\t2\tGlomerular\n"
          "*\t3\tTubular\n*\t*\tOther\n")


def _table(tmp_path, shuffle=False):
    rows = []
    for roi, base in (("glom", [0.5, 0.2, 0.15, 0.1, 0.04, 0.01]), ("tubule", [0.02, 0.1, 0.03, 0.8, 0.03, 0.02]),
                      ("tumor", [0.1, 0.1, 0.1, 0.1, 0.3, 0.3])):
        w = np.array(base) / sum(base)
        for k, f in enumerate(w):
            rows.append({"roi": roi, "layer": "t12-f48", "K": k, "name": NAMES[k], "color": HEX[k],
                         "mass": 1000 * f, "n_molecules": int(round(1000 * f)), "fraction": f, "coverage": 0.9,
                         "n_cells": CELLS[roi]})
    df = pd.DataFrame(rows)
    if shuffle:     # labels in the order 5, 4, ..., 0
        df = df.sort_values(["roi", "K"], ascending=[True, False], kind="stable")
    p = tmp_path / "x.composition.tsv"
    df.to_csv(p, sep="\t", index=False)
    return p


def _groups(tmp_path):
    g = tmp_path / "g.groups.tsv"
    g.write_text(GROUPS)
    return g


@pytest.fixture
def figs(monkeypatch):
    """The figures `plot composition` saves (texts readable after the save)."""
    got = []
    orig = P.save_figure

    def keep(fig, prefix, **kw):
        got.append(fig)
        return orig(fig, prefix, **kw)
    monkeypatch.setattr(P, "save_figure", keep)
    return got


def _renderer(fig):
    """A renderer for a figure that was saved (and closed)."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    FigureCanvasAgg(fig)
    return P.renderer(fig)


def _texts(fig):
    return [t.get_text() for ax in fig.axes for t in ax.texts]


def _legend_lines(fig):
    return [[t.get_text() for t in leg.get_texts()] for leg in fig.legends]


def _prov(prefix):
    return json.loads(Path(f"{prefix}.composition.plot.provenance.json").read_text())


NEW_KEYS = {"segment_order", "legend_pos", "legend_title", "coverage", "xlabel", "bar_labels"}


def test_defaults_record_no_new_params(tmp_path, run_json, figs):
    code, res = run_json("plot", "composition", str(_table(tmp_path)), "-o", str(tmp_path / "d"))
    assert code == 0, res
    params = _prov(tmp_path / "d")["params"]
    assert not NEW_KEYS & set(params) and "bar_labels" not in res["result"]
    fig = figs[0]
    assert "coverage" in _texts(fig) and fig.axes[0].get_xlabel() == "% of labeled mass"
    assert len(fig.legends) == 1 and fig.legends[0].get_title().get_text() == "t12-f48"


def test_label_mode_k_on_groups_shows_member_labels(tmp_path, run_json, figs):
    code, res = run_json("plot", "composition", str(_table(tmp_path)), "--groups", str(_groups(tmp_path)),
                         "--label-mode", "K", "--segment-labels", "K", "-o", str(tmp_path / "k"))
    assert code == 0, res
    lines = _legend_lines(figs[0])[0]
    # group order Other (background: its name), Glomerular (labels 0, 1, 2), Tubular (label 3); not 0 / 1 / 2
    assert lines == ["Other", "0, 1, 2", "3"]
    assert "0, 1, 2" in _texts(figs[0])


def test_segment_order(tmp_path, run_json):
    t = _table(tmp_path, shuffle=True)
    g = _groups(tmp_path)
    code, res = run_json("plot", "composition", str(t), "--groups", str(g), "-o", str(tmp_path / "a"))
    assert res["result"]["shown"]["t12-f48"] == [0, 1, 2]                 # today: group order, 'Other' first
    code, res = run_json("plot", "composition", str(t), "--groups", str(g), "--segment-order", "share",
                         "-o", str(tmp_path / "b"))
    assert code == 0 and res["result"]["shown"]["t12-f48"] == [1, 2, 0]   # by share, background last
    assert _prov(tmp_path / "b")["params"]["segment_order"] == "share"
    code, res = run_json("plot", "composition", str(t), "--segment-order", "given", "-o", str(tmp_path / "c"))
    assert code == 0 and res["result"]["shown"]["t12-f48"] == [5, 4, 3, 2, 1, 0]
    code, res = run_json("plot", "composition", str(t), "--segment-order", "share", "-o", str(tmp_path / "e"))
    code0, res0 = run_json("plot", "composition", str(t), "-o", str(tmp_path / "f"))
    assert res["result"]["shown"] == res0["result"]["shown"]             # labels: share is the default order
    code, res = run_json("plot", "composition", str(t), "--segment-order", "size", "-o", str(tmp_path / "g"))
    assert code != 0


def test_legend_pos_and_title(tmp_path, run_json, figs):
    t = str(_table(tmp_path))
    code, res = run_json("plot", "composition", t, "--legend-pos", "none", "-o", str(tmp_path / "n"))
    assert code == 0 and not figs[-1].legends
    assert _prov(tmp_path / "n")["params"]["legend_pos"] == "none"
    code, res = run_json("plot", "composition", t, "--legend-pos", "below", "--legend-title", "Factor",
                         "-o", str(tmp_path / "b"))
    assert code == 0, res
    fig = figs[-1]
    leg, ax = fig.legends[0], fig.axes[0]
    r = _renderer(fig)
    assert leg.get_window_extent(r).y1 < ax.get_tightbbox(r).y0          # under the x-axis title
    assert leg.get_title().get_text() == "Factor" and leg._ncols > 1        # lines side by side
    code, res = run_json("plot", "composition", t, "--legend-title", "", "-o", str(tmp_path / "e"))
    assert code == 0 and figs[-1].legends[0].get_title().get_text() == ""
    code, res = run_json("plot", "composition", t, "--legend-title", "a", "--legend-title", "b",
                         "-o", str(tmp_path / "x"))
    assert code == 4 and "--legend-title" in res["message"] and "t12-f48" in res["message"]


def test_no_coverage_and_xlabel(tmp_path, run_json, figs):
    t = str(_table(tmp_path))
    code, res = run_json("plot", "composition", t, "--no-coverage", "--xlabel", "% of cells", "-o", str(tmp_path / "a"))
    assert code == 0, res
    fig = figs[-1]
    assert not any(s == "coverage" or s.endswith("%") for s in _texts(fig))
    assert fig.axes[0].get_xlabel() == "% of cells"
    params = _prov(tmp_path / "a")["params"]
    assert params["coverage"] is False and params["xlabel"] == "% of cells"
    # the key moves in next to the bars
    r = _renderer(fig)
    assert fig.legends[0].get_window_extent(r).x0 - fig.axes[0].get_window_extent(r).x1 < 5 / 25.4 * fig.dpi
    code, res = run_json("plot", "composition", t, "--xlabel", "", "-o", str(tmp_path / "b"))
    assert code == 0 and figs[-1].axes[0].get_xlabel() == ""


def test_bar_labels(tmp_path, run_json, figs):
    t = str(_table(tmp_path))
    code, res = run_json("plot", "composition", t, "--bar-labels", "n_cells", "-o", str(tmp_path / "a"))
    assert code == 0, res
    assert res["result"]["bar_labels"] == {"glom|t12-f48": "12,034", "tubule|t12-f48": "503", "tumor|t12-f48": "88"}
    assert {"n_cells", "12,034", "coverage"} <= set(_texts(figs[-1]))
    assert _prov(tmp_path / "a")["params"]["bar_labels"] == "n_cells"
    code, res = run_json("plot", "composition", t, "--bar-labels", "n_molecules:sum", "--groups",
                         str(_groups(tmp_path)), "-o", str(tmp_path / "b"))
    assert code == 0, res
    assert set(res["result"]["bar_labels"].values()) == {"1,000"}
    for bad, words in (("nope", "no column 'nope'"), ("n_molecules", "n_molecules:sum"),
                       ("n_cells:mean", "COLUMN:sum"), ("name:sum", "not numbers")):
        code, res = run_json("plot", "composition", t, "--bar-labels", bad, "-o", str(tmp_path / "x"))
        assert code == 4 and words in res["message"], (bad, res)


def test_spec_sets_the_new_options(tmp_path, run_json, figs):
    spec = tmp_path / "s.yaml"
    spec.write_text("cartoagent-spec: 1\nplot composition:\n  legend-pos: none\n  no-coverage: true\n"
                    "  xlabel: '% of molecules of one gene'\n  segment-order: given\n")
    code, res = run_json("plot", "composition", str(_table(tmp_path)), "--spec", str(spec), "-o", str(tmp_path / "s"))
    assert code == 0, res
    fig = figs[-1]
    assert not fig.legends and "coverage" not in _texts(fig)
    assert fig.axes[0].get_xlabel() == "% of molecules of one gene"


def _ink(path):
    a = np.asarray(Image.open(path).convert("L")) < 255
    r, c = np.flatnonzero(a.any(1)), np.flatnonzero(a.any(0))
    return r[-1] - r[0] + 1, c[-1] - c[0] + 1


@pytest.mark.parametrize("font", ["7", "10"])
def test_trim_keeps_the_coverage_heading_whole(tmp_path, run_json, font):
    """--trim with a blank --title: no margin cuts no more than a 2 mm margin (bug: the top of 'coverage')."""
    t = str(_table(tmp_path))
    sizes = []
    for m in ("0", "2"):
        code, res = run_json("plot", "composition", t, "--title", " ", "--font-size", font, "--trim",
                             "--trim-margin-mm", m, "-o", str(tmp_path / f"m{m}"))
        assert code == 0, res
        sizes.append(_ink(tmp_path / f"m{m}.composition.png"))
    assert sizes[0] == sizes[1]
