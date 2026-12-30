"""The tag of a page of `cartoagent figures compose` (--tag, --tag-style): a text of any wording and any number of
lines, in a box of any look at any corner. Pages of 254 dpi (10 pixels = 1 mm), so that every place is a round number."""

import logging
import re

import numpy as np
import pytest
from PIL import Image

from cartoagent import figures as F, tools
from test_figures_compose_page import OWN, RED, boxes, image, rect
from test_figures_compose_pdf import compose, drawn, record

pypdf = pytest.importorskip("pypdf")

W, H = 2159, 2794                       # the letter page in pixels at 254 dpi; OWN has margins of 5 mm, 3 mm at the top
GREY = (217, 217, 217)


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


@pytest.fixture
def one(tmp_path):
    return rect(tmp_path / "a.png", 50, 30)


def page(tmp_path, one, text, style=None, *more, name="p"):
    res = compose("--row", one, *OWN, "--tag", text, *(["--tag-style", style] if style else []), *more, "-o",
                  tmp_path / name)
    return res, image(tmp_path / name)


def shape(mask):
    """(x0, y0, x1, y1) of the pixels of a mask, the last ones included."""
    ys, xs = np.nonzero(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def lines_of(im, x0, y0, x1, y1, ground):
    """[(first row, last row, first column, last column)] of the lines of text in a part of the page."""
    ink = np.abs(im[y0:y1, x0:x1] - ground).max(2) > 60
    rows, out = ink.any(1), []
    edges = np.flatnonzero(np.diff(np.concatenate([[0], rows.astype(int), [0]])))
    for a, b in zip(edges[::2], edges[1::2]):
        xs = np.flatnonzero(ink[a:b].any(0))
        out.append((y0 + int(a), y0 + int(b) - 1, x0 + int(xs[0]), x0 + int(xs[-1])))
    return out


# ---------------------------------------------------------------- the text

@pytest.mark.parametrize("text", ["HE\\nHELLO\\nHEH", "HE\nHELLO\nHEH", " HE \\n HELLO\nHEH\n"])
def test_several_lines(tmp_path, one, text):
    """A typed \\n and a real line break are the same; the box grows by a line and the panels move down with it."""
    res, im = page(tmp_path, one, text)
    pitch = F.TAG_LEADING * 11 / 72 * 25.4
    height = 6.5 + 2 * pitch
    x0, y0, x1, y1 = shape((im == GREY).all(2))
    assert (x1, y0, y1 + 1 - y0) == (W - 50 - 1, 30, round(height * 10))
    assert boxes(res)[0][1] == pytest.approx(3 + height + 2.25, abs=0.001)
    got = lines_of(im, x0, y0, x1 + 1, y1 + 1, GREY)
    assert len(got) == 3 and [b[0] - a[0] for a, b in zip(got, got[1:])] == [pytest.approx(pitch * 10, abs=1)] * 2
    middle = [(a + b) / 2 for *_, a, b in got]
    assert middle == [pytest.approx((x0 + x1) / 2, abs=2)] * 3                 # centred, the longest fills the box
    assert got[1][2] - x0 == pytest.approx(25, abs=3) and x1 - got[1][3] == pytest.approx(25, abs=3)
    assert got[0][0] - y0 == pytest.approx(y1 - got[2][1], abs=4)              # as much room above as below
    assert record(tmp_path / "p")["params"]["tag"]["text"] == "HE\nHELLO\nHEH"


def test_one_line_is_as_before(tmp_path, one):
    res, im = page(tmp_path, one, "HELLO")
    x0, y0, x1, y1 = shape((im == GREY).all(2))
    assert (x1, y0, y1) == (W - 51, 30, 94) and boxes(res)[0][1] == 3 + 6.5 + 2.25
    (_, _, a, b), = lines_of(im, x0, y0, x1 + 1, y1 + 1, GREY)
    assert a - x0 == pytest.approx(25, abs=3) and x1 - b == pytest.approx(25, abs=3)


def test_an_empty_line_keeps_its_room_and_no_text_is_no_tag(tmp_path, one):
    res, im = page(tmp_path, one, "HE\\n\\nHE")
    x0, y0, x1, y1 = shape((im == GREY).all(2))
    a, b = lines_of(im, x0, y0, x1 + 1, y1 + 1, GREY)
    assert b[0] - a[0] == pytest.approx(2 * F.TAG_LEADING * 11 / 72 * 254, abs=1)
    for text in ("", "  ", "\\n"):
        res, im = page(tmp_path, one, text, name="none")
        assert "tag" not in res and boxes(res)[0][1] == 3 and set(np.unique(im)) <= set(RED) | {255}


def test_any_characters_are_drawn_as_written(tmp_path, one):
    """Between two $ matplotlib would draw a formula in the vector PDF; the page says what was typed."""
    text = "a_1 costs $5 or $6 {x} 50 % \\alpha"
    page(tmp_path, one, text, None, "--format", "pdf,png", "--pdf", "vector")
    assert text in pypdf.PdfReader(str(tmp_path / "p.compose.pdf")).pages[0].extract_text()


# ---------------------------------------------------------------- the box

@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_a_fixed_box_and_the_lines_in_it(tmp_path, one, align):
    res, im = page(tmp_path, one, "HE\\nHELLO", f"width=60,height=20,pad=4,align={align}")
    assert shape((im == GREY).all(2)) == (W - 50 - 600, 30, W - 51, 229) and boxes(res)[0][1] == 3 + 20 + 2.25
    for *_, a, b in lines_of(im, W - 650, 30, W - 50, 230, GREY):
        if align == "left":
            assert a == pytest.approx(W - 650 + 40, abs=3)
        elif align == "right":
            assert b == pytest.approx(W - 50 - 40, abs=3)
        else:
            assert (a + b) / 2 == pytest.approx(W - 350, abs=2)


@pytest.mark.parametrize("text, style, what", [("A text of some length", "width=20", ("width",)),
                                               ("Two\\nlines", "height=6.5", ("height",)),
                                               ("Two\\nlines, the second long", "width=20,height=5,border=red,border-pt=2",
                                                ("width", "height")),
                                               ("Åg", "pt=20,height=7.1", ("height",))])
@pytest.mark.parametrize("dpi", [254, 100])
def test_a_text_that_does_not_fit_says_the_size_it_needs(tmp_path, one, run_json, text, style, what, dpi):
    def run(style):
        return run_json("figures", "compose", "--row", one, "--dpi", str(dpi), "--tag", text, "--tag-style", style, "-o",
                        str(tmp_path / "x"))
    code, p = run(style)
    assert code == 4 and "does not fit its box" in p["message"], p
    need = {w: float(v) for w, v in re.findall(r"a (width|height) of ([\d.]+) mm", p["message"])}
    assert tuple(need) == what and not list(tmp_path.glob("x.*"))
    keep = [t for t in style.split(",") if t.partition("=")[0] not in need]
    code, p = run(",".join(keep + [f"{w}={v}" for w, v in need.items()]))                    # that size is enough
    assert code == 0, p
    code, p = run(",".join(keep + [f"{w}={v - 0.4:.1f}" for w, v in need.items()]))
    assert code == 4


def test_a_large_text_makes_the_box_higher(tmp_path, one):
    res, im = page(tmp_path, one, "Hg", "pt=40")
    x0, y0, x1, y1 = shape((im == GREY).all(2))
    assert y1 - y0 + 1 == pytest.approx(F.TAG_LEADING * 40 / 72 * 254, abs=1) and boxes(res)[0][1] == pytest.approx(3 + (y1 + 1 - y0) / 10 + 2.25, abs=0.06)
    (a, b, *_), = lines_of(im, x0, y0, x1 + 1, y1 + 1, GREY)
    assert a > y0 + 5 and b < y1 - 5


def test_no_fill_with_a_border(tmp_path, one):
    _, im = page(tmp_path, one, "HE", "fill=none,border=#0000ff,border-pt=2,color=#00aa00,height=10,width=30")
    blue = (im == (0, 0, 255)).all(2)
    x0, y0, x1, y1 = shape(blue)
    assert (x0, y0, x1, y1) == (W - 350, 30, W - 51, 129)                      # the border lies inside the box
    px = round(2 / 72 * 254)
    assert blue[y0:y0 + px, x0:x1 + 1].all() and not blue[y0 + px, x0 + px:x1 + 1 - px].any()
    assert blue[y0:y1 + 1, x1 + 1 - px:x1 + 1].all() and (im[y0 + px, x0 + px] == 255).all()   # the page shows through
    assert (im == (0, 170, 0)).all(2).any() and not (im == GREY).all(2).any()
    rec = record(tmp_path / "p")["params"]["tag"]
    assert rec["fill"] is None and rec["border"] == "#0000ff" and rec["border_pt"] == 2


def test_fill_with_a_border_and_text_alone(tmp_path, one):
    _, im = page(tmp_path, one, "HE", "fill=#ffee00,border=black,width=30")
    assert shape((im == (255, 238, 0)).all(2)) == (W - 350 + 2, 32, W - 53, 92)               # 0.5 pt is 2 pixels
    _, im = page(tmp_path, one, "HE", "fill=none,color=#0000ff", name="q")
    part = im[:95]
    assert (part[..., 2] == 255).all() and (part[..., 0] < 100).any()          # blue ink on white, and nothing else
    assert "border_pt" not in record(tmp_path / "q")["params"]["tag"]


# ---------------------------------------------------------------- its place, and the room of the panels

@pytest.mark.parametrize("move", [(0, 0), (4, 7), (-5, -3)])
@pytest.mark.parametrize("place", F.TAG_PLACES)
def test_every_corner(tmp_path, one, place, move):
    dx, dy = move
    style = f"place={place},width=30,height=10,gap=6" + (f",offset-x={dx},offset-y={dy}" if dx else "")
    res, im = page(tmp_path, one, "HE", style)
    top, right = place.startswith("top"), place.endswith("right")
    x0 = W - 50 - dx * 10 - 300 if right else 50 + dx * 10
    y0 = 30 + dy * 10 if top else H - 50 - dy * 10 - 100
    assert shape((im == GREY).all(2)) == (x0, y0, x0 + 299, y0 + 99)
    assert boxes(res)[0][1] == (3 + dy + 10 + 6 if top else 3)
    assert res["tag"]["box_mm"] == [x0 / 10, y0 / 10, x0 / 10 + 30, y0 / 10 + 10]


@pytest.mark.parametrize("place, first, last", [("top-left", 3 + 10 + 6, 279.4 - 5), ("bottom-left", 3, 279.4 - 5 - 10 - 6)])
@pytest.mark.parametrize("size", ["row", "own"])
def test_panels_that_fill_the_page_stay_clear_of_the_tag(tmp_path, place, first, last, size):
    tall = rect(tmp_path / "tall.png", 100, 400)
    argv = [*OWN]
    argv[argv.index("own")] = size
    res = compose("--row", tall, *argv, "--tag", "HE", "--tag-style", f"place={place},width=30,height=10,gap=6", "-o",
                  tmp_path / "p")
    (_, y, _, h), = boxes(res)
    assert y == first and y + h == pytest.approx(last, abs=0.01)
    ys = shape((image(tmp_path / "p") == RED).all(2))
    assert ys[1] == round(first * 10) and ys[3] + 1 == pytest.approx(last * 10, abs=1)


def test_a_tag_in_the_margin_takes_no_room_there(tmp_path, one):
    res, _ = page(tmp_path, one, "x", "pt=6,height=2.5,gap=0,offset-y=-3")
    assert boxes(res)[0][1] == 3                                               # it ends above the margin


# ---------------------------------------------------------------- the font

def test_font_and_weight(tmp_path, one, caplog):
    bold, _ = page(tmp_path, one, "HELLO", name="b")
    light, _ = page(tmp_path, one, "HELLO", "weight=normal", name="n")
    assert light["tag"]["box_mm"][0] > bold["tag"]["box_mm"][0]                # narrower letters
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        res, _ = page(tmp_path, one, "HELLO", "font=DejaVu Serif", "--format", "png,pdf", "--pdf", "vector", name="s")
    assert res["tag"]["font"] == "DejaVu Serif" and "not installed" not in caplog.text
    fonts = {s["font"] for s in F.measure_pdf(tmp_path / "s.compose.pdf")["spans"] if s["text"] == "HELLO"}
    assert len(fonts) == 1 and "DejaVuSerif-Bold" in fonts.pop()


def test_a_font_that_is_not_installed_is_said(tmp_path, one, caplog):
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        res, im = page(tmp_path, one, "HELLO", "font=No Such Family")
    assert caplog.text.count("the font 'No Such Family' is not installed; the text is drawn in ") == 1
    assert res["tag"]["font"] == F.font_file(True)[1]
    assert np.array_equal(im, page(tmp_path, one, "HELLO", name="q")[1])


# ---------------------------------------------------------------- the four kinds of file

@pytest.mark.parametrize("style", [None, "place=bottom-left,offset-x=3,offset-y=2,border=black,border-pt=1,align=left",
                                   "place=top-left,fill=none,border=#a02020,width=70,height=20,weight=normal,align=right",
                                   "place=bottom-right,font=DejaVu Serif,pt=9"])
def test_every_file_shows_the_tag_at_one_place(tmp_path, one, style):
    argv = ["--format", "png,tiff,pdf"]
    res, im = page(tmp_path, one, "First line\\nsecond, longer line", style, *argv)
    assert np.array_equal(im, image(tmp_path / "p", "tiff"))
    raster = pypdf.PdfReader(str(tmp_path / "p.compose.pdf")).pages[0].images[0].image
    assert np.array_equal(np.asarray(raster.convert("RGB")), im)
    page(tmp_path, one, "First line\\nsecond, longer line", style, *argv, "--pdf", "vector", name="v")
    assert np.array_equal(image(tmp_path / "v"), im)
    pdf = tmp_path / "v.compose.pdf"
    spans = [s for s in F.measure_pdf(pdf)["spans"] if "line" in s["text"]]                  # live text, a line each
    assert [s["text"] for s in spans] == ["First line", "second, longer line"]
    assert {round(s["size"], 1) for s in spans} == {9.1 if style and "pt=9" in style else 11.1}   # whole pixels at 254 dpi
    x0, y0, x1, y1 = (round(v * 10) for v in res["tag"]["box_mm"])
    at = (slice(y0 - 10, y1 + 10), slice(x0 - 10, x1 + 10))
    got = drawn(pdf, 254, tmp_path)
    assert np.abs(got[at] - im[at]).mean() < 10                                              # letter edges differ
    # the ink of the lines has one place in both, within a pixel or so
    inside = 8 if style and "border" in style else 0
    ground = im[y0 + inside + 2, x0 + inside + 2]
    part = (x0 + inside, y0 + inside, x1 - inside, y1 - inside, ground)
    a, b = shape(np.abs(im[part[1]:part[3], part[0]:part[2]] - ground).max(2) > 90), \
        shape(np.abs(got[part[1]:part[3], part[0]:part[2]] - ground).max(2) > 90)
    assert np.abs(np.subtract(a, b)).max() <= 3


# ---------------------------------------------------------------- figure specs, and options that do nothing

def test_every_key_works_from_a_spec(tmp_path, one, run_json):
    style = ("pt=9,font=DejaVu Serif,weight=normal,color=#102030,fill=none,border=#a02020,border-pt=1,width=70,height=20,"
             "pad=3,align=right,place=bottom-left,offset-x=2,offset-y=1,gap=4")
    assert {t.partition("=")[0] for t in style.split(",")} == set(F.TAG_STYLE)
    spec = tmp_path / "house.yaml"
    spec.write_text(f'cartoagent-spec: 1\nfigures compose:\n  tag: "one\\ntwo"\n  tag-style: "{style}"\n')
    base = ["figures", "compose", "--row", one, "--dpi", "254", "-o"]
    code, p = run_json(*base, str(tmp_path / "s"), "--spec", str(spec))
    assert code == 0, p
    code, p = run_json(*base, str(tmp_path / "t"), "--tag", "one\\ntwo", "--tag-style", style)
    assert code == 0 and p["result"]["tag"]["place"] == "bottom-left", p
    assert np.array_equal(image(tmp_path / "s"), image(tmp_path / "t"))
    # a typed style takes the place of that of the spec, as every option does
    code, p = run_json(*base, str(tmp_path / "u"), "--spec", str(spec), "--tag-style", "place=top-left")
    assert code == 0 and p["result"]["tag"]["fill"] == F.TAG_FILL, p


@pytest.mark.parametrize("fixed", [[], ["--width-mm", "50"], ["--page-size", "none"]])
def test_a_style_without_a_tag_is_said_once_when_it_was_typed(tmp_path, one, run_json, fixed):
    said = "--tag-style is the look of --tag, the text on a fixed page; without --tag it is not used"
    base = ["figures", "compose", "--row", one, *fixed, "--dpi", "50", "-o", str(tmp_path / "p")]
    spec = tmp_path / "house.yaml"
    spec.write_text('cartoagent-spec: 1\nfigures compose:\n  tag-style: "pt=9"\n  margin-mm: "6"\n')
    for typed, n in ((["--tag-style", "pt=9"], 1), (["--set", "tag-style=pt=9"], 1), (["--spec", str(spec)], 0),
                     (["--spec", str(spec), "--tag-style", "pt=8"], 1), ([], 0)):
        code, p = run_json(*base, *typed)
        warnings = [str(w) for w in p.get("warnings", [])]
        assert code == 0 and sum(said in w for w in warnings) == n, (typed, warnings)
        assert not any("--margin-mm" in w for w in warnings)                   # of the spec: silent as well


# ---------------------------------------------------------------- what is refused

@pytest.mark.parametrize("style, message", [
    ("size=3", "'size=3' is not KEY=VALUE with KEY one of pt, font, weight, color, fill, border, border-pt, width, height"),
    ("bold", "'bold' is not KEY=VALUE"),
    ("fill=nocolour", "fill 'nocolour' is not a colour (black, #d9d9d9 ...) or none"),
    ("border=nocolour", "border 'nocolour' is not a colour"),
    ("color=none", "color 'none' is not a colour (black, #d9d9d9 ...)"),
    ("weight=heavy", "weight is one of bold, normal, got 'heavy'"),
    ("align=middle", "align is one of left, center, right, got 'middle'"),
    ("place=top", "place is one of top-right, top-left, bottom-right, bottom-left, got 'top'"),
    ("font=", "font is the name of a font family"),
    ("pt=0", "pt is a number above 0, got '0'"),
    ("width=-1", "width is a number above 0, got '-1'"),
    ("pad=-1", "pad is a number 0 or more, got '-1'"),
    ("offset-x=far", "offset-x is a number in mm, got 'far'"),
    ("border-pt=1", "border-pt is the width of the border: also give its colour"),
    ("offset-x=-6", "offset-x=-6 puts the tag outside the page: the right margin is 5.08 mm"),
    ("offset-y=-6,place=bottom-left", "offset-y=-6 puts the tag outside the page: the bottom margin is 5.08 mm"),
    ("width=210", " mm wide, but there are 205.7 mm for it between the margins"),
    ("width=50,offset-x=160", "but there are 45.7 mm for it between the margins"),
    ("height=50,offset-y=230", "mm high, but there are 41.8 mm for it between the margins"),
    ("height=260,gap=20", "the margins and the tag leave no room for panels"),
])
def test_refusals(tmp_path, one, run_json, style, message):
    code, p = run_json("figures", "compose", "--row", one, "--dpi", "50", "--tag", "x", "--tag-style", style, "-o",
                       str(tmp_path / "x"))
    assert code == 4 and message in p["message"], p
    assert not list(tmp_path.glob("x.*"))


def test_the_style_as_read():
    assert F.tag_style(None) == F.tag_style("") == F.TAG_STYLE
    got = F.tag_style(" pt = 8 , pad=0, offset_x=-2,fill=None,border=none,border-pt=3")
    assert got == {**F.TAG_STYLE, "pt": 8.0, "pad": 0.0, "offset-x": -2.0, "fill": None, "border-pt": 3.0}


# ---------------------------------------------------------------- figures assemble draws its header the same way

def test_the_header_of_assemble_inside_the_margins_may_have_lines(tmp_path, one):
    man = {"page": F._manifest_page({"size": "letter", "margin_mm": "5,top=3", "header_place": "margin", "header_mm": 10},
                                    "figures.yaml")}
    im = Image.new("RGB", (W, H), "white")
    F.draw_tag(F.Recorder(im), F._header_tag(man["page"], "HE\\nHELLO", 254))
    im = np.asarray(im).astype(int)
    x0, y0, x1, y1 = shape((im == GREY).all(2))
    assert (x1, y0, y1) == (W - 51, 30, 129) and len(lines_of(im, x0, y0, x1 + 1, y1 + 1, GREY)) == 2
    (tmp_path / "h.pdf").write_bytes(F._header_pdf(man, "HE\\nHELLO"))
    assert [s["text"] for s in F.measure_pdf(tmp_path / "h.pdf")["spans"]] == ["HE", "HELLO"]
