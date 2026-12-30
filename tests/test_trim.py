"""`--trim` (cartoagent/trim.py): a figure saved with no blank border, `--trim-margin-mm`, an exact width that is
still met, a blank title that takes no room, and `figures compose --trim`.

Offline: small hand-made tables (those of tests/test_cmd_plot.py and tests/test_plot_dotplot.py), a synthetic local
Catalog for `sankey`, and images made here. Borders are read from the PNG (white pixels at each edge), page sizes
from the PDF, and text sizes from the matplotlib figure as it is saved.

`test_without_trim_the_pictures_are_as_before` draws every case with an earlier copy of the package, in another
process, and compares the PNGs pixel for pixel. It needs CARTOAGENT_BEFORE: a folder that holds that copy
(`<folder>/cartoagent/`); it is skipped without it."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import cli, figures as F, plotting as P, trim as T
from cartoagent.cli import build_parser
from cartoagent.commands import plot as C
from test_cmd_compare import BBOX, cache, synth  # noqa: F401  (fixtures)
from test_cmd_plot import (HEX, NAMES, _tsv, composition_df, crosstab_df, de_df, markers_df, pseudobulk_df,
                           similarity_df)
from test_plot_dotplot import THEMES, _inputs as dotplot_inputs

MM = 25.4
DPI = 300
PX = MM / DPI                 # one pixel in mm


# ---------------------------------------------------------------- reading what was written

def borders(png):
    """(left, top, right, bottom) white pixels at the edges of a PNG, and its (width, height)."""
    a = np.asarray(Image.open(png).convert("RGB"))
    ink = (a != 255).any(axis=2)
    cols, rows = np.flatnonzero(ink.any(axis=0)), np.flatnonzero(ink.any(axis=1))
    h, w = ink.shape
    return (int(cols[0]), int(rows[0]), w - 1 - int(cols[-1]), h - 1 - int(rows[-1])), (w, h)


def pdf_page_mm(pdf):
    from pypdf import PdfReader
    box = PdfReader(str(pdf)).pages[0].mediabox
    return float(box.width) / 72 * MM, float(box.height) / 72 * MM


def holds(page, w, h, slack=3):
    """True when a PDF or SVG page (w, h in mm) holds the PNG of w x h pixels and is at most `slack` pixels larger
    on each side: its text has other widths than on the pixel grid, and no letter of it may be cut."""
    return all(v * PX - 0.01 <= got <= (v + 2 * slack) * PX + 0.01 for got, v in zip(page, (w, h)))


def pdf_text(pdf):
    """The words of the PDF's first page, read as text (empty when the page is a picture)."""
    from pypdf import PdfReader
    return PdfReader(str(pdf)).pages[0].extract_text()


def pdf_fonts(pdf):
    from pypdf import PdfReader
    res = PdfReader(str(pdf)).pages[0].get("/Resources") or {}
    return list((res.get("/Font") or {}).keys())


@pytest.fixture
def saved(monkeypatch):
    """[(text, font size)] of every figure, sorted, read when it is saved to a file (not to a buffer)."""
    import matplotlib.figure
    from matplotlib.text import Text
    seen = {}
    orig = matplotlib.figure.Figure.savefig

    def spy(self, fname, *a, **k):
        if isinstance(fname, (str, os.PathLike)) and str(fname).endswith(".png"):
            seen[str(fname)] = sorted((t.get_text(), round(float(t.get_fontsize()), 3))
                                      for t in self.findobj(Text) if t.get_text().strip())
        return orig(self, fname, *a, **k)
    monkeypatch.setattr(matplotlib.figure.Figure, "savefig", spy)
    return seen


def run(*argv):
    """Run the command in this process; returns its result."""
    args = build_parser().parse_args([str(a) for a in argv])
    return args.func(args)


# ---------------------------------------------------------------- the cases: one per wired command

def make_inputs(d):
    """Write the small input tables into folder d; returns {case: argv without -o and the trim options}."""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    comp = _tsv(composition_df(), d / "x.composition.tsv")
    ct = _tsv(crosstab_df(), d / "x.crosstab.tsv")
    colors = _tsv(pd.DataFrame({"K": list(HEX), "name": list(NAMES.values()), "hex": list(HEX.values())}),
                  d / "f6.colors.tsv")
    mk = _tsv(markers_df(), d / "x.markers.tsv")
    pb = _tsv(pseudobulk_df(), d / "x.pseudobulk.tsv")
    de = _tsv(de_df(), d / "x.igan_vs_healthy.tidy.tsv")
    sim = _tsv(similarity_df(), d / "x.compare-models.tsv")
    img = d / "map.f6.png"
    a = (np.random.default_rng(3).random((60, 80, 3)) * 200).astype("uint8") + 20
    Image.fromarray(a).save(img)
    Path(f"{img}.json").write_text(json.dumps({"um_per_px": 0.5, "bounds": [100, 200, 140, 230]}))
    pa, pc, mkd, ca, cc = dotplot_inputs(d)
    return {
        "composition": ["plot", "composition", comp, "--missing", "--top", "3"],
        "crosstab-heatmap": ["plot", "crosstab", ct, "--roi", "glom", "--colors", f"f6:{colors}"],
        "crosstab-dot": ["plot", "crosstab", ct, "--roi", "glom", "--style", "dot", "--colors", f"f6:{colors}"],
        "markers": ["plot", "markers", mk, "-k", "2,0", "-n", "3", "--pseudobulk", pb],
        "de": ["plot", "de", de, "--style", "both", "-g", "G11"],
        "similarity": ["plot", "similarity", sim],
        "panel": ["plot", "panel", img, "--legend", f"f6:{colors}:0,1,2"],
        "dotplot": ["plot", "dotplot", "--block", f"Programs=t12-f8:{pa}:{mkd}", "--block", f"Clusters=clus:{pc}",
                    "--rows", "t12-f8:0,1,4,5,others", "--rows", "Clusters:0,1,3", "--genes", THEMES,
                    "--colors", f"t12-f8:{ca}", "--colors", f"clus:{cc}"],
    }


CASES = ["composition", "crosstab-heatmap", "crosstab-dot", "markers", "de", "similarity", "panel", "dotplot"]
WIDTH_CASES = {"crosstab-heatmap": 120.0, "crosstab-dot": 130.0}      # --print-width-mm


def pngs(res):
    return [f["png"] for f in res["figures"]]


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    d = tmp_path_factory.mktemp("trim-inputs")
    return d, make_inputs(d)


# ---------------------------------------------------------------- --trim: no border, the margin, the PDF

