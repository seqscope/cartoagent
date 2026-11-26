"""`cartoagent figures compose --format pdf`: the PDF page. By default the PNG page as one image stored without
loss (--pdf-compression lossless|jpeg); with --pdf vector the PDF saved beside each image is placed where the PNG
page has the image, and an image without a usable PDF keeps its own pixels. Read back with pypdf; where the page
has to be looked at, it is drawn with pdftoppm or Ghostscript (skipped when neither is installed)."""

import json
import logging
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cartoagent import cli, figures as F, tools
from cartoagent.cli import build_parser
from cartoagent.commands._figures import compose as C
from test_plot_panel_print import _lower, _map

pypdf = pytest.importorskip("pypdf")

MM = 25.4


# ---------------------------------------------------------------- helpers

def compose(*argv):
    """Run `figures compose` in this process; returns its result."""
    args = build_parser().parse_args(["figures", "compose", *[str(a) for a in argv]])
    return args.func(args)


def record(prefix):
    return json.loads(Path(f"{prefix}.compose.provenance.json").read_text())


def page_of(pdf):
    r = pypdf.PdfReader(str(pdf))
    assert len(r.pages) == 1
    return r, r.pages[0]


def filters(obj, seen=None):
    """{name: filter} of every image of a page, the images inside placed PDFs (forms) included."""
    out, seen = {}, set() if seen is None else seen
    xo = (obj.get("/Resources") or {}).get("/XObject") or {}
    for name, ref in xo.items():
        if ref.idnum in seen:
            continue
        seen.add(ref.idnum)
        x = ref.get_object()
        if x.get("/Subtype") == "/Image":
            out[f"{name}:{x['/Width']}x{x['/Height']}"] = str(x.get("/Filter"))
        elif x.get("/Subtype") == "/Form":
            out.update(filters(x, seen))
    return out


def drawn(pdf, dpi, tmp):
    """The PDF's page as an RGB array at `dpi`; skips when no program here draws a PDF."""
    out = Path(tmp) / (Path(pdf).stem + ".drawn")
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm", "-r", str(dpi), "-png", "-singlefile", str(pdf), str(out)], check=True)
    elif shutil.which("gs"):
        subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=png16m", f"-r{dpi}", "-dTextAlphaBits=4",
                        "-dGraphicsAlphaBits=4", f"-sOutputFile={out}.png", str(pdf)], check=True)
    else:
        pytest.skip("no pdftoppm or gs to draw the PDF page")
    return np.asarray(Image.open(f"{out}.png").convert("RGB")).astype(int)


