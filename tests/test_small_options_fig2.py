"""Small print options of `plot dotplot` and `sankey`, and two notebook helpers: a tuple in `nb.step` (one option
with several values) and `notebook run --threads` (CARTOAGENT_THREADS for every step).

Offline: synthetic dot plot tables, synthetic Sankey node and flow tables drawn by `sankey.figure`, the small local
Catalog of test_cmd_compare for one run of the command, and the small notebook Runbook of tests/helpers. Every
check reads the matplotlib objects (texts, positions, sizes) or measures the written file."""

import json
import os
import re
import textwrap

import numpy as np
import pandas as pd
import pytest
from matplotlib.colors import to_rgba
from matplotlib.patches import PathPatch, Rectangle
from PIL import Image

from cartoagent import dotplot as D, nb as NBH, plotting as P
from cartoagent.cli import build_parser
from cartoagent.commands import sankey as SK
from cartoagent.errors import UserFixableError
from cartoagent.notebook import hashing as H
from helpers import notebooks as NB
from test_cmd_compare import BBOX, cache, synth  # noqa: F401  (fixtures)

# ================================================================ plot dotplot

THEMES = [("Fast fibre", ["MYH1", "MYH2", "MYH4", "ACTN3"]), ("Neonatal /\nembryonic", ["MYH3"]),
          ("Satellite cells", ["PAX7", "MYF5"])]
BLOCKS = (("Programs, a long block title", ["0 Myonuclei", "1 Fibro", "2 NMJ"]), ("Cells", ["A", "B"]))


def tidy(themes=THEMES, blocks=BLOCKS, seed=0):
    """A tidy dot plot table: shares of one gene add up to 1 within each block."""
    rng = np.random.default_rng(seed)
    rows = []
    for b, labs in blocks:
        for th, gs in themes:
            for g in gs:
                for lab, s in zip(labs, rng.dirichlet(np.ones(len(labs)))):
                    rows.append({"block": b, "label": lab, "colour": "#3366cc", "gene": g, "theme": th,
                                 "share_within_method": s, "log2_enrichment": rng.normal(0, 4)})
    return pd.DataFrame(rows)


def _bold(fig):
    return [t for t in fig.texts if t.get_fontweight() in ("bold", 700)]


def _colorbar(fig):
    fig.canvas.draw()
    for ax in fig.axes:
        labels = [t.get_text() for t in ax.get_yticklabels()]
        if "0" in labels and len(labels) == 5:
            return ax, labels
    raise AssertionError("no colour bar")


def test_dotplot_colorbar_title_is_log2_with_true_minus_signs():
    fig, _ = D.plot_dotplot(tidy())
    _, labels = _colorbar(fig)
    assert labels == ["<−6", "−3", "0", "3", ">6"]
    assert not any("-" in t for t in labels)                       # no hyphen stands in for a minus
    title = [t for t in fig.texts if "enrichment" in t.get_text()]
    assert len(title) == 1
    assert title[0].get_text().splitlines()[0] == "log$_\\mathregular{2}$ enrichment"   # mathtext: log with a sub 2
    assert D._cbar_labels(4) == ["<−4", "−2", "0", "2", ">4"]
    P.plt.close(fig)


def test_dotplot_block_titles_left_by_default():
    fig, _ = D.plot_dotplot(tidy())
    titles = _bold(fig)
    assert [t.get_text() for t in titles] == [b for b, _ in BLOCKS]
    for t in titles:
        assert t.get_ha() == "left"
        assert t.get_position()[0] * fig.get_size_inches()[0] * 25.4 == pytest.approx(1.0)   # 1 mm from the edge
    P.plt.close(fig)


def test_dotplot_block_titles_right_end_at_the_row_names():
    fig, info = D.plot_dotplot(tidy(), block_title_align="right")
    r = P.renderer(fig)
    titles = _bold(fig)
    block_axes = fig.axes[:len(BLOCKS)]
    for t, ax in zip(titles, block_axes):
        assert t.get_ha() == "right"
        names = [lab.get_window_extent(r) for lab in ax.get_yticklabels() if lab.get_text()]
        title = t.get_window_extent(r)
        assert abs(title.x1 - max(n.x1 for n in names)) < 1.0      # the same right edge (in pixels)
        assert title.x0 >= 0                                         # the margin grew: the long title fits
    left = D.plot_dotplot(tidy())[1]["width_mm"]
    assert info["width_mm"] > left                                   # the long first title needs room
    with pytest.raises(UserFixableError):
        D.plot_dotplot(tidy(), block_title_align="centre")
    P.plt.close("all")


def _headers(themes):
    m = D._Measure()
    try:
        return {h["label"]: h for h in D.theme_headers(themes, D.CELL_MM, 6.0, m)[0]}
    finally:
        m.close()