@pytest.mark.parametrize("case", CASES)
def test_trim_leaves_no_border(case, inputs, tmp_path):
    d, argv = inputs
    res = run(*argv[case], "-o", tmp_path / "t", "--trim")
    assert res["figures"], res
    for f in res["figures"]:
        (left, top, right, bottom), (w, h) = borders(f["png"])
        assert (left, top, right, bottom) == (0, 0, 0, 0), (case, f["png"])
        # the result and the Record give the size written, in mm, and say that the figure was trimmed
        assert f["trim"]["trimmed"] is True and f["trim"]["margin_mm"] == 0
        assert f["size_mm"] == pytest.approx([w * PX, h * PX], abs=0.01)
        rec = json.loads(Path(f["provenance"]).read_text())["params"]["trim"]
        assert rec["trimmed"] is True and rec["size_mm"] == f["size_mm"] and rec["size_px"] == [w, h]
        # the PDF page holds the PNG (a pixel or two larger at most, as the Record says), and its text is text
        # (a font and words, not a picture of them)
        pw, ph = pdf_page_mm(f["pdf"])
        assert holds((pw, ph), w, h), (case, pw, ph, w * PX, h * PX)
        assert (pw, ph) == pytest.approx(rec["vector_size_mm"], abs=0.01)
        assert pdf_fonts(f["pdf"]), f["pdf"]
        assert len(pdf_text(f["pdf"]).strip()) >= 3, f["pdf"]
    if case == "dotplot":                         # its SVG is cut as well, and it is still text
        svg = Path(res["svg"]).read_text()
        w, h = Image.open(res["figures"][0]["png"]).size
        import re
        sw, sh = (float(v) for v in re.search(r'<svg[^>]*?width="([\d.]+)pt"[^>]*?height="([\d.]+)pt"', svg,
                                              re.S).groups())
        assert holds((sw / 72 * MM, sh / 72 * MM), w, h) and "<text" in svg
        assert res["width_mm"] == pytest.approx(w * PX, abs=0.01)


@pytest.mark.parametrize("case", ["composition", "crosstab-dot", "de", "dotplot"])
def test_trim_margin_is_the_border(case, inputs, tmp_path):
    d, argv = inputs
    res = run(*argv[case], "-o", tmp_path / "m", "--trim", "--trim-margin-mm", "2")
    m = round(2 / MM * DPI)
    for f in res["figures"]:
        edge, (w, h) = borders(f["png"])
        assert edge == (m, m, m, m), (case, edge)
        assert f["trim"]["margin_mm"] == 2
        assert holds(pdf_page_mm(f["pdf"]), w, h)
    # the same figure without a margin is smaller by twice the margin
    res0 = run(*argv[case], "-o", tmp_path / "m0", "--trim")
    for f, f0 in zip(res["figures"], res0["figures"]):
        assert Image.open(f["png"]).size == tuple(v + 2 * m for v in Image.open(f0["png"]).size)


def test_trim_cuts_what_the_usual_margin_keeps(inputs, tmp_path):
    """Without --trim a figure keeps a blank border; with it the picture inside is the same, only cut."""
    d, argv = inputs
    plain = run(*argv["crosstab-dot"], "-o", tmp_path / "p")
    cut = run(*argv["crosstab-dot"], "-o", tmp_path / "c", "--trim")
    (l, t, r, b), (w, h) = borders(pngs(plain)[0])
    assert min(l, t, r, b) >= 5                                     # the 0.5 mm margin, at least
    assert "trim" not in plain["figures"][0]
    assert "trim" not in json.loads(Path(plain["figures"][0]["provenance"]).read_text())["params"]
    # the untrimmed page does not start on a whole pixel of the figure, so the two may differ by a pixel
    cw, ch = Image.open(pngs(cut)[0]).size
    assert abs(cw - (w - l - r)) <= 1 and abs(ch - (h - t - b)) <= 1


def test_trim_margin_needs_trim_and_cannot_be_negative(inputs, tmp_path, caplog):
    d, argv = inputs
    with caplog.at_level("WARNING", logger="cartoagent"):
        res = run(*argv["composition"], "-o", tmp_path / "w", "--trim-margin-mm", "2")
    assert "without --trim it is not used" in caplog.text and "trim" not in res["figures"][0]
    from cartoagent.errors import UserFixableError
    with pytest.raises(UserFixableError, match="0 or more"):
        run(*argv["composition"], "-o", tmp_path / "n", "--trim", "--trim-margin-mm", "-1")


def plot_commands(group):
    """[(name, parser)] of every `plot` subcommand; one that is itself a group (`plot table KIND`) gives its own."""
    out = []
    for name, p in next(a for a in group._actions if isinstance(a, argparse._SubParsersAction)).choices.items():
        inner = any(isinstance(a, argparse._SubParsersAction) for a in p._actions)
        out += [(f"{name} {n}", q) for n, q in plot_commands(p)] if inner else [(name, p)]
    return out


def test_every_figure_command_takes_trim():
    """Every `plot` subcommand and `sankey` have --trim and --trim-margin-mm (one adder: trim.add_options)."""
    parser = build_parser()
    subs = next(a for a in parser._actions if getattr(a, "choices", None) and "plot" in a.choices).choices
    plot = plot_commands(subs["plot"])
    assert len(plot) >= 14
    for name, p in plot + [("sankey", subs["sankey"]), ("figures compose", next(
            a for a in subs["figures"]._actions if getattr(a, "choices", None)).choices["compose"])]:
        opts = {o for a in p._actions for o in a.option_strings}
        assert {"--trim", "--trim-margin-mm"} <= opts, name


# ---------------------------------------------------------------- an exact width is still met

@pytest.mark.parametrize("case", sorted(WIDTH_CASES))
@pytest.mark.parametrize("margin", [0.0, 1.5])
def test_trim_keeps_the_print_width(case, margin, inputs, tmp_path, saved):
    d, argv = inputs
    width = WIDTH_CASES[case]
    plain = run(*argv[case], "-o", tmp_path / "p", "--print-width-mm", width)
    cut = run(*argv[case], "-o", tmp_path / "c", "--print-width-mm", width, "--trim", "--trim-margin-mm", margin)
    f = cut["figures"][0]
    (left, top, right, bottom), (w, h) = borders(f["png"])
    m = round(margin / MM * DPI)
    assert abs(w * PX - width) <= 0.1 and f["size_mm"][0] == pytest.approx(width, abs=0.1)
    assert pdf_page_mm(f["pdf"])[0] == pytest.approx(width, abs=0.1)
    assert (top, bottom) == (m, m)
    assert abs(left - m) <= 1 and abs(right - m) <= 1               # what is drawn fills the width, to the pixel
    assert f["trim"]["width_mm"] == width
    # laid out again with wider columns, not scaled: every text has the size it has without --trim
    sizes = lambda res: [s for _, s in saved[res["figures"][0]["png"]]]        # noqa: E731
    texts = lambda res: [t for t, _ in saved[res["figures"][0]["png"]]]        # noqa: E731
    assert texts(cut) == texts(plain) and sizes(cut) == sizes(plain)
    rec = json.loads(Path(f["provenance"]).read_text())["params"]
    plain_rec = json.loads(Path(plain["figures"][0]["provenance"]).read_text())["params"]
    if not margin:
        assert rec["cell_mm"] > plain_rec["cell_mm"]                # the columns took the room the border had


