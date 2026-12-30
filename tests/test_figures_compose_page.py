"""`cartoagent figures compose` on a fixed page: US letter by default, margins, the figure tag, panels at their own
size, gaps and options per row and per image, corner letters, the size of the smallest text. Plain coloured
rectangles at 254 dpi (10 pixels = 1 mm), so that every place is a round number."""

import json
import logging
import re
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cartoagent import cli, figspec, figures as F, tools
from cartoagent.cli import build_parser
from cartoagent.commands._figures import compose as C
from cartoagent.errors import UserFixableError
from test_figures_compose_pdf import compose, drawn, plot, record

pypdf = pytest.importorskip("pypdf")

RED, GREEN, BLUE, OCHRE = (200, 30, 30), (30, 160, 30), (30, 30, 200), (200, 160, 30)
NEW_KEYS = {"panel_size", "row_gap_mm", "stack_gap_mm", "letter_place", "letter_font", "row_gaps_mm", "image_options",
            "fixed_page", "tag"}


@pytest.fixture(autouse=True)
def _tools(monkeypatch):
    monkeypatch.setitem(cli._OUT, "json", False)            # a --json call of an earlier test keeps stdout for itself
    tools.configure()
    yield
    tools.configure()


def rect(path, w_mm, h_mm, color=RED, dpi=254):
    """A plain rectangle of w x h mm at `dpi` (None: the file records no dpi)."""
    Image.new("RGB", (round(w_mm * 10), round(h_mm * 10)), color).save(path, **({"dpi": (dpi, dpi)} if dpi else {}))
    return str(path)


@pytest.fixture
def four(tmp_path):
    return [rect(tmp_path / f"{n}.png", w, h, c) for n, w, h, c in
            (("a", 50, 30, RED), ("b", 40, 20, GREEN), ("c", 60, 10, BLUE), ("d", 60, 15, OCHRE))]


def rows(four):
    a, b, c, d = four
    return ["--row", f"{a},{b}", "--row", f"{c}+{d}"]


OWN = ["--margin-mm", "5,top=3", "--panel-size", "own", "--gap-mm", 2, "--row-gap-mm", 4, "--stack-gap-mm", 1,
       "--dpi", 254]


def boxes(res):
    return [[p[k] for k in ("x_mm", "y_mm", "width_mm", "height_mm")] for p in res["panels"]]


def image(prefix, ext="png"):
    return np.asarray(Image.open(f"{prefix}.compose.{ext}").convert("RGB")).astype(int)


# ---------------------------------------------------------------- the default page

def test_the_default_page_is_letter(four, tmp_path):
    a, b, c, d = four
    res = compose("--row", f"{a},{b}", "--dpi", 254, "-o", tmp_path / "p")
    assert (res["width_mm"], res["height_mm"]) == (215.9, 279.4) and image(tmp_path / "p").shape == (2794, 2159, 3)
    assert res["fixed_page"]["margins_mm"] == {"left": 5.08, "right": 5.08, "top": 2.54, "bottom": 5.08}
    (ax, ay, aw, ah), (bx, by, bw, bh) = boxes(res)
    assert ax == 5.08 and ay == by == 2.54 and ah == pytest.approx(bh, abs=0.002)     # one height, from the top margin
    assert bx + bw == pytest.approx(215.9 - 5.08, abs=0.002)                          # the row fills the width
    rec = record(tmp_path / "p")["params"]
    assert rec["fixed_page"]["size_mm"] == [215.9, 279.4] and rec["width_mm"] == 215.9
    assert set(rec) & NEW_KEYS == {"fixed_page"}
    # panels that are too tall are made smaller as a block and centred; the page keeps its size
    tall = rect(tmp_path / "tall.png", 50, 100)
    res = compose("--row", tall, "--dpi", 100, "-o", tmp_path / "t")
    (x, y, w, h), = boxes(res)
    assert (res["width_mm"], res["height_mm"]) == (215.9, 279.4)
    assert y == 2.54 and y + h == pytest.approx(279.4 - 5.08, abs=0.002) and x + w / 2 == pytest.approx(215.9 / 2, abs=0.002)