def test_dotplot_two_headers_with_their_own_lines_never_overlap():
    """Side by side over one gene each, both cannot stay level: the second gives way, and no header overlaps."""
    themes = [("Fast", ["MYH1"]), ("Neonatal /\nembryonic", ["MYH3"]), ("Slow\nfibre", ["MYH7"]),
              ("Satellite cells", ["PAX7"]), ("NMJ", ["CHRNE", "MUSK", "CHRNA1", "CHRND", "RAPSN"])]
    hs = _headers(themes)
    assert hs["Neonatal /\nembryonic"]["raise_mm"] == 0.0 and hs["Slow\nfibre"]["raise_mm"] > 0
    fig, _ = D.plot_dotplot(tidy(themes))
    r = P.renderer(fig)
    boxes = [(t.get_text(), t.get_window_extent(r)) for t in fig.axes[0].texts if t.get_text()]
    assert len(boxes) == len(themes)
    for i, (a, A) in enumerate(boxes):
        for b, B in boxes[i + 1:]:
            assert not (A.x0 < B.x1 - 0.5 and B.x0 < A.x1 - 0.5 and A.y0 < B.y1 - 0.5 and B.y0 < A.y1 - 0.5), (a, b)
    assert all(B.y1 <= fig.get_size_inches()[1] * fig.dpi for _, B in boxes)    # the top margin grew with them
    P.plt.close(fig)


def test_dotplot_headers_two_apart_and_raised_neighbours_never_overlap():
    """Five one-gene themes with long names (no line breaks of their own): a header also gives way to one two
    places before it, and raised headers that would run into each other are stacked."""
    themes = [("Proximal tubule", ["A1"]), ("Distal tubule", ["A2"]), ("Podocyte / mesangial", ["A3"]),
              ("Endothelium", ["A4"]), ("Immune cells", ["A5", "A6"])]
    hs = list(_headers(themes).values())
    for i, a in enumerate(hs):
        for b in hs[i + 1:]:
            side = a["left_mm"] < b["right_mm"] and b["left_mm"] < a["right_mm"]
            level = (a["raise_mm"] < b["raise_mm"] + b["height_mm"] and b["raise_mm"] < a["raise_mm"] + a["height_mm"])
            assert not (side and level), (a["label"], b["label"])
    assert hs[0]["raise_mm"] == 0.0                      # the first header stays at the base line


def _header_texts(fig):
    ax0 = fig.axes[0]
    return ax0, {t.get_text(): t for t in ax0.texts}


def test_dotplot_header_with_its_own_line_break_stays_level_without_a_leader():
    hs = _headers(THEMES)
    own = hs["Neonatal /\nembryonic"]                    # exactly the two given lines, never wrapped again
    assert own["raise_mm"] == 0.0 and own["given_lines"]
    assert any(h["raise_mm"] > 0 for k, h in hs.items() if k != own["label"])   # a neighbour moved up instead
    fig, _ = D.plot_dotplot(tidy())
    ax0, texts = _header_texts(fig)
    t = texts["Neonatal /\nembryonic"]
    assert t.get_position()[1] == pytest.approx(-0.45)  # level with the headers that were not raised
    xc = t.get_position()[0]
    leaders = [ln for ln in ax0.lines if ln.get_linewidth() == pytest.approx(0.3)]
    assert leaders                                       # the raised neighbour has its leader
    assert not [ln for ln in leaders if np.allclose(ln.get_xdata(), xc)]
    P.plt.close(fig)


def test_dotplot_header_without_a_line_break_is_raised_as_today():
    themes = [THEMES[0], ("Neonatal / embryonic", ["MYH3"]), THEMES[2]]
    hs = _headers(themes)
    wrapped = hs["Neonatal/\nembryonic"]                 # wrapped at ' / ', as before
    assert wrapped["raise_mm"] > 0 and not wrapped["given_lines"]
    fig, _ = D.plot_dotplot(tidy(themes))
    ax0, texts = _header_texts(fig)
    xc = texts["Neonatal/\nembryonic"].get_position()[0]
    assert [ln for ln in ax0.lines if ln.get_linewidth() == pytest.approx(0.3) and np.allclose(ln.get_xdata(), xc)]
    P.plt.close(fig)