def test_fit_width_lays_out_again_until_the_drawing_fills_the_width():
    """trim.fit_width with a figure whose drawing is always 7.3 mm narrower than the size it is built for."""
    calls = []

    def build(x):
        calls.append(x)
        fig = P.plt.figure(figsize=P.mm(x, 30))
        ax = P.add_axes_mm(fig, 5.0, 5.0, x - 12.3, 20.0)
        ax.set_xticks([]), ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(True)
        fig.text(0.5, 0.5, "abc", fontsize=7)
        return fig, "extra"
    t = T.Trim(margin_mm=1.0, width_mm=90.0)
    (fig, extra), x = T.fit_width(build, 90.0, t, dpi=DPI)
    assert extra == "extra" and len(calls) <= 4
    box, rep = T.box(fig, DPI, t)
    ink = T.ink_width_mm(fig, DPI)
    assert abs(ink + 2.0 - 90.0) <= 0.1 and rep["size_mm"][0] == pytest.approx(90.0, abs=0.01)
    assert [tx.get_fontsize() for tx in fig.texts] == [7]
    P.plt.close("all")


def test_sankey_trim_and_total_width(synth, tmp_path, run_json, saved):  # noqa: F811
    common = ("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--no-html")
    code, js = run_json(*common, "-o", str(tmp_path / "t"), "--trim")
    assert code == 0, js
    (roi,) = js["result"]["rois"]
    edge, (w, h) = borders(roi["files"]["png"])
    assert edge == (0, 0, 0, 0)
    assert roi["size_mm"] == pytest.approx([w * PX, h * PX], abs=0.01) and roi["trim"]["trimmed"] is True
    rec = json.loads((tmp_path / "t.sankey.provenance.json").read_text())["params"]["trim"]
    assert rec["bbox"]["size_mm"] == roi["size_mm"]
    assert holds(pdf_page_mm(roi["files"]["pdf"]), w, h)
    assert pdf_fonts(roi["files"]["pdf"]) and "t12-f4" in pdf_text(roi["files"]["pdf"])
    # an exact page width: still that wide, nothing blank at its sides, the texts at their sizes
    code, js = run_json(*common, "-o", str(tmp_path / "p"), "--total-width-mm", "90")
    assert code == 0, js
    code, js = run_json(*common, "-o", str(tmp_path / "w"), "--total-width-mm", "90", "--trim")
    assert code == 0, js
    (roi,) = js["result"]["rois"]
    (left, top, right, bottom), (w, h) = borders(roi["files"]["png"])
    assert abs(w * PX - 90) <= 0.1 and (top, bottom) == (0, 0) and left <= 1 and right <= 1
    assert pdf_page_mm(roi["files"]["pdf"])[0] == pytest.approx(90, abs=0.1)
    assert saved[str(tmp_path / "w.sankey.png")] == saved[str(tmp_path / "p.sankey.png")]
    # without --trim the Record has no trim entry
    assert "trim" not in json.loads((tmp_path / "p.sankey.provenance.json").read_text())["params"]


def test_panel_strip_keeps_its_exact_size(inputs, tmp_path, caplog):
    """`plot panel --strip-mm` promises its laid-out size: --trim is not applied there, and says so."""
    d, argv = inputs
    base = [*argv["panel"][:3], "--strip-mm", "7.53", "--letter", "A", "--title", "Map", "--panel-mm", "40"]
    plain = run(*base, "-o", tmp_path / "p")
    with caplog.at_level("WARNING", logger="cartoagent"):
        cut = run(*base, "-o", tmp_path / "c", "--trim")
    assert "--trim is not applied with --strip-mm" in caplog.text
    assert Image.open(pngs(cut)[0]).size == Image.open(pngs(plain)[0]).size
    assert "trim" not in cut["figures"][0] and cut["size_mm"] == plain["size_mm"]


def test_panel_print_width_is_kept(inputs, tmp_path):
    d, argv = inputs
    res = run(*argv["panel"], "-o", tmp_path / "c", "--print-width-mm", "60", "--trim")
    (left, top, right, bottom), (w, h) = borders(pngs(res)[0])
    assert abs(w * PX - 60) <= 0.1 and (top, bottom) == (0, 0)
    assert res["size_mm"] == pytest.approx([w * PX, h * PX], abs=0.01)


# ---------------------------------------------------------------- a blank title takes no room

def _top_text(texts):
    return [t for t, _ in texts]


@pytest.mark.parametrize("case,default", [("composition", None), ("crosstab-heatmap", "glom"),
                                          ("crosstab-dot", "glom"), ("markers", "f6"),
                                          ("de", "igan_vs_healthy"), ("similarity", None)])
@pytest.mark.parametrize("blank", ["", " "])
def test_blank_title_leaves_no_line(case, default, blank, inputs, tmp_path, saved):
    d, argv = inputs
    titled = run(*argv[case], "-o", tmp_path / "a", "--title", "A title here")
    none = run(*argv[case], "-o", tmp_path / "b", "--title", blank)
    for fa, fb in zip(titled["figures"], none["figures"]):
        ta, tb = _top_text(saved[fa["png"]]), _top_text(saved[fb["png"]])
        assert "A title here" in " ".join(ta).replace("\n", " ")
        # no title text at all: neither the one given nor the default one, and no blank text in its place
        assert sorted(set(ta) - set(tb)) == [t for t in sorted(set(ta)) if "title" in t.replace("\n", " ")]
        assert set(tb) <= set(ta)
        assert Image.open(fb["png"]).size[1] < Image.open(fa["png"]).size[1]      # the line is gone
        # ... also without --trim: the top border is the usual margin, not a line of text
        (left, top, right, bottom), _ = borders(fb["png"])
        assert top <= 8, (case, top)


def test_blank_title_dotplot_and_sankey(inputs, synth, tmp_path, run_json, saved):  # noqa: F811
    d, argv = inputs
    a = run(*argv["dotplot"], "-o", tmp_path / "a")
    b = run(*argv["dotplot"], "-o", tmp_path / "b", "--title", " ")
    assert Image.open(pngs(a)[0]).size == Image.open(pngs(b)[0]).size        # no title is the default there
    common = ("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--no-html")
    for i, opts in enumerate((("--no-title",), ("--title", ""), ("--title", " "))):
        code, js = run_json(*common, "-o", str(tmp_path / f"s{i}"), *opts)
        assert code == 0, js
    sizes = {Image.open(tmp_path / f"s{i}.sankey.png").size for i in range(3)}
    assert len(sizes) == 1                                                    # a blank title is --no-title
    code, js = run_json(*common, "-o", str(tmp_path / "s9"))
    assert Image.open(tmp_path / "s9.sankey.png").size[1] > sizes.pop()[1]