@pytest.mark.parametrize("size", [("--width-mm", 180), ("--max-height-mm", 100), ("--page-size", "none"),
                                  ("--width-mm", 100, "--page-size", "none")])
def test_a_width_or_a_height_alone_gives_a_page_as_large_as_its_panels(four, tmp_path, size):
    res = compose(*rows(four), *size, "--dpi", 100, "--letters", "-o", tmp_path / "p")
    rec = record(tmp_path / "p")["params"]
    assert not set(rec) & NEW_KEYS and "fixed_page" not in res and "scale" not in res["panels"][0]
    assert res["panels"][0]["x_mm"] == 0 and res["height_mm"] < 279
    last = res["panels"][-1]
    assert last["y_mm"] + last["height_mm"] == pytest.approx(res["height_mm"], abs=0.002)


def test_page_none_is_the_page_of_the_default_width(four, tmp_path):
    compose(*rows(four), "--page-size", "none", "--dpi", 100, "-o", tmp_path / "a")
    compose(*rows(four), "--width-mm", 180, "--dpi", 100, "-o", tmp_path / "b")
    assert (tmp_path / "a.compose.png").read_bytes() == (tmp_path / "b.compose.png").read_bytes()


def test_other_page_sizes(four, tmp_path):
    for size, want in (("a4", (210, 297)), ("100x80", (100, 80)), ("120.5 X 90", (120.5, 90))):
        res = compose("--row", four[0], "--page-size", size, "--dpi", 100, "-o", tmp_path / "p")
        assert (res["width_mm"], res["height_mm"]) == want
    # a width inside the page: the panels are narrower and centred
    res = compose("--row", four[0], "--page-size", "letter", "--width-mm", 100, "--dpi", 100, "-o", tmp_path / "p")
    assert boxes(res)[0][0] == pytest.approx((215.9 - 100) / 2, abs=0.002) and res["width_mm"] == 215.9


# ---------------------------------------------------------------- panels at their own size

def test_own_size(four, tmp_path):
    res = compose(*rows(four), *OWN, "-o", tmp_path / "p")
    assert boxes(res) == [[5, 3, 50, 30], [57, 3, 40, 20], [5, 37, 60, 10], [5, 48, 60, 15]]
    assert [p["scale"] for p in res["panels"]] == [1] * 4 and res["fixed_page"]["fit"] == 1
    page = image(tmp_path / "p")
    assert page.shape == (2794, 2159, 3)
    for (x, y, w, h), c in zip(boxes(res), (RED, GREEN, BLUE, OCHRE)):
        x0, y0, x1, y1 = (round(v * 10) for v in (x, y, x + w, y + h))
        assert (page[y0:y1, x0:x1] == c).all()                          # not resampled: every pixel of the panel
        assert (page[y0:y1, x0 - 1] == 255).all() and (page[y1, x0:x1] == 255).all()
    rec = record(tmp_path / "p")["params"]
    assert rec["panel_size"] == "own" and rec["row_gap_mm"] == 4 and rec["stack_gap_mm"] == 1
    assert "image_options" not in rec and "row_gaps_mm" not in rec and rec["rows"] == [[[four[0]], [four[1]]], [four[2:]]]


def test_own_size_without_a_fixed_page(four, tmp_path):
    res = compose(*rows(four), "--panel-size", "own", "--width-mm", 110, "--dpi", 254, "-o", tmp_path / "p")
    assert boxes(res)[1] == [52, 0, 40, 20] and (res["width_mm"], res["height_mm"]) == (110, 30 + 2 + 10 + 2 + 15)


def test_a_row_too_wide_is_made_smaller_as_a_whole(tmp_path, caplog):
    a, b = (rect(tmp_path / f"{n}.png", 150, 20) for n in "ab")
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        res = compose("--row", f"{a},{b}", *OWN, "--gap-mm", 5, "-o", tmp_path / "p")
    s = 200.9 / 300
    assert [p["scale"] for p in res["panels"]] == [round(s, 4)] * 2
    assert boxes(res)[1] == [pytest.approx(v, abs=0.001) for v in (5 + 150 * s + 5, 3, 150 * s, 20 * s)]
    assert "2 image(s) are shown smaller than they were printed (smallest 67.0 %)" in caplog.text