def test_dotplot_command_takes_block_title_align(tmp_path, run_json):
    t = tmp_path / "t.dotplot.tsv"
    D.breaks_as_text(tidy()).to_csv(t, sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--tidy", str(t), "--block-title-align", "right", "-o", str(tmp_path / "r"))
    assert code == 0, res
    prov = json.loads((tmp_path / "r.dotplot.plot.provenance.json").read_text())
    assert prov["params"]["block_title_align"] == "right"
    svg = (tmp_path / "r.dotplot.svg").read_text()
    assert "Neonatal /" in svg and "embryonic" in svg and "−3" in svg



# ---------------------------------------------------------------- --theme-headings level

def _genes(n, p):
    return [f"{p}{i}" for i in range(n)]


LEVEL_THEMES = [("Fast fibre", _genes(4, "F")), ("Myofiber", _genes(3, "M")),
                ("Neonatal / embryonic", _genes(4, "N")), ("Maturing", _genes(3, "T")),
                ("Satellite cells and their niche", _genes(4, "S"))]


def _header_boxes(fig):
    r = P.renderer(fig)
    return [(t, t.get_window_extent(r)) for t in fig.axes[0].texts if t.get_text()]


def _no_two_overlap(boxes):
    for i, (a, A) in enumerate(boxes):
        for b, B in boxes[i + 1:]:
            assert not (A.x0 < B.x1 and B.x0 < A.x1 and A.y0 < B.y1 and B.y0 < A.y1), \
                (a.get_text(), b.get_text())


def test_dotplot_theme_headings_level_keeps_every_heading_on_the_base_line():
    # as before (raise): a wrapped heading next to narrow ones moves something up, with a leader line
    fig, _ = D.plot_dotplot(tidy(LEVEL_THEMES))
    assert [ln for ln in fig.axes[0].lines if ln.get_linewidth() == pytest.approx(0.3)]
    assert len({round(t.get_fontsize(), 2) for t, _ in _header_boxes(fig)}) > 1      # and some were shrunk
    P.plt.close(fig)
    fig, info = D.plot_dotplot(tidy(LEVEL_THEMES), theme_headings="level")
    boxes = _header_boxes(fig)
    texts = {t.get_text(): t for t, _ in boxes}
    assert len(boxes) == len(LEVEL_THEMES)
    assert all(t.get_position()[1] == pytest.approx(-0.45) for t in texts.values())    # one base line
    assert len({round(B.y0, 1) for _, B in boxes}) == 1                                 # the same bottom
    assert {t.get_fontsize() for t in texts.values()} == {6.0}                         # never shrunk
    assert not [ln for ln in fig.axes[0].lines if ln.get_linewidth() == pytest.approx(0.3)]   # no leader
    assert texts["Neonatal /\nembryonic"] and texts["Myofiber"] and texts["Maturing"]      # wrapped after '/'
    long = texts["Satellite\ncells and\ntheir niche"]                                   # three lines, upward
    assert long.get_window_extent(P.renderer(fig)).height > 2.5 * texts["Myofiber"].get_window_extent(
        P.renderer(fig)).height
    _no_two_overlap(boxes)
    top = fig.get_size_inches()[1] * fig.dpi
    assert all(B.y1 <= top for _, B in boxes)                                           # the margin grew
    P.plt.close(fig)


def test_dotplot_theme_headings_level_names_a_heading_that_cannot_fit(caplog):
    themes = [("Fast fibre", _genes(4, "F")), ("Myofibroblast", ["M0"]), ("Neonatal / embryonic", _genes(4, "N"))]
    with caplog.at_level("WARNING", logger="cartoagent"):
        fig, _ = D.plot_dotplot(tidy(themes), theme_headings="level")
    said = [r.getMessage() for r in caplog.records if "theme heading" in r.getMessage()]
    assert len(said) == 1 and "'Myofibroblast'" in said[0] and "never made smaller" in said[0]
    boxes = _header_boxes(fig)
    assert {t.get_fontsize() for t, _ in boxes} == {6.0}
    _no_two_overlap(boxes)
    P.plt.close(fig)
    with pytest.raises(UserFixableError, match="raise or level"):
        D.plot_dotplot(tidy(themes), theme_headings="stack")


def test_dotplot_theme_headings_level_narrow_one_gene_themes_beside_a_long_heading(caplog):
    # the published look: one-gene themes whose one word is wider than their column ("Myofiber", "Maturing") on
    # both sides of a long heading. They reach over the long heading's columns, which wraps to leave them room:
    # nothing is raised, nothing is made smaller, nothing overlaps, and nothing is warned about
    themes = [("Myofiber", ["M0"]), ("Neonatal / embryonic", _genes(6, "N")), ("Maturing", ["T0"])]
    themes5 = [("Myofiber", ["M0"]), ("Neonatal / embryonic", _genes(5, "N")), ("Maturing", ["T0"])]
    fig, _ = D.plot_dotplot(tidy(themes5))                              # raise: narrow ones go up, with leaders
    assert [ln for ln in fig.axes[0].lines if ln.get_linewidth() == pytest.approx(0.3)]
    P.plt.close(fig)
    with caplog.at_level("WARNING", logger="cartoagent"):
        fig, _ = D.plot_dotplot(tidy(themes), theme_headings="level")
    assert not [r for r in caplog.records if "theme heading" in r.getMessage()]
    boxes = _header_boxes(fig)
    assert [t.get_text() for t, _ in boxes] == ["Myofiber", "Neonatal /\nembryonic", "Maturing"]
    assert all(t.get_position()[1] == pytest.approx(-0.45) and t.get_fontsize() == 6.0 for t, _ in boxes)
    assert not [ln for ln in fig.axes[0].lines if ln.get_linewidth() == pytest.approx(0.3)]
    _no_two_overlap(boxes)
    r = P.renderer(fig)                                                 # nor the bold block titles
    _no_two_overlap(boxes[:1] + [(t, t.get_window_extent(r)) for t in fig.texts if t.get_text()][:1])
    P.plt.close(fig)
    # a wide neighbour of several words wraps narrower than its own columns to leave the one-word heading room
    m = D._Measure()
    heads, _ = D.theme_headers([("Fast fibre", _genes(4, "F")), ("Myofiber", ["M0"]), ("Slow", _genes(4, "S"))],
                               D.CELL_MM, 6.0, m, mode="level")
    assert [h["label"] for h in heads] == ["Fast\nfibre", "Myofiber", "Slow"]
    assert not any(h["raise_mm"] for h in heads)
    assert all(b["left_mm"] >= a["right_mm"] + D.HDR_LEVEL_GAP_MM - 1e-6 for a, b in zip(heads, heads[1:]))
    m.close()


def test_dotplot_theme_headings_level_no_overlap_when_some_cannot_fit(caplog):
    # headings that no wrapping can fit are raised (and named); those left on the base line are then checked
    # against each other too (two that were not neighbours before), and raised ones never sit on another text
    crowded = [
        [("Myofiber", ["M0"]), ("Neonatal /\nembryonic", _genes(2, "N")), ("Maturing", ["T0"]), ("NMJ", ["J0"]),
         ("Extracellular matrix", _genes(2, "E"))],
        [("Myofiber", ["M0"]), ("Maturing", ["T0"]), ("Regeneration", ["R0"]), ("Type IIb", ["B0"]),
         ("A/B/C-D", ["C0"]), ("", _genes(2, "Z")), ("Long heading words here", _genes(2, "L"))],
        # (over 3 columns "Slow" leaves room, and the long heading leans over them: test_dotplot_theme_font.py)
        [("Glycolytic/oxidative/mixed", _genes(2, "F")), ("Slow", _genes(1, "M"))],
    ]
    for themes in crowded:
        caplog.clear()
        with caplog.at_level("WARNING", logger="cartoagent"):
            fig, _ = D.plot_dotplot(tidy(themes), theme_headings="level")
        said = [r.getMessage() for r in caplog.records if "theme heading" in r.getMessage()]
        boxes = _header_boxes(fig)
        raised = [t for t, _ in boxes if t.get_position()[1] != pytest.approx(-0.45)]
        assert said and len(said) == len(raised)                         # each raised heading is named, once
        assert {t.get_fontsize() for t, _ in boxes} == {6.0}
        _no_two_overlap(boxes)
        top = fig.get_size_inches()[1] * fig.dpi
        assert all(B.y1 <= top for _, B in boxes)
        P.plt.close(fig)
    assert "'Glycolytic/oxidative/mixed'" in said[0] and "'Slow'" in said[0]     # the names as they were given


def test_dotplot_command_takes_theme_headings(tmp_path, run_json):
    t = tmp_path / "t.dotplot.tsv"
    D.breaks_as_text(tidy(LEVEL_THEMES)).to_csv(t, sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--tidy", str(t), "--theme-headings", "level", "-o",
                         str(tmp_path / "lv"))
    assert code == 0, res
    assert not [w for w in res.get("warnings") or [] if "theme heading" in w]
    prov = json.loads((tmp_path / "lv.dotplot.plot.provenance.json").read_text())
    assert prov["params"]["theme_headings"] == "level"
    assert Image.open(tmp_path / "lv.dotplot.png").size[0] > 100


# ================================================================ sankey

COLS = [[(0, "Myofibre", "#1f77b4", 70), (1, "Fibroblast", "#ff7f0e", 30)],
        [(0, "Fast", "#2ca02c", 40), (1, "Slow", "#d62728", 25), (2, "Fibro", "#9467bd", 20), (3, "NMJ", "#8c564b", 9),
         (4, "Tendon", "#e377c2", 5.5), (6, "Tiny", "#bcbd22", 0.5)],
        [(0, "Myonuclei", "#17becf", 95.2), (1, "Schwann", "#ffbb78", 1.2), (2, "Pericyte", "#98df8a", 1.2),
         (3, "Endothelial", "#ff9896", 1.2), (4, "Satellite", "#ffffff", 1.2)]]   # four small labelled nodes crowd


def sankey_tables(cols=COLS):
    rows = []
    for ci, c in enumerate(cols):
        tot = sum(m for *_, m in c)
        for k, lab, col, m in c:
            rows.append({"column": ci, "K": k, "label": lab, "color": col, "mass": float(m), "pct": m / tot,
                         "coverage": 1.0, "layer": f"L{ci}"})
    fl = []
    for step in range(len(cols) - 1):
        a, b = cols[step], cols[step + 1]
        tb = sum(m for *_, m in b)
        fl += [{"step": step, "K_from": ka, "K_to": kb, "mass": ma * mb / tb} for ka, *_, ma in a for kb, *_, mb in b]
    return pd.DataFrame(rows), pd.DataFrame(fl)


def sankey_args(*opts):
    args = build_parser().parse_args(["sankey", "ds", "-l", "a,b,c", "-o", "x", *opts])
    SK.check_look(args)
    return args


def draw(*opts):
    args = sankey_args(*opts)
    nodes, flows = sankey_tables()
    fig, geom = SK.figure(nodes, flows, ["Cells", "Programs", "Nuclei"], "t", args, False, 1.0, 100.0)
    return fig, geom, fig.axes[0]


def _column(geom, ci):
    return sorted((v[2], v[3]) for (c, _), v in geom["nodes"].items() if c == ci)


def _gaps(geom, ci):
    ys = _column(geom, ci)
    return [round(b[0] - a[1], 6) for a, b in zip(ys, ys[1:])]


def _labels(ax, geom, cols=COLS):
    """{(column, K): (label Text, node centre y)} of every labelled node."""
    pct = {(ci, k): m / sum(x[-1] for x in c) for ci, c in enumerate(cols) for k, _, _, m in c}
    name = {(ci, k): lab for ci, c in enumerate(cols) for k, lab, _, _ in c}
    by_text = {t.get_text(): t for t in ax.texts}
    out = {}
    for key, (_, _, y0, y1) in geom["nodes"].items():
        t = by_text.get(f"{name[key]} {100 * pct[key]:.0f}%")
        if t is not None:
            out[key] = (t, (y0 + y1) / 2)
    return out


def test_sankey_defaults_are_todays():
    fig, geom, ax = draw()
    assert geom["width"] == SK.WIDTH_MM == 110
    assert set(_gaps(geom, 1)) == {1.6, 0.56}                      # 0.56 next to the unlabelled 'Tiny' node
    tops = [_column(geom, ci)[0][0] for ci in range(3)]
    assert tops[1] == pytest.approx(0) and tops[0] > 0 and tops[2] > 0   # shorter columns centred
    assert {p.get_alpha() for p in ax.patches if isinstance(p, PathPatch)} == {0.45}
    middle = [t for (ci, _), (t, _) in _labels(ax, geom).items() if ci == 1]
    assert middle and all(t.get_bbox_patch() is not None for t in middle)
    nodes = [p for p in ax.patches if isinstance(p, Rectangle) and p.get_zorder() == 3]
    assert {p.get_edgecolor()[3] for p in nodes} == {0.0, 1.0}      # an edge on the near-white node only
    assert [ln for ln in ax.lines]                                  # crowded labels moved apart, with leaders
    P.plt.close(fig)


def test_sankey_align_top():
    fig, geom, _ = draw("--align", "top")
    assert [_column(geom, ci)[0][0] for ci in range(3)] == [0.0, 0.0, 0.0]
    P.plt.close(fig)


def test_sankey_node_gap_mm():
    fig, geom, _ = draw("--node-gap-mm", "1")
    assert set(_gaps(geom, 1)) == {1.0, 0.35}
    fig2, geom2, _ = draw("--node-gap-mm", "2,0.2")
    assert set(_gaps(geom2, 1)) == {2.0, 0.2}
    assert SK.node_gaps(None) == (1.6, pytest.approx(0.56))
    for bad in ("a", "1,2,3", "-1"):
        with pytest.raises(UserFixableError, match="--node-gap-mm"):
            SK.node_gaps(bad)
    P.plt.close("all")


def test_sankey_label_collide_down():
    fig, geom, ax = draw()
    spread = _labels(ax, geom)
    assert any(y_text < yc - 0.3 for (t, yc) in spread.values() for y_text in [t.get_position()[1]])   # moved up
    assert ax.lines
    fig2, geom2, ax2 = draw("--label-collide", "down")
    down = _labels(ax2, geom2)
    assert not ax2.lines                                             # no leader lines
    line_h = P.FONT_SIZE * P.PT_TO_MM * 1.15
    for ci in range(3):
        col = sorted((yc, t.get_position()[1]) for (c, _), (t, yc) in down.items() if c == ci)
        assert all(y >= yc - 1e-9 for yc, y in col)                 # never moved up
        ys = [y for _, y in col]
        assert all(b - a >= line_h - 1e-9 for a, b in zip(ys, ys[1:]))
    assert any(t.get_position()[1] > yc + 0.3 for t, yc in down.values())   # some were pushed down
    P.plt.close("all")


def test_sankey_no_label_box_keeps_the_halo():
    fig, geom, ax = draw("--no-label-box")
    middle = [t for (ci, _), (t, _) in _labels(ax, geom).items() if ci == 1]
    assert middle
    for t in middle:
        assert t.get_bbox_patch() is None and t.get_path_effects()
    P.plt.close(fig)


def test_sankey_band_alpha_and_node_outline_color():
    fig, _, ax = draw("--band-alpha", "0.8", "--node-outline-color", "#ff0000")
    assert {p.get_alpha() for p in ax.patches if isinstance(p, PathPatch)} == {0.8}
    nodes = [p for p in ax.patches if isinstance(p, Rectangle) and p.get_zorder() == 3]
    assert {tuple(p.get_edgecolor()) for p in nodes} == {to_rgba("#ff0000")}
    assert {p.get_linewidth() for p in nodes} == {0.3}
    fig2, _, ax2 = draw("--node-outline", "0.6", "--node-outline-color", "black")
    nodes = [p for p in ax2.patches if isinstance(p, Rectangle) and p.get_zorder() == 3]
    assert {tuple(p.get_edgecolor()) for p in nodes} == {to_rgba("black")} and {p.get_linewidth() for p in nodes} \
        == {0.6}
    fig3, _, ax3 = draw("--node-outline", "0.6")                      # as before: dark grey
    assert {tuple(p.get_edgecolor()) for p in ax3.patches if isinstance(p, Rectangle) and p.get_zorder() == 3} \
        == {to_rgba(SK.NODE_OUTLINE)}
    for bad in (("--band-alpha", "1.5"), ("--node-outline-color", "notacolour")):
        with pytest.raises(UserFixableError):
            sankey_args(*bad)
    P.plt.close("all")


def test_sankey_total_width_mm_is_the_whole_figure():
    fig, geom, ax = draw("--total-width-mm", "150")
    w_mm = fig.get_size_inches()[0] * 25.4
    assert w_mm == pytest.approx(150)
    assert geom["width"] < 150
    r = P.renderer(fig)
    px = fig.get_size_inches()[0] * fig.dpi
    for t in ax.texts + fig.texts:                                   # every label lies inside the page
        bb = t.get_window_extent(r)
        assert bb.x0 >= 0 and bb.x1 <= px, t.get_text()
    fig2, geom2, _ = draw("--total-width-mm", "120")
    assert fig2.get_size_inches()[0] * 25.4 == pytest.approx(120) and geom2["width"] == pytest.approx(
        geom["width"] - 30)
    with pytest.raises(UserFixableError, match="leaves"):
        draw("--total-width-mm", "30")
    with pytest.raises(UserFixableError, match="not both"):
        sankey_args("--width", "100", "--total-width-mm", "150")
    P.plt.close("all")


CROWDED = [COLS[0], COLS[1],
           [(0, "Myonuclei", "#17becf", 88.0)] + [(i, f"Small label number {i}", "#ffbb78", 1.5) for i in range(1, 9)]]


def draw_cols(cols, *opts, title="t"):
    args = sankey_args(*opts)
    nodes, flows = sankey_tables(cols)
    fig, geom = SK.figure(nodes, flows, ["Cells", "Programs", "Nuclei"], title, args, False, 1.0, 100.0)
    return fig, geom, fig.axes[0]


def _boxes(fig):
    r = P.renderer(fig)
    return [(t.get_text(), t.get_window_extent(r)) for t in fig.axes[0].texts + fig.texts if t.get_text()]


def _overlapping(fig):
    bs = _boxes(fig)
    return [(a, b) for i, (a, A) in enumerate(bs) for b, B in bs[i + 1:]
            if A.x0 < B.x1 - 0.5 and B.x0 < A.x1 - 0.5 and A.y0 < B.y1 - 0.5 and B.y0 < A.y1 - 0.5]


def _outside(fig):
    w, h = fig.get_size_inches() * fig.dpi
    return [t for t, b in _boxes(fig) if b.x0 < -0.5 or b.x1 > w + 0.5 or b.y0 < -0.5 or b.y1 > h + 0.5]


@pytest.mark.parametrize("opts", [(), ("--total-width-mm", "130"), ("--total-width-mm", "130", "--align", "top",
                                                                   "--node-gap-mm", "1,0.3", "--bold-labels")])
def test_sankey_label_collide_down_on_a_crowded_column_overlaps_nothing(opts):
    """Eight small nodes at the bottom of a column: their labels run below the diagram. The figure grows by that
    much, the footers move below the lowest label, and no text overlaps another or leaves the page."""
    plain, geom0, _ = draw_cols(CROWDED, *opts)
    fig, geom, ax = draw_cols(CROWDED, *opts, "--label-collide", "down")
    below = geom["label_bottom"] - geom["height"]
    assert below > 2 and geom0["label_bottom"] == geom0["height"]
    assert fig.get_size_inches()[1] * 25.4 == pytest.approx(plain.get_size_inches()[1] * 25.4 + below)
    assert fig.get_size_inches()[0] == pytest.approx(plain.get_size_inches()[0])
    assert _overlapping(fig) == [] and _outside(fig) == []
    foot = [t for t in ax.texts if t.get_text().startswith("coverage")]
    assert len(foot) == 3 and {t.get_position()[1] for t in foot} == {geom["label_bottom"] + 2.2}
    assert not ax.lines
    P.plt.close("all")


def test_sankey_total_width_mm_measures_its_margins():
    """The side margins are the measured labels (no estimate left over), and a width that cannot hold the middle
    labels and the titles is refused with the least width that does."""
    fig, geom, ax = draw_cols(CROWDED, "--total-width-mm", "140", "--label-collide", "down")
    px = fig.get_size_inches()[0] * fig.dpi
    mm = lambda v: v / fig.dpi * 25.4   # noqa: E731
    labels = [b for t, b in _boxes(fig) if t.endswith("%") and not t.startswith("coverage")]
    assert 0.5 <= mm(min(b.x0 for b in labels)) <= 3.0              # the widest left label, 1 to 3 mm from the edge
    assert 0.5 <= mm(px - max(b.x1 for b in labels)) <= 3.0
    assert _outside(fig) == [] and _overlapping(fig) == []
    with pytest.raises(UserFixableError, match=r"give at least (\d+) mm") as e:
        draw_cols(CROWDED, "--total-width-mm", "80")
    least = int(str(e.value).split("give at least ")[1].split()[0])
    fig2, *_ = draw_cols(CROWDED, "--total-width-mm", str(least))  # the width the message names does fit
    assert _outside(fig2) == [] and _overlapping(fig2) == []
    long = "A very long title of a Sankey that is wider than a page of ninety millimetres can hold " * 2
    fig3, *_ = draw_cols(CROWDED, "--total-width-mm", str(least), title=long)
    assert _outside(fig3) == []                                      # the title is set smaller, not cut
    P.plt.close("all")


def test_sankey_command_with_the_print_options(synth, tmp_path, run_json):  # noqa: F811
    out = tmp_path / "p"
    code, js = run_json("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--no-html", "--dpi", "100",
                        "--align", "top", "--node-gap-mm", "1,0.3", "--label-collide", "down", "--no-label-box",
                        "--band-alpha", "0.3", "--node-outline-color", "black", "--total-width-mm", "90",
                        "-o", str(out))
    assert code == 0, js
    look = json.loads((tmp_path / "p.sankey.provenance.json").read_text())["params"]["look"]
    assert look == {"width_mm": None, "total_width_mm": 90.0, "align": "top", "node_gap_mm": [1.0, 0.3],
                    "label_collide": "down", "label_box": False, "band_alpha": 0.3, "node_outline": None,
                    "node_outline_color": "black"}
    w, _ = Image.open(tmp_path / "p.sankey.png").size
    assert abs(w - 90 / 25.4 * 100) <= 1                             # the PNG is the page width, not cropped
    box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)", (tmp_path / "p.sankey.pdf").read_bytes())
    assert float(box.group(1)) / 72 * 25.4 == pytest.approx(90, abs=0.01)   # and so is the PDF page