def test_title_of_and_fig_title():
    from types import SimpleNamespace
    for given, want in ((None, "default"), ("Mine", "Mine"), ("", ""), ("   ", "")):
        args = SimpleNamespace(title=given)
        assert C.blank_title(args) is (want == "")
        assert C.title_of(args, "default") == want
    fig = P.plt.figure(figsize=P.mm(40, 30))
    ax = P.add_axes_mm(fig, 5, 5, 20, 10)
    assert P.fig_title(fig, " ", [ax]) is None and P.fig_title(fig, "", [ax]) is None and not fig.texts
    assert P.fig_title(fig, "T", [ax]).get_text() == "T"
    P.plt.close(fig)


# ---------------------------------------------------------------- the measuring itself

def test_ink_box_is_the_box_of_what_is_drawn():
    fig = P.plt.figure(figsize=P.mm(50, 40))
    fig.add_artist(P.Rectangle((10 / 50, 5 / 40), 20 / 50, 10 / 40, transform=fig.transFigure, facecolor="black",
                               edgecolor="none", linewidth=0))
    px = lambda v: v / MM * DPI                                                # noqa: E731
    x0, y0, x1, y1 = T.ink_box_px(fig, DPI)
    assert (x0, y0, x1, y1) == pytest.approx((px(10), px(5), px(30), px(15)), abs=1)
    # a blank text and a white, frameless patch are not drawn: they do not widen the box
    fig.text(0.95, 0.95, "   ")
    fig.add_artist(P.Rectangle((0, 0), 1, 1, transform=fig.transFigure, facecolor="white", edgecolor="none",
                               zorder=-5))
    assert T.ink_box_px(fig, DPI) == (x0, y0, x1, y1)
    # a mark outside the figure is measured too
    fig.text(1.1, 0.5, "out", ha="left")
    assert T.ink_box_px(fig, DPI)[2] > px(55)
    P.plt.close(fig)
    empty = P.plt.figure(figsize=P.mm(20, 20))
    assert T.ink_box_px(empty, DPI) is None and T.ink_width_mm(empty, DPI) == 0.0
    P.plt.close(empty)


def test_an_image_is_kept_whole_also_where_it_is_white():
    """A map with a white background, or a heatmap whose outer cells are white, is not cut into."""
    px = lambda v: v / MM * DPI                                                # noqa: E731
    fig = P.plt.figure(figsize=P.mm(60, 50))
    ax = P.add_axes_mm(fig, 10, 10, 40, 30)
    ax.set_axis_off()
    a = np.full((30, 40, 3), 255, "uint8")
    a[10:20, 15:25] = (200, 30, 30)                                            # a red square in a white map
    ax.imshow(a, aspect="auto", interpolation="nearest")
    assert T.ink_box_px(fig, DPI) == pytest.approx((px(10), px(10), px(50), px(40)), abs=1)
    P.plt.close(fig)
    fig = P.plt.figure(figsize=P.mm(60, 50))
    ax = P.add_axes_mm(fig, 10, 10, 40, 30)
    ax.set_axis_off()
    m = np.zeros((3, 4))
    m[1, 1] = 1.0                                                              # white cells all around
    ax.pcolormesh(m, cmap="Greys", vmin=0, vmax=1)
    assert T.ink_box_px(fig, DPI) == pytest.approx((px(10), px(10), px(50), px(40)), abs=1)
    P.plt.close(fig)


def test_plot_panel_trim_keeps_a_white_map_whole(tmp_path):
    a = np.full((60, 80, 3), 255, "uint8")
    a[20:40, 30:50] = (200, 30, 30)
    img = tmp_path / "map.f6.png"
    Image.fromarray(a).save(img)
    Path(f"{img}.json").write_text(json.dumps({"um_per_px": 0.5, "bounds": [100, 200, 140, 230]}))
    plain = run("plot", "panel", img, "--scale-bar", "0", "-o", tmp_path / "p")
    cut = run("plot", "panel", img, "--scale-bar", "0", "-o", tmp_path / "c", "--trim")
    def red(png):
        """(left, right, bottom) white pixels between the red square and the edges of the picture, and its width."""
        px = np.asarray(Image.open(png).convert("RGB")).astype(int)
        m = (px[..., 0] > 150) & (px[..., 1] < 90)
        cols, rows = np.flatnonzero(m.any(axis=0)), np.flatnonzero(m.any(axis=1))
        return (int(cols[0]), m.shape[1] - 1 - int(cols[-1]), m.shape[0] - 1 - int(rows[-1])), m.shape[1]
    (l, r, b), w = red(pngs(plain)[0])
    (cl, cr, cb), cw = red(pngs(cut)[0])
    # the red square is where it was in the map: the white of the map around it is still there
    # (only the usual 0.5 mm margin of the untrimmed figure is gone, about 6 pixels a side)
    assert cw == pytest.approx(w - 12, abs=2)
    assert (cl, cr, cb) == pytest.approx((l - 6, r - 6, b - 6), abs=3)
    assert cl > 100 and cr > 100 and cb > 100


def test_the_pdf_page_holds_what_the_pdf_draws(tmp_path):
    """Letters have other widths in a PDF than on the PNG's pixel grid, most of all at a coarse resolution: the
    PDF's page is the PNG's box grown by what the text drawn at its true widths adds, never smaller."""
    def fig_():
        fig = P.plt.figure(figsize=P.mm(120, 30))
        for i, s in enumerate(("Immune with a very long descriptive name (GENE1, GENE2, GENE3) fffiiilll",
                               "WWWMMM mmmwww 1111 iiii llll tttt ffff rrrr jjjj")):
            fig.text(0.98, 0.3 + 0.3 * i, s, ha="right", fontsize=6.5)
            fig.text(0.02, 0.3 + 0.3 * i, s[::-1][:20], ha="left", fontsize=6.5)
        return fig
    for dpi in (72, 100, 300):
        fig = fig_()
        png, both = T.ink_boxes_px(fig, dpi)
        assert both[0] <= png[0] and both[1] <= png[1] and both[2] >= png[2] and both[3] >= png[3]
        assert T.ink_box_px(fig, dpi) == png
        t = T.Trim()
        P.save_figure(fig, str(tmp_path / f"d{dpi}"), dpi=dpi, trim=t)
        w, h = Image.open(tmp_path / f"d{dpi}.png").size
        assert borders(tmp_path / f"d{dpi}.png")[0] == (0, 0, 0, 0) and t.report["size_px"] == [w, h]
        page = pdf_page_mm(tmp_path / f"d{dpi}.pdf")
        assert page == pytest.approx(t.report["vector_size_mm"], abs=0.01)
        assert page[0] >= w / dpi * MM - 0.01 and page[1] >= h / dpi * MM - 0.01
        assert page[0] <= (w + 6) / dpi * MM and page[1] <= (h + 6) / dpi * MM
    # with an exact width every file is that wide, and the box is set from what all the files draw
    fig = fig_()
    t = T.Trim(width_mm=115.0)
    F.save_exact(fig, str(tmp_path / "w"), dpi=100, formats=("pdf", "png"), trim=t)
    assert pdf_page_mm(tmp_path / "w.pdf")[0] == pytest.approx(Image.open(tmp_path / "w.png").size[0] / 100 * MM,
                                                              abs=0.01)
    import shutil
    if not shutil.which("pdftoppm"):
        return
    # seen in the PDF itself (drawn by pdftoppm): with a 2 mm margin, no side has less than 2 mm of white
    fig = fig_()
    P.save_figure(fig, str(tmp_path / "m"), dpi=100, trim=T.Trim(margin_mm=2.0))
    subprocess.run(["pdftoppm", "-r", "600", "-png", "-singlefile", str(tmp_path / "m.pdf"), str(tmp_path / "m.ras")],
                   check=True)
    edge, _ = borders(tmp_path / "m.ras.png")
    assert min(edge) / 600 * MM >= 2.0 - 0.06, edge