def test_own_fill_resizes_each_row_to_the_width(four, tmp_path, capsys):
    argv = [*OWN]
    argv[argv.index("own")] = "own-fill"
    res = compose(*rows(four), *argv, "-o", tmp_path / "p")
    s = (205.9 - 2) / 90
    assert [p["scale"] for p in res["panels"]] == [round(s, 4)] * 2 + [round(205.9 / 60, 4)] * 2
    x, _, w, h = boxes(res)[1]
    assert x + w == pytest.approx(210.9, abs=0.002) and h == pytest.approx(20 * s, abs=0.001)
    assert "panels shown at 227 to 343 % of their printed size" in capsys.readouterr().out


def test_a_block_too_tall_is_made_smaller_with_its_gaps(tmp_path):
    files = [rect(tmp_path / f"{i}.png", 100, 150) for i in range(2)]
    res = compose("--row", files[0], "--row", files[1], *OWN, "--letters", "--letter-place", "corner", "-o",
                  tmp_path / "p")
    fit = (279.4 - 3 - 5) / (150 + 4 + 150)
    (x, y, w, h), (_, y1, _, h1) = boxes(res)
    assert res["fixed_page"]["fit"] == round(fit, 4) == res["panels"][0]["scale"]
    assert w == pytest.approx(100 * fit, abs=0.001) and y1 - y - h == pytest.approx(4 * fit, abs=0.002)
    assert y1 + h1 == pytest.approx(279.4 - 5, abs=0.01)
    assert x == pytest.approx(5 + 205.9 * (1 - fit) / 2, abs=0.001)     # the block is as wide as the room, made smaller


def test_options_of_a_row_and_of_an_image(four, tmp_path):
    a, b, c, d = four
    res = compose("--row", f"7:{a},{b}", "--row", f"{c},{d}", *OWN, "-o", tmp_path / "p")
    assert [b[0] for b in boxes(res)] == [5, 5 + 50 + 7, 5, 5 + 60 + 2]
    assert record(tmp_path / "p")["params"]["row_gaps_mm"] == [7, 2]
    res = compose("--row", f"{a}|left=6|right=3,{b}|width=20", *OWN, "-o", tmp_path / "p")
    assert boxes(res) == [[11, 3, 50, 30], [5 + 59 + 2, 3, 20, 10]]
    assert record(tmp_path / "p")["params"]["image_options"] == [{"file": a, "left": 6, "right": 3},
                                                                  {"file": b, "width": 20}]
    # the room beside an image is resized with its row; the gaps are not
    res = compose("--row", f"{a}|left=10,{b}|right=20", *OWN, "--page-size", "letter", "--width-mm", 62,
                  "-o", tmp_path / "p")
    s, x0 = 60 / 120, 5 + (205.9 - 62) / 2
    assert boxes(res) == [[pytest.approx(v, abs=0.001) for v in r] for r in
                          ([x0 + 10 * s, 3, 25, 15], [x0 + 60 * s + 2, 3, 20, 10])]
    # GAP: also where the rows fill the width
    res = compose("--row", f"7:{a},{b}", "--row", f"{a},{b}", "--width-mm", 100, "--dpi", 100, "-o", tmp_path / "p")
    got = boxes(res)
    assert [got[i + 1][0] - got[i][0] - got[i][2] for i in (0, 2)] == [pytest.approx(7, abs=0.002),
                                                                      pytest.approx(2, abs=0.002)]


# ---------------------------------------------------------------- letters and the tag

def test_letters_of_single_images(four, tmp_path):
    a, b, c, d = four
    res = compose("--row", f"{a},{b}|letter=,{c}|letter=X,{d}", *OWN, "--letters", "-o", tmp_path / "p")
    assert [p["letter"] for p in res["panels"]] == ["A", None, "X", "D"]
    band = 9 * 1.3 / 72 * 25.4
    assert [b[1] for b in boxes(res)] == [pytest.approx(3 + band, abs=0.001)] * 4       # one top for the row
    # without --letters only the images that are given one, and a row with none keeps no room for it
    res = compose("--row", f"{a}|letter=A,{b}", "--row", c, *OWN, "-o", tmp_path / "p")
    assert [p["letter"] for p in res["panels"]] == ["A", None, None]
    assert boxes(res)[2][1] == pytest.approx(3 + band + 30 + 4, abs=0.001)
    assert record(tmp_path / "p")["params"]["letter_font"] in ("Arial", "Liberation Sans", "DejaVu Sans")