# ================================================================ notebooks

def test_nb_step_tuple_is_one_option_with_several_values():
    assert NBH._option_args({"rect": (0, 0, 10.5, 10)}) == ["--rect", "0", "0", "10.5", "10"]
    assert NBH._option_args({"layer": ["a", "b"]}) == ["--layer", "a", "--layer", "b"]
    assert NBH._option_args({"rect": [(0, 0, 1, 1), (2, 2, 3, 3)]}) == \
        ["--rect", "0", "0", "1", "1", "--rect", "2", "2", "3", "3"]
    assert NBH._option_args({"g": ("A",), "top_only": True, "pad": None}) == ["-g", "A", "--top-only"]


def test_nb_step_with_a_tuple_hashes_stably():
    """A tuple is a constant like a list: the cell is a step, a name set to a tuple is carried, and the hash of the
    cell does not change from one reading to the next."""
    step = 'nb.step("roi make", rect=(0, 0, 200, 200), name="box", out="results/box")'
    assert H.classify(step) == "step"
    assert H.classify("RECT = (0, 0, 200, 200)") == "constants"
    assert H.cell_sha256(step) == H.cell_sha256(step + "\n\n")
    assert H.cell_sha256(step) != H.cell_sha256(step.replace("(0, 0, 200, 200)", "[0, 0, 200, 200]"))