@pytest.mark.parametrize("saver", ["save_figure", "save_exact"])
def test_both_savers_trim(saver, tmp_path):
    def fig_():
        fig = P.plt.figure(figsize=P.mm(50, 40))
        ax = P.add_axes_mm(fig, 12, 10, 25, 20)
        ax.plot([0, 1], [0, 1], color="black")
        ax.set_xlabel("x label")
        return fig
    save = P.save_figure if saver == "save_figure" else F.save_exact
    t = T.Trim(margin_mm=1.0)
    paths = save(fig_(), str(tmp_path / "a"), dpi=DPI, formats=("pdf", "png", "svg"), trim=t)
    png = next(p for p in paths if str(p).endswith(".png"))
    edge, (w, h) = borders(png)
    m = round(1.0 / MM * DPI)
    assert edge == (m, m, m, m) and t.report["size_px"] == [w, h]
    assert holds(pdf_page_mm(tmp_path / "a.pdf"), w, h)
    assert "x label" in pdf_text(tmp_path / "a.pdf") and pdf_fonts(tmp_path / "a.pdf")
    assert "<image" not in (tmp_path / "a.svg").read_text()
    # a saver that takes no `trim` argument is trimmed through trim.trimming (what plot._finish does)
    with T.trimming(T.Trim()) as t2:
        save(fig_(), str(tmp_path / "b"), dpi=DPI)
    assert borders(tmp_path / "b.png")[0] == (0, 0, 0, 0) and t2.report["trimmed"] and T.active() is None
    save(fig_(), str(tmp_path / "c"), dpi=DPI)                               # and nothing lingers afterwards
    assert Image.open(tmp_path / "c.png").size != Image.open(tmp_path / "b.png").size


# ---------------------------------------------------------------- figures compose --trim

def _bordered(path, background, mode="RGB", ink=(200, 30, 30), size=(300, 200), box=(40, 30, 220, 150)):
    """An image of `background` with one filled rectangle at `box` (left, top, right, bottom)."""
    im = Image.new(mode, size, background)
    px = im.load()
    for x in range(box[0], box[2]):
        for y in range(box[1], box[3]):
            px[x, y] = ink + ((255,) if mode == "RGBA" else ())
    im.save(path, dpi=(300, 300))
    return str(path)


def test_image_box_white_black_transparent(tmp_path):
    box = (40, 30, 220, 150)
    for name, bg, mode, how in (("white", (255, 255, 255), "RGB", "#ffffff"), ("black", (0, 0, 0), "RGB", "#000000"),
                                ("clear", (0, 0, 0, 0), "RGBA", "transparent"),
                                ("near", (250, 252, 255), "RGB", "#fafcff")):
        p = _bordered(tmp_path / f"{name}.png", bg, mode)
        assert T.image_box(Image.open(p)) == (box, how), name
    # an image that is all background keeps its size; an opaque RGBA image is read by its corner colour
    Image.new("RGB", (30, 20), (255, 255, 255)).save(tmp_path / "blank.png")
    assert T.image_box(Image.open(tmp_path / "blank.png"))[0] == (0, 0, 30, 20)
    p = _bordered(tmp_path / "opaque.png", (255, 255, 255, 255), "RGBA")
    assert T.image_box(Image.open(p)) == (box, "#ffffff")
    # JPEG noise around the background stays background
    Image.open(tmp_path / "white.png").save(tmp_path / "w.jpg", quality=90)
    (x0, y0, x1, y1), _ = T.image_box(Image.open(tmp_path / "w.jpg"))
    assert abs(x0 - 40) <= 2 and abs(y0 - 30) <= 2 and abs(x1 - 220) <= 2 and abs(y1 - 150) <= 2


def test_image_box_keeps_faint_edges_and_tells_the_background(tmp_path):
    # a clean image: the faint outer pixels of a letter (9 levels off the white) and a faint halo are kept
    a = np.full((200, 300, 3), 255, "uint8")
    a[50:150, 50:250] = 0
    a[49, 50:250] = 246
    assert T.image_box(Image.fromarray(a)) == ((50, 49, 250, 150), "#ffffff")
    b = np.zeros((200, 300, 4), "uint8")
    b[50:150, 50:250] = (10, 10, 10, 255)
    b[45:50, 50:250] = (10, 10, 10, 8)
    assert T.image_box(Image.fromarray(b, "RGBA")) == ((50, 45, 250, 150), "transparent")
    # the same faint row in a JPEG is within the noise of the format
    Image.fromarray(a).save(tmp_path / "a.jpg", quality=95)
    (x0, y0, x1, y1), _ = T.image_box(Image.open(tmp_path / "a.jpg"))
    assert abs(y0 - 50) <= 2 and abs(x0 - 50) <= 2
    # a scan saved as PNG: the background varies by a few levels along the edges, and is still told
    rng = np.random.default_rng(5)
    c = (250 + rng.integers(-4, 5, (200, 300, 3))).astype("uint8")
    c[60:140, 100:200] = 20
    assert T.image_box(Image.fromarray(c))[0] == (100, 60, 200, 140)
    # what the image shows touches an edge: that edge is not cut; two corners each: the lighter colour is the page
    d = np.full((200, 300, 3), 255, "uint8")
    d[:, :60] = (200, 30, 30)
    assert T.image_box(Image.fromarray(d)) == ((0, 0, 60, 200), "#ffffff")
    e = np.full((200, 300, 3), 255, "uint8")
    e[60:140, :100] = (200, 30, 30)
    assert T.image_box(Image.fromarray(e)) == ((0, 60, 100, 140), "#ffffff")
    # nothing but background, opaque or transparent: the image keeps its size
    assert T.image_box(Image.new("RGBA", (30, 20), (0, 0, 0, 0)))[0] == (0, 0, 30, 20)
    assert T.image_box(Image.new("RGB", (30, 20), (0, 0, 0))) == ((0, 0, 30, 20), "#000000")
    # an image with no border at all is left whole
    f = (rng.random((50, 70, 3)) * 255).astype("uint8")
    assert T.image_box(Image.fromarray(f))[0] == (0, 0, 70, 50)