def test_corner_letters_take_no_room(four, tmp_path):
    a, b = four[:2]
    compose("--row", f"{a}|left=8,{b}", *OWN, "-o", tmp_path / "plain")
    res = compose("--row", f"{a}|left=8,{b}", *OWN, "--letters", "--letter-place", "corner", "--letter-pt", 20,
                  "-o", tmp_path / "p")
    assert [b[1] for b in boxes(res)] == [3, 3] and record(tmp_path / "p")["params"]["letter_place"] == "corner"
    ys, xs = np.nonzero(np.abs(image(tmp_path / "p") - image(tmp_path / "plain")).max(2))
    first = xs < 400                                                    # A stands in the room left of its image
    assert 50 <= xs[first].min() <= 53 and xs[first].max() < 130 and 30 <= ys.min() <= 32 and ys.max() < 85
    assert 650 <= xs[~first].min() <= 660


@pytest.mark.parametrize("style, height, fill", [(None, 6.5, (217, 217, 217)),
                                                 ("pt=8,height=4,pad=1,gap=2,color=white,fill=#102030", 4, (16, 32, 48))])
def test_the_tag_stands_inside_the_margins(four, tmp_path, style, height, fill):
    res = compose(*rows(four), *OWN, "--tag", "Any short text", *(["--tag-style", style] if style else []),
                  "--format", "png,tiff,pdf", "-o", tmp_path / "p")
    page = image(tmp_path / "p")
    ys, xs = np.nonzero((page == fill).all(2))
    right, top = 2159 - 50, 30
    assert (xs.max(), ys.min(), ys.max()) == (right - 1, top, top + height * 10 - 1)
    x0, y0, x1, y1 = res["tag"]["box_mm"]
    assert (round(x0 * 10), y0, x1, y1) == (xs.min(), 3, 210.9, 3 + height)
    assert boxes(res)[0][1] == 3 + height + (2 if style else 2.25)        # the panels start below it
    assert np.array_equal(page, image(tmp_path / "p", "tiff"))
    im = pypdf.PdfReader(str(tmp_path / "p.compose.pdf")).pages[0].images[0].image
    assert np.array_equal(np.asarray(im.convert("RGB")), page)
    rec = record(tmp_path / "p")["params"]["tag"]
    assert rec["text"] == "Any short text" and rec["height_mm"] == height and rec["pt"] == (8 if style else 11)


def test_vector_page_has_letters_and_tag_on_top(tmp_path):
    from matplotlib.figure import Figure
    fig = Figure(figsize=(50 / 25.4, 30 / 25.4), facecolor="white")      # a panel with an opaque white ground
    fig.text(0.5, 0.4, "panel text", size=7)
    F.save_exact(fig, str(tmp_path / "a"), dpi=254, close=False)
    argv = ["--row", f"{tmp_path / 'a.png'}|letter=Q", "--panel-size", "own", "--letter-place", "corner", "--letter-pt", 20,
            "--tag", "Any text", "--format", "png,pdf", "--pdf", "vector", "--dpi", 600]
    compose(*argv, "-o", tmp_path / "p")
    raw = (tmp_path / "p.compose.pdf").read_bytes()
    assert raw.startswith(b"%PDF-1.7")
    page = pypdf.PdfReader(str(tmp_path / "p.compose.pdf")).pages[0]
    assert [float(v) for v in page.mediabox] == pytest.approx([0, 0, 612, 792], abs=1e-3)
    text = page.extract_text()
    assert "Q" in text and "Any text" in text and "panel text" in text
    compose(*argv, "-o", tmp_path / "again")
    assert (tmp_path / "again.compose.pdf").read_bytes() == raw
    got = drawn(tmp_path / "p.compose.pdf", 100, tmp_path)
    want = np.asarray(Image.open(tmp_path / "p.compose.png").convert("RGB").resize(got.shape[1::-1], Image.BOX)).astype(int)
    at = (slice(44, 70), slice(18, 45))                                  # the corner of the panel, below the tag
    assert want[at].min() < 80 and got[at].min() < 80, "the letter is hidden under the panel"
    assert np.abs(got - want).mean() < 1.0