ENV_SCRIPT = textwrap.dedent('''\
    """Write the CARTOAGENT_THREADS this step sees."""
    import argparse
    import os
    from pathlib import Path

    from cartoagent import record

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out + ".txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(os.environ.get("CARTOAGENT_THREADS", "unset") + "\\n")
    record.write(a.out, outputs=[out], script=__file__)
    ''')


def test_notebook_run_threads_reach_the_steps(checkout, workspace, monkeypatch, run_json):
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from cartoagent import notebook as NBK
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK", "CARTOAGENT_THREADS"):
        monkeypatch.delenv(name, raising=False)
    fx = NB.fixture_runbook(workspace / "personal", made=False)
    (fx.loose / "scripts" / "env.py").write_text(ENV_SCRIPT)
    NB.write_nb(fx.loose_nb, ["from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=[])",
                              'nb.script("scripts/env.py", out="cache/env")'])
    seen = fx.loose / "cache" / "env.txt"
    root = str(fx.root)

    code, out = run_json("notebook", "run", "02-loose", "--threads", "3", "--runbook", root)
    assert code == 0, out
    assert seen.read_text().strip() == "3"
    assert "CARTOAGENT_THREADS" not in os.environ                   # put back after the run

    code, out = run_json("-t", "5", "notebook", "run", "02-loose", "--runbook", root)   # the global option
    assert code == 0, out
    assert seen.read_text().strip() == "5"

    monkeypatch.setenv("CARTOAGENT_THREADS", "7")
    code, out = run_json("notebook", "run", "02-loose", "--runbook", root)                 # neither: as it is
    assert code == 0, out
    assert seen.read_text().strip() == "7" and os.environ["CARTOAGENT_THREADS"] == "7"