def test_compose_trim(tmp_path, run_json):
    w = _bordered(tmp_path / "white.png", (255, 255, 255))
    b = _bordered(tmp_path / "black.png", (0, 0, 0), ink=(30, 200, 30))
    c = _bordered(tmp_path / "clear.png", (0, 0, 0, 0), mode="RGBA", ink=(30, 30, 200))
    code, js = run_json("figures", "compose", "--row", f"{w},{b},{c}", "-o", str(tmp_path / "t"), "--width-mm",
                        "90", "--gap-mm", "3", "--dpi", "300", "--trim")
    assert code == 0, js
    r = js["result"]
    assert [p["pixels"] for p in r["panels"]] == [[180, 120]] * 3
    for p, how in zip(r["panels"], ("#ffffff", "#000000", "transparent")):
        assert p["trim"] == {"box_px": [40, 30, 220, 150], "background": how, "full_pixels": [300, 200],
                             "cut_px": {"left": 40, "top": 30, "right": 80, "bottom": 50}}
    rec = json.loads((tmp_path / "t.compose.provenance.json").read_text())
    assert rec["params"]["trim"] is True and [p["trim"]["box_px"] for p in rec["params"]["panels"]] == \
        [[40, 30, 220, 150]] * 3
    assert any("--trim" in n for n in rec["notes"])
    # on the page the three rectangles touch their cells: the only white between them is the 3 mm gap
    a = np.asarray(Image.open(tmp_path / "t.compose.png").convert("RGB")).astype(int)
    row = a[a.shape[0] // 2]
    white = (row == 255).all(axis=1)
    runs, start = [], None
    for i, v in enumerate(list(white) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append(i - start)
            start = None
    gap = 3 / MM * 300
    assert len(runs) == 2 and all(abs(n - gap) <= 2 for n in runs), runs
    assert not white[0] and not white[-1]
    for edge in (a[0], a[-1]):                                    # nothing blank above or below a rectangle
        assert np.array_equal((edge == 255).all(axis=1), white)
    # without --trim the images are placed whole, and the Record has no trim entry
    code, js = run_json("figures", "compose", "--row", f"{w},{b},{c}", "-o", str(tmp_path / "p"), "--width-mm",
                        "90", "--gap-mm", "3", "--dpi", "300")
    assert code == 0 and [p["pixels"] for p in js["result"]["panels"]] == [[300, 200]] * 3
    rec = json.loads((tmp_path / "p.compose.provenance.json").read_text())
    assert "trim" not in rec["params"] and all("trim" not in p for p in rec["params"]["panels"])
    # the margin keeps some of the image's own border (2.54 mm at the image's 300 dpi = 30 pixels, at most what
    # the image has)
    code, js = run_json("figures", "compose", "--row", w, "-o", str(tmp_path / "m"), "--trim", "--trim-margin-mm",
                        "2.54", "--dpi", "300")
    assert code == 0 and js["result"]["panels"][0]["trim"]["box_px"] == [10, 0, 250, 180]
    code, js = run_json("figures", "compose", "--row", w, "-o", str(tmp_path / "n"), "--trim", "--trim-margin-mm",
                        "-1")
    assert code == 4


def test_compose_help_says_when_images_are_cropped(capsys):
    with pytest.raises(SystemExit):
        cli.main(["figures", "compose", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "cropped only with --trim" in text and "never cropped, stretched" not in text


# ---------------------------------------------------------------- without --trim nothing changed

DRAW = """
import sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[2])
import json
from pathlib import Path
import cartoagent
from cartoagent.cli import build_parser
assert Path(cartoagent.__file__).resolve().parent.parent == Path(sys.argv[1]).resolve(), cartoagent.__file__
import test_trim
out = Path(sys.argv[3])
argv = test_trim.make_inputs(out / "in")
extra = {"crosstab-dot-print": argv["crosstab-dot"] + ["--print-width-mm", "130"],
         "crosstab-heatmap-print": argv["crosstab-heatmap"] + ["--print-width-mm", "120"],
         "panel-print": argv["panel"] + ["--print-width-mm", "60"],
         "panel-strip": argv["panel"][:3] + ["--strip-mm", "7.53", "--letter", "A", "--title", "Map"],
         "composition-titled": argv["composition"] + ["--title", "A title"]}
for name, a in {**argv, **extra}.items():
    args = build_parser().parse_args([str(v) for v in a] + ["-o", str(out / name)])
    args.func(args)
from cartoagent import plotting as P
from cartoagent.commands import sankey as SK
import test_small_options_fig2 as S
for name, opts in (("sankey", ()), ("sankey-width", ("--total-width-mm", "150")), ("sankey-notitle", ("--no-title",))):
    fig, geom, ax = S.draw(*opts)
    if "--total-width-mm" in opts:
        from cartoagent import figures as F
        F.save_exact(fig, str(out / name), dpi=300, formats=("pdf", "png"))
    else:
        P.save_figure(fig, str(out / name), dpi=300)
"""


def test_without_trim_the_pictures_are_as_before(tmp_path):
    """Every case drawn without the new options by this code and by an earlier copy of it (CARTOAGENT_BEFORE), each
    in its own process: the PNGs are the same, pixel for pixel."""
    before = os.environ.get("CARTOAGENT_BEFORE")
    if not before or not (Path(before) / "cartoagent" / "__init__.py").is_file():
        pytest.skip("CARTOAGENT_BEFORE does not name a folder with an earlier copy of the package")
    repo, tests = Path(__file__).resolve().parents[1], Path(__file__).resolve().parent
    script = tmp_path / "draw.py"
    script.write_text(DRAW)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(MPLBACKEND="Agg", CARTOAGENT_PAGES="off", SOURCE_DATE_EPOCH="1700000000")
    for name, root in (("new", repo), ("old", Path(before))):
        r = subprocess.run([sys.executable, "-P", str(script), str(root), str(tests), str(tmp_path / name)],
                           capture_output=True, text=True, env=env, cwd=str(tmp_path))
        assert r.returncode == 0, r.stderr[-3000:]
    new = sorted(p.relative_to(tmp_path / "new") for p in (tmp_path / "new").glob("*.png"))
    old = sorted(p.relative_to(tmp_path / "old") for p in (tmp_path / "old").glob("*.png"))
    assert new == old and len(new) >= 16, (new, old)
    for p in new:
        a, b = Image.open(tmp_path / "new" / p), Image.open(tmp_path / "old" / p)
        assert a.size == b.size, p
        assert np.array_equal(np.asarray(a), np.asarray(b)), p
    # the PDFs keep their page sizes too
    for p in sorted((tmp_path / "new").glob("*.pdf")):
        assert pdf_page_mm(p) == pytest.approx(pdf_page_mm(tmp_path / "old" / p.name), abs=1e-6), p.name


# ---------------------------------------------------------------- plot coloc and plot neighbours

@pytest.fixture(scope="module")
def coloc_inputs(tmp_path_factory):
    """{case: argv} of the two co-localization figures: a calls table (focus 7, four partners, nine regions) and a
    contacts table (five labels, one region drawn)."""
    from test_coloc import pairs_row
    from test_plot_neighbours_more import contacts
    d = tmp_path_factory.mktemp("coloc")
    soft, hard = [], []
    for b, f in {"31": 2.6, "32": 1.8, "33": 0.45, "34": 1.1}.items():
        for i in range(1, 10):
            if (b, i) in {("34", 3), ("34", 7)}:                 # no row: not estimated
                continue
            soft.append(pairs_row(f"R{i}", b, f, f * 0.8, f * 1.25, n_windows=4 if (b, i) == ("32", 2) else 12))
            hard.append(pairs_row(f"R{i}", b, f * 0.9, f * 0.7, f * 1.1, mode="hard"))
    _tsv(pd.DataFrame(soft), d / "x.soft.pairs.tsv")
    _tsv(pd.DataFrame(hard), d / "x.hard.pairs.tsv")
    run("coloc", "calls", d / "x.soft.pairs.tsv", d / "x.hard.pairs.tsv", "--focus", "7", "--radius", "15",
        "-o", d / "x")
    ct = d / "t.contacts.tsv"
    contacts(own=True).to_csv(ct, sep="\t", index=False, float_format="%.8g")
    nb = ["plot", "neighbours", ct, "--roi", "R1", "--min-share", "0"]
    return {"coloc-calls": ["plot", "coloc", d / "x.calls.tsv"],
            "coloc-fold": ["plot", "coloc", d / "x.calls.tsv", "--style", "fold"],
            "coloc-fold-transposed": ["plot", "coloc", d / "x.calls.tsv", "--style", "fold", "--transpose"],
            "neighbours-plain": nb,
            "neighbours-full": nb + ["--layout", "full"],
            "neighbours-heatmap": nb + ["--style", "heatmap"]}


COLOC_CASES = ["coloc-calls", "coloc-fold", "coloc-fold-transposed", "neighbours-plain", "neighbours-full",
               "neighbours-heatmap"]
COLOC_TITLES = {"coloc-calls": "neighbours of", "coloc-fold": "neighbours of",
                "coloc-fold-transposed": "neighbours of", "neighbours-plain": "15 µm disk",
                "neighbours-full": "Neighbours of each label", "neighbours-heatmap": "Neighbours of each label"}


@pytest.mark.parametrize("case", COLOC_CASES)
def test_coloc_figures_fill_an_exact_width_without_a_border(case, coloc_inputs, tmp_path, saved):
    """--print-width-mm 90 --trim: the PNG is 90 mm wide and what is drawn touches every edge; the figure is laid
    out again (wider cells), so every text keeps its size; a blank title leaves no line."""
    argv = coloc_inputs[case]
    plain = run(*argv, "-o", tmp_path / "p", "--print-width-mm", 90)
    cut = run(*argv, "-o", tmp_path / "c", "--print-width-mm", 90, "--trim")
    f = cut["figures"][0]
    (left, top, right, bottom), (w, h) = borders(f["png"])
    assert abs(w * PX - 90) <= 0.1 and cut["size_mm"][0] == pytest.approx(90, abs=0.1)
    assert pdf_page_mm(f["pdf"])[0] == pytest.approx(90, abs=0.1)
    assert (top, bottom) == (0, 0) and left <= 1 and right <= 1          # 0 mm, to the pixel
    assert f["trim"]["width_mm"] == 90 and f["trim"]["cut_mm"]["top"] > 0
    (pl, pt, pr, pb), _ = borders(plain["figures"][0]["png"])
    assert min(pl, pt, pr, pb) >= 5                                        # without --trim: the usual margin
    both = lambda res: saved[res["figures"][0]["png"]]                     # noqa: E731
    # the same words in the same sizes (a note may take one line on the wider layout where it took two)
    words = lambda res: sorted((w_, s_) for t, s_ in both(res) for w_ in t.split())    # noqa: E731
    assert words(cut) == words(plain)
    assert cut["cell_mm"][0] > plain["cell_mm"][0] if "cell_mm" in cut else True
    rec = json.loads(Path(f["provenance"]).read_text())["params"]
    assert rec["trim"]["size_mm"] == f["size_mm"] == rec["size_mm"] and rec["print_width_mm"] == 90
    # a blank title: no title text and no line kept for it
    title = COLOC_TITLES[case]
    assert any(t.startswith(title) for t, _ in both(cut)), both(cut)
    for blank in ("", " "):
        none = run(*argv, "-o", tmp_path / "n", "--print-width-mm", 90, "--trim", "--title", blank)
        g = none["figures"][0]
        texts = [t for t, _ in saved[g["png"]]]
        assert not any(t.startswith(title) for t in texts), texts
        assert set(texts) <= {t for t, _ in both(cut)}
        (left, top, right, bottom), (w2, h2) = borders(g["png"])
        assert (top, bottom) == (0, 0) and abs(w2 * PX - 90) <= 0.1 and h2 < h
        bare = run(*argv, "-o", tmp_path / "m", "--print-width-mm", 90, "--title", blank)
        (_, top, _, _), (_, h3) = borders(bare["figures"][0]["png"])
        assert top * PX < 2.0 and h3 < Image.open(plain["figures"][0]["png"]).size[1]   # no line, also untrimmed


def test_coloc_figures_trim_margin(coloc_inputs, tmp_path):
    for case in ("coloc-fold", "neighbours-plain"):
        res = run(*coloc_inputs[case], "-o", tmp_path / case, "--print-width-mm", 90, "--trim",
                  "--trim-margin-mm", 1.5)
        (left, top, right, bottom), (w, h) = borders(res["figures"][0]["png"])
        m = round(1.5 / MM * DPI)
        assert abs(w * PX - 90) <= 0.1 and (top, bottom) == (m, m) and abs(left - m) <= 1 and abs(right - m) <= 1


# ---------------------------------------------------------------- --page dark (cartoagent/page.py)

def dark_borders(png):
    """(left, top, right, bottom) black pixels at the edges of a PNG, and its (width, height)."""
    a = np.asarray(Image.open(png).convert("RGB"))
    ink = (a != 0).any(axis=2)
    cols, rows = np.flatnonzero(ink.any(axis=0)), np.flatnonzero(ink.any(axis=1))
    h, w = ink.shape
    return (int(cols[0]), int(rows[0]), w - 1 - int(cols[-1]), h - 1 - int(rows[-1])), (w, h)


def test_every_trim_command_takes_page_and_a_spec_may_set_it():
    parser = build_parser()
    subs = next(a for a in parser._actions if getattr(a, "choices", None) and "plot" in a.choices).choices
    for name, p in plot_commands(subs["plot"]) + [("sankey", subs["sankey"])]:
        page = [a for a in p._actions if "--page" in a.option_strings]
        assert page and page[0].default == "light" and tuple(page[0].choices) == ("light", "dark"), name
    from cartoagent import figspec
    _, rows = figspec.keys_of(parser, "plot panel")
    assert any(r["name"] == "page" and r["choices"] == ["light", "dark"] for r in rows)


@pytest.mark.parametrize("case,how", [("dotplot", ["--page", "dark"]), ("panel", ["--set", "page=dark"])])
def test_page_dark_is_black_trimmed_as_light_and_recorded(case, how, inputs, run_json, tmp_path):
    """A dark page: black corners, cut to what differs from black (to the same size as the light page), the
    Record says so; the light figure's Record says nothing of a page."""
    d, argv = inputs
    given = [str(a) for a in argv[case]]
    code, light = run_json(*given, "-o", str(tmp_path / "l"), "--trim")
    assert code == 0, light
    code, dark = run_json(*given, "-o", str(tmp_path / "d"), "--trim", *how)
    assert code == 0, dark
    fl, fd = light["result"]["figures"][0], dark["result"]["figures"][0]
    a = np.asarray(Image.open(fd["png"]).convert("RGB"))
    assert (a[0, 0] == 0).all() and (a[-1, -1] == 0).all()
    edge, (w, h) = dark_borders(fd["png"])
    assert edge == (0, 0, 0, 0) and (w, h) == Image.open(fl["png"]).size
    assert json.loads(Path(fd["provenance"]).read_text())["params"]["page"] == "dark"
    assert "page" not in json.loads(Path(fl["provenance"]).read_text())["params"]


def test_page_dark_swaps_neutral_ink_only_and_restores_the_figure(tmp_path):
    """Text, axes and frames turn light; an image, the faces of dots and saturated colours keep their values;
    a text drawn on the image keeps its colour; the figure is as before after the save."""
    import matplotlib.pyplot as plt
    from cartoagent import page
    P.style()
    fig = plt.figure(figsize=(2, 2), dpi=100)
    ax = fig.add_axes([0.1, 0.55, 0.8, 0.4])
    sc = ax.scatter([0, 1, 2], [0, 1, 0], c=["#ffffff", "#000000", "#e41a1c"], edgecolors="#222222")
    ax.set_title("title", color="black")
    line, = ax.plot([0, 2], [0.5, 0.5], color="#1f78b4")
    iax = fig.add_axes([0.1, 0.05, 0.8, 0.4])
    img = np.zeros((10, 10, 3))
    img[:, :5] = 1.0                                  # half white, half black
    iax.imshow(img, extent=(0, 10, 10, 0))
    iax.set_aspect("auto")                            # the image fills its axes
    on_map = iax.text(5, 5, "on map", color="white", ha="center", va="center")
    face, edge = sc.get_facecolors().copy(), sc.get_edgecolors().copy()
    with page.paging("dark"):
        F.save_exact(fig, tmp_path / "d", dpi=100, formats=("png",), close=False)
        seen = {}
        orig = fig.savefig

        def spy(*a, **k):
            seen.update(title=ax.title.get_color(), face=sc.get_facecolors().copy(), edge=sc.get_edgecolors().copy(),
                        line=line.get_color(), on_map=on_map.get_color(), page=k.get("facecolor"),
                        spine=ax.spines["left"].get_edgecolor())
            return orig(*a, **k)
        fig.savefig = spy
        F.save_exact(fig, tmp_path / "d2", dpi=100, formats=("png",), close=False)
        del fig.savefig
    F.save_exact(fig, tmp_path / "l", dpi=100, formats=("png",), close=False)
    from matplotlib.colors import to_rgba
    assert seen["page"] == "black"
    assert to_rgba(seen["title"])[:3] == pytest.approx((1, 1, 1))
    assert sum(to_rgba(seen["spine"])[:3]) / 3 > 0.8                      # INK #222222 -> #dddddd
    assert np.array_equal(seen["face"], face)                            # dots: data colours, white and black too
    assert seen["edge"][0][:3] == pytest.approx([0xdd / 255] * 3, abs=0.01)
    assert to_rgba(seen["line"]) == to_rgba("#1f78b4") and to_rgba(seen["on_map"]) == to_rgba("white")
    # restored: the next (light) save is the figure as drawn
    assert ax.title.get_color() == "black" and np.array_equal(sc.get_edgecolors(), edge)
    lp, dp = (np.asarray(Image.open(tmp_path / f"{n}.png").convert("RGB")) for n in ("l", "d"))
    assert (lp[0, 0] == 255).all() and (dp[0, 0] == 0).all()
    # the image area is the same pixels on both pages
    y0, y1, x0, x1 = 200 - 85, 200 - 15, 25, 175       # inside the image axes (rows from the top, at 100 dpi)
    assert np.array_equal(lp[y0:y1, x0:x1], dp[y0:y1, x0:x1])
    plt.close(fig)


def test_light_page_imports_nothing_and_changes_nothing(tmp_path):
    """The light page is the default: figstyle's page stays light, and the saved PNG is as without the option."""
    import matplotlib.pyplot as plt
    from cartoagent import page
    P.style()
    fig = plt.figure(figsize=(1, 1), dpi=100)
    fig.text(0.5, 0.5, "x")
    F.save_exact(fig, tmp_path / "a", dpi=100, formats=("png",), close=False)
    with page.paging("light"):
        assert page.active() == "light"
        F.save_exact(fig, tmp_path / "b", dpi=100, formats=("png",), close=False)
    plt.close(fig)
    assert (tmp_path / "a.png").read_bytes() == (tmp_path / "b.png").read_bytes()


def test_page_dark_keeps_an_outline_that_runs_off_the_map(tmp_path):
    """A white outline drawn on a map and clipped to it keeps its colour also when most of it lies outside the
    map (the centre of its box is then off the map); the map's tick labels still turn light."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgba
    from cartoagent import page
    P.style()
    fig = plt.figure(figsize=(2, 2), dpi=100)
    ax = fig.add_axes([0.2, 0.2, 0.7, 0.7])
    ax.imshow(np.zeros((10, 10, 3)), extent=(0, 10, 10, 0))
    off, = ax.plot([8, 30, 30, 8], [8, 8, 30, 30], color="white")       # mostly outside the map
    ax.set_xlim(0, 10)
    ax.set_ylim(10, 0)
    seen = {}
    with page.paging("dark"):
        orig = fig.savefig

        def spy(*a, **k):
            seen.update(off=off.get_color(), tick=ax.get_xticklabels()[0].get_color())
            return orig(*a, **k)
        fig.savefig = spy
        F.save_exact(fig, tmp_path / "d", dpi=100, formats=("png",), close=False)
        del fig.savefig
    plt.close(fig)
    assert to_rgba(seen["off"]) == to_rgba("white")
    assert sum(to_rgba(seen["tick"])[:3]) / 3 > 0.8