# ---------------------------------------------------------------- the smallest text

def test_smallest_text_on_the_page(tmp_path, caplog, capsys):
    small, large = plot(tmp_path / "small", "Title one"), plot(tmp_path / "large", "Title two")    # 7 and 5 pt
    w = 1.4 * 25.4
    argv = ["--row", f"{small}|width={w / 2:.4f},{large}|width={w * 1.2:.4f}", "--panel-size", "own", "--dpi", 150,
            "-o", tmp_path / "p"]
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        res = compose(*argv, "--format", "pdf", "--pdf", "vector")
    t = res["smallest_text"]
    assert t["min_pt"] == pytest.approx(2.5, abs=0.02) and t["file"] == small and t["measured"] == t["images"] == 2
    assert [b["file"] for b in t["below"]] == [small] and "text below 5 pt on the page" in caplog.text
    assert "measured in 2 of 2 images" in capsys.readouterr().out
    assert "smallest_text" not in record(tmp_path / "p")["params"]
    assert "smallest_text" not in compose(*argv, "--format", "pdf")                    # a raster page is not read
    # a page as large as its panels says what it said before
    assert "smallest_text" not in compose(*argv, "--format", "pdf", "--pdf", "vector", "--width-mm", 100)


@pytest.mark.parametrize("page_dpi", [600, 200, 150])
@pytest.mark.parametrize("dpi", [300, 200])
def test_text_of_exactly_five_points_is_not_called_small(tmp_path, caplog, page_dpi, dpi):
    """The boxes of the page and the image itself are whole pixels: that rounding is not small text."""
    files = [plot(tmp_path / n, "Title", size_in=size, dpi=dpi) for n, size in
             (("a", (1.4, 2.2)), ("b", (1.237, 1.111)), ("c", (2.003, 0.901)))]              # ticks of 5 pt
    argv = ["--row", ",".join(files), "--panel-size", "own", "--dpi", page_dpi, "--format", "pdf", "--pdf", "vector"]
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        t = compose(*argv, "-o", tmp_path / "p")["smallest_text"]
        trimmed = compose(*argv, "--trim", "-o", tmp_path / "t")["smallest_text"]
    assert t["min_pt"] == pytest.approx(5, abs=0.03) and t["below"] == trimmed["below"] == []
    assert "text below" not in caplog.text
    # text that is really smaller is still said
    wide = f"{files[0]}|width={0.97 * 1.4 * 25.4:.3f}"
    t = compose("--row", wide, *argv[2:], "-o", tmp_path / "s")["smallest_text"]
    assert t["min_pt"] == pytest.approx(4.85, abs=0.02) and [b["file"] for b in t["below"]] == [files[0]]


# ---------------------------------------------------------------- one page style for many figures

def test_a_page_style_in_a_spec(four, tmp_path, run_json):
    spec = tmp_path / "house.yaml"
    spec.write_text("cartoagent-spec: 1\nall:\n  page: dark\nfigures compose:\n  page-size: a4\n"
                    '  margin-mm: "6,top=3"\n  tag-style: "pt=9,height=5,fill=#cccccc"\n  panel-size: own\n'
                    "  letter-place: corner\n  letter-pt: 12\n  dpi: 254\n")
    code, p = run_json("spec", "check", str(spec))
    assert code == 0, p
    argv = [str(v) for v in rows(four)] + ["--tag", "Any text", "--letters"]
    code, p = run_json("figures", "compose", *argv, "--spec", str(spec), "-o", str(tmp_path / "s"))
    assert code == 0, p
    compose(*argv, "--page-size", "a4", "--margin-mm", "6,top=3", "--tag-style", "pt=9,height=5,fill=#cccccc",
            "--panel-size", "own", "--letter-place", "corner", "--letter-pt", 12, "--dpi", 254, "-o", tmp_path / "t")
    assert (tmp_path / "s.compose.png").read_bytes() == (tmp_path / "t.compose.png").read_bytes()
    assert "page" not in record(tmp_path / "s")["params"]                # page: dark is of the plots, not of this one


# ---------------------------------------------------------------- what is refused