def test_notebook_step_with_a_tuple_runs_and_stays_up_to_date(checkout, workspace, monkeypatch, run_json):
    """A real run: the tuple reaches `roi make` as one --rect with four values, a list of tuples as two, and the
    notebook is up to date after the run, after a second run, and after a run with another thread count."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from cartoagent import notebook as NBK
    from cartoagent.notebook import status
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK", "CARTOAGENT_THREADS"):
        monkeypatch.delenv(name, raising=False)
    fx = NB.fixture_runbook(workspace / "personal", made=False)
    NB.write_nb(fx.loose_nb, [
        "from cartoagent.nb import notebook\n\n"
        'nb = notebook(needs=[], makes=["results/box.geojson", "results/two.rois.geojson", "results/two.two_1.geojson", '
        '"results/two.two_2.geojson"])',
        "RECT = (0, 0, 200, 200)",
        'nb.step("roi make", rect=RECT, name="box", out="results/box")',
        'nb.step("roi make", rect=[(0, 0, 10, 10), (20, 20, 30, 40)], name="two", out="results/two")'])
    root, nb_rel = str(fx.root), fx.rel(fx.loose_nb)

    def row():
        return next(r for r in status.judge(fx.root)["notebooks"] if r["notebook"] == nb_rel)

    code, out = run_json("notebook", "run", "02-loose", "--runbook", root)
    assert code == 0, out
    box = json.loads((fx.loose / "results" / "box.geojson").read_text())
    ring = box["geometry"]["geometry"]["coordinates"][0][0]
    assert {tuple(p) for p in ring} == {(0, 0), (200, 0), (200, 200), (0, 200)}
    assert len(json.loads((fx.loose / "results" / "two.rois.geojson").read_text())["features"]) == 2
    argv = json.loads(next((fx.loose / "results").glob("box*provenance.json")).read_text())["argv"]
    i = argv.index("--rect")
    assert argv[i:i + 5] == ["--rect", "0", "0", "200", "200"] and argv.count("--rect") == 1
    first = row()
    assert first["categories"] == ["up-to-date"] and first["out_of_date"] is False, first["why"]

    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)   # nothing of it to redo
    assert code == 0, out
    assert nb_rel not in [r["notebook"] for r in out["result"]["ran"]]
    code, out = run_json("notebook", "run", "02-loose", "--threads", "2", "--runbook", root)   # a second run
    assert code == 0, out
    again = row()
    assert again["categories"] == ["up-to-date"] and again["out_of_date"] is False, again
