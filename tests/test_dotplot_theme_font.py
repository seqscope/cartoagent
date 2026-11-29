"""`plot dotplot --theme-font-pt PT` and level theme headings that lean over a neighbour with room.

Text positions and sizes are read from the drawn figure (matplotlib text objects and their rendered boxes)."""

import json

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import dotplot as D, plotting as P
from cartoagent.errors import UserFixableError

BLOCKS = (("Programs", ["0 Myonuclei", "1 Fibro", "2 NMJ"]), ("Cells", ["A", "B"]))
NARROW = 2.7      # mm per cell: three columns are 8.1 mm, less than one 6 pt word such as "Myofiber"


def _genes(n, p):
    return [f"{p}{i}" for i in range(n)]


def tidy(themes, blocks=BLOCKS, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for b, labs in blocks:
        for th, gs in themes:
            for g in gs:
                for lab, s in zip(labs, rng.dirichlet(np.ones(len(labs)))):
                    rows.append({"block": b, "label": lab, "colour": "#3366cc", "gene": g, "theme": th,
                                 "share_within_method": s, "log2_enrichment": rng.normal(0, 4)})
    return pd.DataFrame(rows)


# the case of the request: three one- or two-word headings over three narrow columns each
TIGHT = [("Myofiber", _genes(3, "M")), ("Neonatal / embryonic", _genes(3, "N")), ("Maturing", _genes(3, "T"))]
# the same, with a short heading on the right: the middle one can lean over its columns
ROOM = [("Myofiber", _genes(3, "M")), ("Neonatal / embryonic", _genes(3, "N")), ("NMJ", _genes(3, "J"))]


def _heads(fig):
    """[(text, rendered box)] of the theme headings (the texts of the first block's axes)."""
    r = P.renderer(fig)
    return [(t, t.get_window_extent(r)) for t in fig.axes[0].texts if t.get_text()]


def _leaders(fig):
    return [ln for ln in fig.axes[0].lines if ln.get_linewidth() == pytest.approx(0.3)]


def _no_overlap(boxes):
    for i, (a, A) in enumerate(boxes):
        for b, B in boxes[i + 1:]:
            assert not (A.x0 < B.x1 and B.x0 < A.x1 and A.y0 < B.y1 and B.y0 < A.y1), (a.get_text(), b.get_text())


def _said(caplog):
    return [r.getMessage() for r in caplog.records if "theme heading" in r.getMessage()]


def test_tight_headings_are_raised_with_a_warning_that_names_theme_font_pt(caplog):
    """Reproduces the request: at 6 pt the three headings need more room than the nine columns give (no
    neighbour has any to spare), so one is raised, and the warning says which option keeps it level."""
    with caplog.at_level("WARNING", logger="cartoagent"):
        fig, info = D.plot_dotplot(tidy(TIGHT), cell_mm=NARROW, theme_headings="level")
    said = _said(caplog)
    assert len(said) == 1 and "--theme-font-pt" in said[0] and "now 6 pt" in said[0]
    assert len(info["raised_themes"]) == 1 and info["raised_themes"][0] in said[0]
    assert _leaders(fig)
    P.plt.close(fig)


def test_theme_font_pt_keeps_tight_headings_level(caplog):
    with caplog.at_level("WARNING", logger="cartoagent"):
        fig, info = D.plot_dotplot(tidy(TIGHT), cell_mm=NARROW, theme_headings="level", theme_font_pt=5.0)
    assert not _said(caplog)
    boxes = _heads(fig)
    assert [t.get_text() for t, _ in boxes] == ["Myofiber", "Neonatal /\nembryonic", "Maturing"]
    assert all(t.get_fontsize() == 5.0 for t, _ in boxes)                       # the headings alone
    assert all(t.get_position()[1] == pytest.approx(-0.45) for t, _ in boxes)   # one base line
    assert len({round(B.y0, 1) for _, B in boxes}) == 1
    assert not _leaders(fig)
    _no_overlap(boxes)
    genes = [t for t in fig.axes[len(BLOCKS) - 1].get_xticklabels() if t.get_text()]   # under the last block
    assert genes and all(t.get_fontsize() == 6.5 for t in genes)                # the rest keeps --font-size
    assert info["theme_font_pt"] == 5.0 and info["raised_themes"] == []
    P.plt.close(fig)


def test_heading_leans_over_a_neighbour_with_room_on_one_side(caplog):
    """'Neonatal / embryonic' is wider than its three columns and 'Myofiber' on its left leaves no room, but
    'NMJ' on its right does: the heading moves right (its centre stays over its own columns), nothing is raised."""
    with caplog.at_level("WARNING", logger="cartoagent"):
        fig, info = D.plot_dotplot(tidy(ROOM), cell_mm=NARROW, theme_headings="level")
    assert not _said(caplog) and info["raised_themes"] == []
    boxes = _heads(fig)
    assert all(t.get_position()[1] == pytest.approx(-0.45) and t.get_fontsize() == 6.0 for t, _ in boxes)
    assert not _leaders(fig)
    _no_overlap(boxes)
    mid = boxes[1][0]
    bracket_centre = (3 + 0.1 + 6 - 0.1) / 2                                    # data units: columns 3..5
    shift_mm = (mid.get_position()[0] - bracket_centre) * NARROW
    width_mm = boxes[1][1].width / fig.dpi * 25.4
    assert 0 < shift_mm <= D.HDR_MAX_SHIFT * 2.8 * NARROW                        # moved right, a little
    centre_px = fig.axes[0].transData.transform((bracket_centre, 0))[0]
    assert boxes[1][1].x0 < centre_px < boxes[1][1].x1                           # still over its own bracket
    P.plt.close(fig)


def test_spread_moves_nothing_when_nothing_runs_into_anything():
    heads = [{"cx": 4.0, "w": 3.0, "span": 6.0}, {"cx": 12.0, "w": 3.0, "span": 6.0}]
    assert D._spread(heads, 0.3, 0.0, 16.0) == pytest.approx([4.0, 12.0], abs=1e-6)
    # wider together than the room between the plot's edges: no layout
    assert D._spread([{"cx": 4.0, "w": 9.0, "span": 6.0}, {"cx": 12.0, "w": 9.0, "span": 6.0}], 0.3, 0.0,
                     16.0) is None
    # room on the right only: the left heading keeps its place at the edge and the right one moves; not when
    # that would take its centre off its own columns (more than half its bracket)
    lean = [{"cx": 4.0, "w": 8.0, "span": 6.0}, {"cx": 10.0, "w": 6.0, "span": 6.0}]
    assert D._spread(lean, 0.3, 0.0, 30.0) == pytest.approx([4.0, 11.3], abs=1e-3)
    assert D._spread([lean[0], dict(lean[1], span=2.0)], 0.3, 0.0, 30.0) is None


def _gaps_mm(fig):
    """The free space (mm, as drawn) between neighbouring headings of the base line."""
    low = sorted((B.x0, B.x1) for t, B in _heads(fig) if t.get_position()[1] == pytest.approx(-0.45))
    return [(b[0] - a[1]) / fig.dpi * 25.4 for a, b in zip(low, low[1:])]


def test_headings_of_a_plot_of_few_columns_do_not_touch_as_drawn(caplog):
    """The axis is a little wider than its columns, so a plot of four columns draws its headings closer than
    they are laid out: two that would touch are moved apart or one is raised, at any heading size."""
    few = ([("Maturing", _genes(3, "T")), ("Myofiber", ["M0"])],
           [("Maturing", _genes(2, "T")), ("Slow", ["S0"])],
           [("Glycolytic/oxidative/mixed", ["G0"]), ("Extracellular matrix", _genes(3, "E")), ("", ["Z0"])],
           [("Extracellular matrix", _genes(2, "E")), ("Glycolytic/oxidative/mixed", ["G0"]), ("Maturing", ["T0"])])
    for themes in few:
        for pt in (None, 5.0):
            fig, _ = D.plot_dotplot(tidy(themes), cell_mm=3.6, theme_headings="level", theme_font_pt=pt)
            _no_overlap(_heads(fig))
            assert all(g >= 0.14 for g in _gaps_mm(fig)), (themes, pt, _gaps_mm(fig))
            P.plt.close(fig)


def test_no_heading_is_raised_for_a_lack_of_room_elsewhere_in_the_row(caplog):
    """Three tight headings on the left can lean into the room of a wide theme; the two-word heading over two
    columns at the right end cannot fit. Only that one is raised."""
    themes = TIGHT + [("Fibroblast", _genes(5, "F")), ("NMJ", ["J0"]), ("Extracellular matrix", _genes(2, "E"))]
    with caplog.at_level("WARNING", logger="cartoagent"):
        fig, info = D.plot_dotplot(tidy(themes), cell_mm=NARROW, theme_headings="level")
    assert info["raised_themes"] == ["Extracellular matrix"] and len(_said(caplog)) == 1
    assert len(_leaders(fig)) == 1
    _no_overlap(_heads(fig))
    assert all(g >= 0.29 for g in _gaps_mm(fig))
    P.plt.close(fig)


def test_default_size_is_unchanged_and_a_larger_size_grows_the_top_margin():
    themes = [("Fast fibre", _genes(4, "F")), ("Slow", _genes(4, "S"))]
    fig0, info0 = D.plot_dotplot(tidy(themes))
    fig6, info6 = D.plot_dotplot(tidy(themes), theme_font_pt=6.0)             # the default, given
    assert (info0["width_mm"], info0["height_mm"]) == (info6["width_mm"], info6["height_mm"])
    assert [(t.get_fontsize(), t.get_position()) for t, _ in _heads(fig0)] == \
        [(t.get_fontsize(), t.get_position()) for t, _ in _heads(fig6)]
    fig8, info8 = D.plot_dotplot(tidy(themes), theme_font_pt=8.0)
    assert info8["height_mm"] == pytest.approx(info0["height_mm"] + 2 * 2.0 * 25.4 / 72 * 1.05, abs=0.01)
    top = fig8.get_size_inches()[1] * fig8.dpi
    assert all(t.get_fontsize() == 8.0 and B.y1 <= top for t, B in _heads(fig8))
    P.plt.close("all")


def test_raise_mode_shrinks_no_further_than_needed_and_never_above_the_size_given():
    themes = [("Myofiber", ["M0"]), ("Neonatal / embryonic", _genes(2, "N")), ("Maturing", ["T0"])]
    fig, _ = D.plot_dotplot(tidy(themes), theme_font_pt=4.0)
    assert all(t.get_fontsize() <= 4.0 for t, _ in _heads(fig))
    P.plt.close(fig)
    with pytest.raises(UserFixableError, match="theme-font-pt"):
        D.plot_dotplot(tidy(themes), theme_font_pt=0)


def test_command_takes_theme_font_pt(tmp_path, run_json):
    t = tmp_path / "t.dotplot.tsv"
    D.breaks_as_text(tidy(TIGHT)).to_csv(t, sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--tidy", str(t), "--theme-headings", "level", "--cell-mm",
                         str(NARROW), "--theme-font-pt", "5", "-o", str(tmp_path / "f"))
    assert code == 0, res
    assert not [w for w in res.get("warnings") or [] if "theme heading" in w]
    prov = json.loads((tmp_path / "f.dotplot.plot.provenance.json").read_text())
    assert prov["params"]["theme_font_pt"] == 5.0 and prov["params"]["raised_themes"] == []
    assert Image.open(tmp_path / "f.dotplot.png").size[0] > 100
    code, res = run_json("plot", "dotplot", "--tidy", str(t), "--theme-font-pt", "-1", "-o", str(tmp_path / "g"))
    assert code == 4