@pytest.mark.parametrize("argv, message", [
    (["A|size=3"], "'size=3' is not an option of an image"),
    (["A|letter"], "'letter' is not an option of an image"),
    (["A|width=30"], "width= needs --panel-size own or own-fill"),
    (["A|left=30"], "left= needs --panel-size own or own-fill"),
    (["A|width=0", "--panel-size", "own"], "width= is a length in mm, got '0'"),
    (["A|left=-1", "--panel-size", "own"], "left= is a length in mm, got '-1'"),
    (["A|right=nan", "--panel-size", "own"], "right= is a length in mm, got 'nan'"),
    (["|letter=A"], "names no image"),
    (["NODPI", "--panel-size", "own"], "does not say its printed size (no dpi): add |width=MM"),
    (["300:A,A"], "a row has too many images for this page width"),
    (["300:A,A", "--panel-size", "own"], "a row has too many images for this page width"),
    (["A", "--margin-mm", "5,up=3"], "--margin-mm takes MM, or MM,SIDE=MM with SIDE one of left, right, top, bottom"),
    (["A", "--margin-mm", "-5"], "--margin-mm takes MM"),
    (["A", "--margin-mm", "top=x"], "--margin-mm takes MM"),
    (["A", "--tag", "x" * 200], "mm for it between the margins: make its text shorter or smaller"),
    (["A", "--tag", "x", "--page-size", "none"], "--tag needs a fixed page"),
    (["A", "--tag", "x", "--width-mm", "100"], "--tag needs a fixed page"),
    (["A", "--margin-mm", "150"], "leave no room for panels on a page of 215.9 x 279.4 mm"),
    (["A", "--page-size", "letter", "--width-mm", "210"], "--width-mm 210 is wider than the 205.74 mm between"),
    (["A", "--row-gap-mm", "-1"], "--stack-gap-mm 0 or more"),
    (["A", "--page-size", "legal"], "--page-size takes letter, a4, none or WIDTHxHEIGHT in mm, got 'legal'"),
    (["A", "--page-size", "0x100"], "--page-size takes letter"),
    (["A", "--page", "dark"], "got 'dark' (for a black page use --background black)"),
    (["A", "--row", "A", "--row-gap-mm", "300"], "the panels do not fit the page"),
])
def test_refusals(tmp_path, run_json, argv, message):
    names = {"A": rect(tmp_path / "a.png", 50, 30), "NODPI": rect(tmp_path / "n.png", 50, 30, dpi=None)}
    argv = [a if i and argv[i - 1] != "--row" else a.replace("NODPI", names["NODPI"]).replace("A", names["A"])
            for i, a in enumerate(argv)]
    code, p = run_json("figures", "compose", "--row", *argv, "--dpi", "50", "-o", str(tmp_path / "x"))
    assert code == 4 and message in p["message"], p
    assert not list(tmp_path.glob("x.*"))