def differs(a, b, block=8):
    """Mean absolute difference of two pages after averaging over blocks (text edges differ between programs)."""
    h, w = min(a.shape[0], b.shape[0]) // block * block, min(a.shape[1], b.shape[1]) // block * block
    assert abs(a.shape[0] - b.shape[0]) <= 2 and abs(a.shape[1] - b.shape[1]) <= 2, (a.shape, b.shape)
    small = lambda x: x[:h, :w].reshape(h // block, block, w // block, block, 3).mean((1, 3))      # noqa: E731
    return float(np.abs(small(a) - small(b)).mean())


def plot(prefix, text, size_in=(1.4, 2.2), color="#c0392b", formats=("png", "pdf"), dpi=300, margin=0.0):
    """A small figure with text, saved as the plot commands save theirs (F.save_exact): PNG and PDF side by side.
    margin: a blank white border of that fraction on every side (something for compose --trim to cut)."""
    from matplotlib.figure import Figure
    fig = Figure(figsize=size_in)
    ax = fig.add_axes([0.25 + margin, 0.2 + margin, 0.7 - 2 * margin, 0.62 - 2 * margin])
    x = np.linspace(0, 6, 60)
    ax.plot(x, np.sin(x), color=color, lw=0.8)
    ax.fill_between(x, -1, np.sin(x) * 0.3 - 0.5, color=color, alpha=0.4, lw=0)
    ax.set_title(text, fontsize=7)
    ax.tick_params(labelsize=5)
    F.save_exact(fig, str(prefix), dpi=dpi, formats=formats, close=False)
    return f"{prefix}.png"


def picture(path, size=(220, 340), seed=0, mode="RGB"):
    """An image with nothing beside it: random blocks (every pixel counts), optionally with a clear corner."""
    rng = np.random.default_rng(seed)
    a = np.kron(rng.integers(30, 255, (size[1] // 20, size[0] // 20, 3)), np.ones((20, 20, 1))).astype("uint8")
    if mode == "RGBA":
        alpha = np.full(a.shape[:2] + (1,), 255, "uint8")
        alpha[: size[1] // 2, : size[0] // 2] = 0
        a = np.concatenate([a, alpha], -1)
    Image.fromarray(a, mode).save(path, dpi=(300, 300))
    return str(path)


@pytest.fixture(scope="module")
def panels(tmp_path_factory):
    """13 finished images as on a figure page: 5 + 5 of one shape, one wide, two to stack. Two are real `plot
    panel` items, seven are plots saved as PNG and PDF, four are PNG only."""
    d = tmp_path_factory.mktemp("compose-pdf")
    tools.configure()
    img = _map(d / "m.t12-f48.png", _lower())
    out = []
    for i, letter in enumerate("AB"):
        args = build_parser().parse_args(
            ["plot", "panel", img, "--panel-mm", "35.8", "--strip-mm", "5.5", "--dpi", "300", "--letter", letter,
             "--title", f"Map {letter}\\nof the tissue", "--scale-bar", "0", "-o", str(d / f"map{i}")])
        args.func(args)
        out.append(str(d / f"map{i}.panel.png"))
    with Image.open(out[0]) as im:
        shape = (im.width / 300, im.height / 300)                     # the plots get the maps' shape
    for i in range(3):
        out.append(plot(d / f"p{i}", f"Plot {i} title", shape))
    for i in range(3, 5):
        out.append(plot(d / f"p{i}", f"Plot {i} title", shape, color="#1f618d"))
    with Image.open(out[0]) as im:
        px = im.size
    out += [picture(d / f"only{i}.png", px, seed=i) for i in range(3)]
    out.append(plot(d / "wide", "Wide plot title", (4.6, 2.2), color="#1e8449"))
    out.append(plot(d / "s0", "Stacked plot title", (2.2, 1.0)))
    out.append(picture(d / "only3.png", (440, 200), seed=9))
    assert len(out) == 13
    return d, out


def rows(files):
    return ["--row", ",".join(files[:5]), "--row", ",".join(files[5:10]), "--row", f"{files[10]},{files[11]}+{files[12]}"]


# ---------------------------------------------------------------- the raster page: the PNG's pixels, kept

def test_default_pdf_is_the_png_without_loss(panels, tmp_path):
    d, files = panels
    res = compose(*rows(files), "--gap-mm", 1, "--width-mm", 180, "--dpi", 150, "--format", "png,pdf,tiff",
                  "-o", tmp_path / "page")
    png = Image.open(tmp_path / "page.compose.png").convert("RGB")
    raw = (tmp_path / "page.compose.pdf").read_bytes()
    r, page = page_of(tmp_path / "page.compose.pdf")
    (im,) = [x.get_object() for x in page["/Resources"]["/XObject"].values()]
    assert im["/Filter"] == "/FlateDecode" and (im["/Width"], im["/Height"]) == png.size
    got = np.frombuffer(im.get_data(), "uint8").reshape(png.size[1], png.size[0], 3)
    assert np.array_equal(got, np.asarray(png))                                   # every pixel of the PNG
    assert np.array_equal(np.asarray(page.images[0].image.convert("RGB")), np.asarray(png))
    w_pt, h_pt = png.size[0] * 72 / 150, png.size[1] * 72 / 150                   # the page: the PNG at its dpi
    assert [float(v) for v in page.mediabox] == pytest.approx([0, 0, w_pt, h_pt], abs=1e-3)
    assert w_pt == pytest.approx(res["width_mm"] / MM * 72, abs=0.5)
    assert h_pt == pytest.approx(res["height_mm"] / MM * 72, abs=0.5)
    assert b"CreationDate" not in raw and b"ModDate" not in raw and b"/ID" not in raw
    rec = record(tmp_path / "page")["params"]
    assert "pdf" not in rec and "pdf_compression" not in rec and "pdf" not in rec["panels"][0]
    assert "vector_pdf" not in res
    compose(*rows(files), "--gap-mm", 1, "--width-mm", 180, "--dpi", 150, "--format", "pdf", "-o", tmp_path / "again")
    assert (tmp_path / "again.compose.pdf").read_bytes() == raw                   # the same bytes on a second run


def test_pdf_compression_jpeg(panels, tmp_path):
    d, files = panels
    common = [*rows(files), "--gap-mm", 1, "--width-mm", 180, "--dpi", 150, "--format", "png,pdf"]
    compose(*common, "-o", tmp_path / "flate")
    compose(*common, "--pdf-compression", "lossless", "-o", tmp_path / "said")
    compose(*common, "--pdf-compression", "jpeg", "-o", tmp_path / "jpeg")
    assert (tmp_path / "said.compose.pdf").read_bytes() == (tmp_path / "flate.compose.pdf").read_bytes()
    _, page = page_of(tmp_path / "jpeg.compose.pdf")
    (im,) = [x.get_object() for x in page["/Resources"]["/XObject"].values()]
    assert im["/Filter"] == "/DCTDecode"
    png = np.asarray(Image.open(tmp_path / "jpeg.compose.png").convert("RGB")).astype(int)
    got = np.asarray(page.images[0].image.convert("RGB")).astype(int)
    assert got.shape == png.shape and 0 < np.abs(got - png).mean() < 3            # close, not the same pixels
    assert (tmp_path / "jpeg.compose.png").read_bytes() == (tmp_path / "flate.compose.png").read_bytes()
    noise = tmp_path / "noise.png"                # a photograph-like image: there the JPEG is the smaller file
    Image.fromarray(np.random.default_rng(1).integers(0, 255, (300, 400, 3)).astype("uint8")).save(noise)
    for how in C.PDF_COMPRESSIONS:
        compose("--row", noise, "--width-mm", 60, "--dpi", 150, "--format", "pdf", "--pdf-compression", how,
                "-o", tmp_path / f"n-{how}")
    assert (tmp_path / "n-jpeg.compose.pdf").stat().st_size < (tmp_path / "n-lossless.compose.pdf").stat().st_size
    assert record(tmp_path / "jpeg")["params"]["pdf_compression"] == "jpeg"
    assert record(tmp_path / "said")["params"]["pdf_compression"] == "lossless"
    assert [float(v) for v in page.mediabox] == pytest.approx(
        [0, 0, png.shape[1] * 72 / 150, png.shape[0] * 72 / 150], abs=1e-3)


def test_pdf_options_without_a_pdf_are_said(panels, tmp_path, caplog, capsys):
    d, files = panels
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        res = compose("--row", files[2], "--dpi", 100, "--pdf", "vector", "--pdf-compression", "jpeg",
                      "-o", tmp_path / "w")
    assert "--pdf vector is for the PDF page; without pdf in --format it is not used" in caplog.text
    assert "--pdf-compression is for the PDF page" in caplog.text
    assert not (tmp_path / "w.compose.pdf").exists() and "pdf" not in res["panels"][0]
    rec = record(tmp_path / "w")["params"]
    assert "pdf" not in rec and "pdf_compression" not in rec
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        compose("--row", files[2], "--dpi", 100, "--format", "pdf", "--pdf", "vector", "--pdf-compression", "jpeg",
                "-o", tmp_path / "v")
    assert "with --pdf vector it is not used" in caplog.text
    with pytest.raises(SystemExit):
        cli.main(["figures", "compose", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "--pdf {raster,vector}" in text and "--pdf-compression {lossless,jpeg}" in text
    assert "JPEG of high quality" in text and "the PDF saved beside it" in text
    from cartoagent.errors import UserFixableError
    with pytest.raises(UserFixableError, match="a PDF panel has to be saved as PNG first"):     # --row: images only
        compose("--row", Path(files[2]).with_suffix(".pdf"), "--format", "pdf", "--pdf", "vector", "-o", tmp_path / "x")


# ---------------------------------------------------------------- the vector page

@pytest.fixture(scope="module")
def vector_page(panels, tmp_path_factory):
    d, files = panels
    out = tmp_path_factory.mktemp("vector") / "page"
    res = compose(*rows(files), "--gap-mm", 1, "--width-mm", 180, "--dpi", 600, "--format", "png,pdf",
                  "--pdf", "vector", "-o", out)
    return out, res, files


def test_vector_page_places_the_pdfs_beside_the_images(vector_page, capsys):
    out, res, files = vector_page
    png = Image.open(f"{out}.compose.png")
    _, page = page_of(f"{out}.compose.pdf")
    assert [float(v) for v in page.mediabox] == pytest.approx(
        [0, 0, png.size[0] * 72 / 600, png.size[1] * 72 / 600], abs=0.01)
    assert float(page.mediabox.width) == pytest.approx(180 / MM * 72, abs=0.2)
    text = page.extract_text()
    for want in ["Plot 0 title", "Plot 4 title", "Wide plot title", "Stacked plot title", "Map A", "of the tissue"]:
        assert want in text, want                                                 # text stays text
    f = filters(page)
    assert f and not any("DCT" in v for v in f.values()), f                       # no image is a JPEG
    placed = [p["pdf"]["placed"] for p in res["panels"]]
    assert placed == ["pdf"] * 7 + ["image"] * 3 + ["pdf", "pdf", "image"]
    assert res["vector_pdf"] == {"placed_as_pdf": 9, "images": 13}
    assert all(p["pdf"]["why"] == "no PDF beside it" for p in res["panels"] if p["pdf"]["placed"] == "image")
    assert res["panels"][2]["pdf"]["file"].endswith("p0.pdf") and res["panels"][0]["pdf"]["file"].endswith(
        "map0.panel.pdf")
    # an image without a PDF keeps every pixel of its own: it is in the PDF at its own size, not at the page's
    with Image.open(files[7]) as im:
        assert any(k.endswith(f":{im.width}x{im.height}") for k in f), f
    rec = record(out)
    assert rec["params"]["pdf"] == "vector" and [p["pdf"]["placed"] for p in rec["params"]["panels"]] == placed
    assert any("--pdf vector" in n for n in rec["notes"])


def test_vector_page_looks_like_the_png_and_repeats(vector_page, panels, tmp_path, capsys):
    out, res, files = vector_page
    common = [*rows(files), "--gap-mm", 1, "--width-mm", 180, "--dpi", 600]
    capsys.readouterr()
    compose(*common, "--format", "png,pdf", "--pdf", "vector", "-o", tmp_path / "again")
    assert "9 of 13 images placed as vector PDF" in capsys.readouterr().out
    assert (tmp_path / "again.compose.pdf").read_bytes() == Path(f"{out}.compose.pdf").read_bytes()
    compose(*common, "-o", tmp_path / "plain")                                    # the PNG is the page as before
    assert (tmp_path / "plain.compose.png").read_bytes() == Path(f"{out}.compose.png").read_bytes()
    png = np.asarray(Image.open(f"{out}.compose.png").convert("RGB").resize(
        (round(res["width_mm"] / MM * 150), round(res["height_mm"] / MM * 150)), Image.LANCZOS)).astype(int)
    assert differs(drawn(f"{out}.compose.pdf", 150, tmp_path), png) < 4.0


def test_vector_page_with_a_height_limit(panels, tmp_path):
    d, files = panels
    # twice the rows: taller than 243 mm at 180 mm wide, so the page is made narrower
    twice = rows(files) + rows(files)
    res = compose(*twice, "--gap-mm", 1, "--width-mm", 180, "--max-height-mm", 243, "--dpi", 150,
                  "--format", "png,pdf", "--pdf", "vector", "-o", tmp_path / "tall")
    assert res["height_mm"] <= 243 + 1e-3 and res["width_mm"] < 180
    png = Image.open(tmp_path / "tall.compose.png")
    _, page = page_of(tmp_path / "tall.compose.pdf")
    assert float(page.mediabox.height) == pytest.approx(png.size[1] * 72 / 150, abs=0.01)
    assert float(page.mediabox.height) <= 243 / MM * 72 + 0.3
    assert float(page.mediabox.width) == pytest.approx(res["width_mm"] / MM * 72, abs=0.3)
    assert res["vector_pdf"] == {"placed_as_pdf": 18, "images": 26}
    assert page.extract_text().count("Wide plot title") == 2
    assert differs(drawn(tmp_path / "tall.compose.pdf", 150, tmp_path), np.asarray(png.convert("RGB")).astype(int)) < 4.0


def test_a_pdf_of_another_shape_or_of_several_pages_is_not_used(tmp_path, caplog):
    good = plot(tmp_path / "good", "Good plot", (2.0, 1.5))
    other = plot(tmp_path / "other", "Other shape", (2.0, 1.5))
    plot(tmp_path / "other", "Other shape", (2.0, 1.2), formats=("pdf",))        # a PDF of another figure size
    many = plot(tmp_path / "many", "Two pages", (2.0, 1.5))
    w = pypdf.PdfWriter()
    for _ in range(2):
        w.add_page(pypdf.PdfReader(tmp_path / "many.pdf").pages[0])
    w.write(tmp_path / "many.pdf")
    broken = plot(tmp_path / "broken", "Broken", (2.0, 1.5))
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf")
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        res = compose("--row", f"{good},{other}", "--row", f"{many},{broken}", "--width-mm", 100, "--dpi", 150,
                      "--format", "png,pdf", "--pdf", "vector", "-o", tmp_path / "page")
    by = {Path(p["file"]).stem: p["pdf"] for p in res["panels"]}
    assert by["good"]["placed"] == "pdf" and res["vector_pdf"] == {"placed_as_pdf": 1, "images": 4}
    assert by["other"]["placed"] == "image" and "another shape than the image" in by["other"]["why"]
    assert by["other"]["page_pt"] == pytest.approx([144, 86.4], abs=0.1) and "25.0 %" in by["other"]["why"]
    assert by["many"]["placed"] == "image" and "has 2 pages" in by["many"]["why"]
    assert by["broken"]["placed"] == "image" and "could not be read" in by["broken"]["why"]
    for name in ("other", "many", "broken"):
        assert f"{name}.png is in the PDF as pixels" in caplog.text
    assert "good.png is in the PDF" not in caplog.text
    assert record(tmp_path / "page")["params"]["panels"][1]["pdf"]["why"] == by["other"]["why"]
    _, page = page_of(tmp_path / "page.compose.pdf")
    text = page.extract_text()
    assert "Good plot" in text and "Other shape" not in text and "Two pages" not in text
    png = np.asarray(Image.open(tmp_path / "page.compose.png").convert("RGB")).astype(int)
    assert differs(drawn(tmp_path / "page.compose.pdf", 150, tmp_path), png) < 4.0


def test_the_shapes_of_real_figures_are_close_enough(panels):
    """What `plot panel` writes: the PDF's box may differ from the PNG's by a fraction of a point (the PNG has
    whole pixels), well inside the tolerance (so such a PDF is used, centred in the image's box)."""
    d, files = panels
    for f in files[:2]:
        with Image.open(f) as im:
            box = pypdf.PdfReader(Path(f).with_suffix(".pdf")).pages[0].mediabox
            off = abs(float(box.width) / float(box.height) / (im.width / im.height) - 1)
        assert off < C.PDF_SHAPE_TOLERANCE / 2, (f, off)
    assert C._beside({"file": files[0], "pixels": list(Image.open(files[0]).size)})["placed"] == "pdf"


def test_a_plot_saved_with_trim_has_a_pdf_that_is_used(tmp_path):
    """With --trim "the PDF and SVG have a box of their own" (F.save_exact): it differs from the PNG's by less
    than the tolerance, so the PDF is placed."""
    from test_cmd_plot import _tsv, composition_df
    comp = str(_tsv(composition_df(), tmp_path / "x.composition.tsv"))
    for name, extra in (("plain", []), ("cut", ["--trim"])):
        args = build_parser().parse_args(["plot", "composition", comp, "--missing", "--top", "3", *extra,
                                          "-o", str(tmp_path / name)])
        args.func(args)
    row = f"{tmp_path / 'plain.composition.png'},{tmp_path / 'cut.composition.png'}"
    res = compose("--row", row, "--width-mm", 180, "--dpi", 150, "--format", "png,pdf", "--pdf", "vector",
                  "-o", tmp_path / "page")
    assert [p["pdf"]["placed"] for p in res["panels"]] == ["pdf", "pdf"]
    for p in res["panels"]:
        w, h = p["pdf"]["page_pt"]
        assert abs(w / h / (p["pixels"][0] / p["pixels"][1]) - 1) < C.PDF_SHAPE_TOLERANCE
    png = np.asarray(Image.open(tmp_path / "page.compose.png").convert("RGB")).astype(int)
    assert differs(drawn(tmp_path / "page.compose.pdf", 150, tmp_path), png) < 4.0


def test_trim_cuts_the_pdf_as_the_png(tmp_path):
    a = plot(tmp_path / "a", "Bordered plot", (2.4, 1.8), margin=0.12)           # blank border on every side
    b = plot(tmp_path / "b", "Other bordered", (1.6, 1.8), margin=0.1, color="#1f618d")
    c = picture(tmp_path / "c.png", (300, 240), seed=4)
    canvas = Image.new("RGB", (380, 300), "white")                               # a picture with a white border
    canvas.paste(Image.open(c), (50, 20))
    canvas.save(c)
    res = compose("--row", f"{a},{b},{c}", "--width-mm", 120, "--gap-mm", 2, "--dpi", 300, "--trim",
                  "--format", "png,pdf", "--pdf", "vector", "-o", tmp_path / "t")
    assert [p["pdf"]["placed"] for p in res["panels"]] == ["pdf", "pdf", "image"]
    assert all(any(p["trim"]["cut_px"].values()) for p in res["panels"])
    _, page = page_of(tmp_path / "t.compose.pdf")
    assert "Bordered plot" in page.extract_text()
    assert any(k.endswith(":300x240") for k in filters(page)), filters(page)     # the picture: its cut pixels
    png = np.asarray(Image.open(tmp_path / "t.compose.png").convert("RGB")).astype(int)
    got = drawn(tmp_path / "t.compose.pdf", 300, tmp_path)
    assert differs(got, png) < 4.0
    # the cut is at the same place: the gaps between the images are blank in both, and ink starts at the same column
    x = [round(p["x_mm"] / MM * 300) for p in res["panels"]]
    w = [round(p["width_mm"] / MM * 300) for p in res["panels"]]
    for i in (0, 1):
        gap = slice(x[i] + w[i] + 3, x[i + 1] - 3)
        assert got[:, gap].min() > 245 and png[:, gap].min() > 245
    ink = lambda page_: int(np.flatnonzero((page_.sum(-1) < 600).any(0))[0])       # noqa: E731
    assert abs(ink(got) - ink(png)) <= 2 and ink(png) <= 2


def test_background_and_letters(tmp_path):
    a = plot(tmp_path / "a", "On a dark page", (2.0, 1.5))
    b = picture(tmp_path / "b.png", (300, 220), seed=5, mode="RGBA")              # a quarter of it is transparent
    res = compose("--row", f"{a},{b}", "--width-mm", 100, "--gap-mm", 2, "--dpi", 300, "--letters",
                  "--background", "#202020", "--format", "png,pdf", "--pdf", "vector", "-o", tmp_path / "k")
    assert [p["pdf"]["placed"] for p in res["panels"]] == ["pdf", "image"]
    r, page = page_of(tmp_path / "k.compose.pdf")
    text = page.extract_text()
    assert "On a dark page" in text and "A" in text.split() and "B" in text.split()         # letters are text
    png = np.asarray(Image.open(tmp_path / "k.compose.png").convert("RGB")).astype(int)
    got = drawn(tmp_path / "k.compose.pdf", 300, tmp_path)
    assert differs(got, png) < 4.0
    p = res["panels"][1]                                                          # the page colour: between the
    gx = round((p["x_mm"] - 1) / MM * 300)                                        # images and behind clear pixels
    cx, cy = round((p["x_mm"] + p["width_mm"] / 4) / MM * 300), round((p["y_mm"] + p["height_mm"] / 4) / MM * 300)
    for at in ((cy, gx), (cy, cx)):
        assert tuple(png[at]) == (32, 32, 32) and np.abs(got[at] - 32).max() <= 2
    raw = (tmp_path / "k.compose.pdf").read_bytes()
    assert b"CreationDate" not in raw