def test_a_margin_without_a_fixed_page_is_said(four, tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        compose("--row", four[0], "--width-mm", 50, "--margin-mm", 5, "--dpi", 50, "-o", tmp_path / "p")
    assert "--margin-mm is for a fixed page (--page-size); without one it is not used" in caplog.text


def test_dry_run_lays_out_and_writes_nothing(four, tmp_path, run_json):
    code, p = run_json("--dry-run", "figures", "compose", *rows(four), "--tag", "Any text", "--panel-size", "own", "-o",
                       str(tmp_path / "x"))
    assert code == 0 and p["result"]["panels"][0]["y_mm"] == pytest.approx(2.54 + 6.5 + 2.25) and p["result"]["tag"]
    assert not list(tmp_path.glob("x.*"))


# ---------------------------------------------------------------- the parts

def test_parse_row():
    gap, cells = C.parse_row(" 2.5:a.png|letter=B , b.png + c.png|width=30")
    assert gap == 2.5 and [[im["file"] for im in c] for c in cells] == [["a.png"], ["b.png", "c.png"]]
    assert cells[0][0]["letter"] == "B" and cells[1][0]["letter"] is None and cells[1][1]["width"] == 30
    assert C.parse_row("a.png|letter=")[1][0][0]["letter"] == ""
    assert C.parse_rows(["1:a.png,b.png+c.png", "C:/d.png"]) == [[["a.png"], ["b.png", "c.png"]], [["C:/d.png"]]]


def test_layout_takes_one_number_or_one_per_row():
    asp = [[[2.0], [1.0, 2.0]], [[4.0]]]
    assert C.layout(asp, 100.0, 2.0, 3.0) == C.layout(asp, 100.0, [2.0, 2.0], [3.0, 3.0], 2.0, 2.0)
    boxes_, height = C.layout(asp, 100.0, [2.0, 9.0], [0.0, 3.0], 5.0, 1.0)
    assert boxes_[3][1] == pytest.approx(boxes_[0][3] + 5.0 + 3.0) and height == pytest.approx(boxes_[3][1] + 25)
    assert boxes_[2][1] - boxes_[1][1] - boxes_[1][3] == pytest.approx(1.0)


def test_page_helpers():
    assert F.margins(5) == dict.fromkeys(F.SIDES, 5.0) and F.margins("5, top = 2.5")["top"] == 2.5
    assert F.margins({"left": 1}) == {"left": 1.0, "right": 5.25, "top": 5.25, "bottom": 5.25}
    assert F.margins("top=1", default=F.COMPOSE_PAGE["margin_mm"]) == {"left": 5.08, "right": 5.08, "top": 1, "bottom": 5.08}
    assert F.page_size("Letter") == (215.9, 279.4) and F.page_size("100×50.5") == (100, 50.5)
    with pytest.raises(UserFixableError):
        F.margins({"middle": 3})


def test_help_and_spec_keys(capsys):
    with pytest.raises(SystemExit):
        cli.main(["figures", "compose", "--help"])
    assert "[GAP:]CELL[,CELL...]" in capsys.readouterr().out
    keys = {k["name"]: k["help"] for k in figspec.keys_of(build_parser(), "figures compose")[1]}
    assert {"page-size", "margin-mm", "tag", "tag-style", "panel-size", "row-gap-mm", "stack-gap-mm",
            "letter-place"} <= set(keys)
    assert not {"row", "out", "page"} & set(keys)
    # the help gives the values the code uses
    default = keys["tag-style"].partition("(default ")[2].rstrip(")")
    assert F.tag_style(default) == F.TAG_STYLE
    assert all(f"{k}={v:g}" in default for k, v in F.TAG_STYLE.items() if isinstance(v, float))
    assert all(re.search(rf"\b{k}\b", keys["tag-style"]) for k in F.TAG_STYLE) and f"{F.TAG_HEIGHT:g} high" in keys["tag-style"]
    default = keys["margin-mm"].partition("(default ")[2].rstrip(")")
    assert F.margins(default) == F.COMPOSE_PAGE["margin_mm"]


def test_composed_pages_join_into_one_pdf_at_full_size(four, tmp_path, run_json):
    code, p = run_json("figures", "compose", *rows(four), "--format", "png,pdf", "--dpi", "100", "-o",
                       str(tmp_path / "one"))
    assert code == 0, p
    man = tmp_path / "figures.yaml"
    man.write_text("figures:\n- {id: one, kind: main, parts: [{source: external, file: one.compose.pdf}]}\n"
                   "page: {size: letter, margin_mm: 0, header_place: none}\n")
    code, p = run_json("figures", "assemble", "--manifest", str(man), "-o", str(tmp_path / "all.pdf"), "--proof",
                       str(tmp_path / "proof"))
    assert code == 0 and p["result"]["pages"][0]["header"] is None, p
    page = pypdf.PdfReader(str(tmp_path / "all.pdf")).pages[0]
    assert float(page.mediabox.width) == pytest.approx(612, abs=1e-3)
    proof = np.asarray(Image.open(Path(p["result"]["proofs"][0])).convert("RGB")).astype(int)
    want = np.asarray(Image.open(tmp_path / "one.compose.png").convert("RGB").resize(proof.shape[1::-1], Image.LANCZOS))
    assert np.abs(proof - want.astype(int)).mean() < 0.5                 # the page as composed: no header, scale 1
    assert json.loads((tmp_path / "all.assemble.provenance.json").read_text())["params"]["page"]["width_mm"] == 215.9
