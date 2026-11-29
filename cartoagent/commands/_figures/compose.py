"""`cartoagent figures compose --row A.png,B.png --row C.png -o OUT`: finished panels laid out as one page.

Each --row is a comma list of cells, left to right; a cell is one image, or several joined with `+`, stacked top
to bottom. The cells of a row get one height, chosen so that the row fills the page width; a stack's images share
one width. Nothing is redrawn: every image is only resized (never stretched, and never cropped unless --trim is
given) and placed on the background, with an optional bold letter above its top left corner. Writes
OUT.compose.png at --dpi (and .pdf / .tiff with --format) and OUT.compose.provenance.json, which lists the images
and where each one lies.

--trim: each image is first cut to the box of what it shows, so that its own blank border adds nothing to the gaps
and --gap-mm alone sets them. What an image shows is told from its own background: the pixels that are not
transparent when it has transparent pixels, else the pixels that differ from the colour of its corners (the colour
most corners have). A clean image is cut exactly, so the faint outer pixels of a letter are kept; a JPEG or a scan,
whose background is noisy, is cut with a small tolerance. Every image of the page is cut, a map on a plain black
or white background too (to its tissue, which changes the field it shows): leave --trim off for a page with such
maps. The Record lists, per image, the box cut. Figures drawn with `--trim` (`cartoagent
plot ... --trim`, `cartoagent sankey --trim`) have no border to cut; this option is for images made elsewhere.

The page is --width-mm wide. With --max-height-mm, a page that would be taller is made narrower until it fits.
Images are PNG, JPEG or TIFF. The result says at how many pixels per inch each image is shown, and warns when
an image is enlarged (it has fewer pixels than the page needs at --dpi).

The PDF (--format pdf) is by default the PNG page itself, as one image stored without loss (the same pixels as
OUT.compose.png), on a page of the PNG's size and with no creation date, so a second run gives the same bytes.
--pdf-compression jpeg stores that image as a JPEG of high quality instead: no longer the same pixels, and a
smaller file only when the page holds maps or photographs (a page of plots is smaller without loss).

--pdf vector writes another kind of PDF page: each image is replaced by the PDF saved beside it (the same name with
.pdf in place of .png, as every `cartoagent plot ...` command writes one), put at the place and size the PNG page
gives the image, so that text stays text and plots keep their lines. The PDF is taken to show the same figure as
the image; it is used when it has one page, is not rotated and has the image's shape (width over height within
0.5 %: a figure's PDF and PNG may differ by a fraction of a millimetre, and the PDF is then centred in the image's
box). Any other image is put on the page as its own pixels, without loss and not resized. With --trim the PDF is
cut to the same part of the figure as the image. Letters are text in the PNG's font. The Record says, per image,
what was placed and why; the PNG and TIFF of the call do not change. Needs pypdf.
"""

import io
import zlib

import logging
from pathlib import Path

from cartoagent import figure_commands as FC, tools
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

KIND = "compose"
FORMATS = ("png", "pdf", "tiff")
PDF_PAGES = ("raster", "vector")
PDF_COMPRESSIONS = ("lossless", "jpeg")
PDF_SHAPE_TOLERANCE = 0.005                     # --pdf vector: how far a PDF's width / height may be from its image's
MM = 25.4


def register(sub):
    p = sub.add_parser(
        KIND, help="lay finished panel images out as one page: rows, stacks, gaps, letters, a height limit",
        description="Place finished images (panels made by other commands) on one page. Each --row lists its "
                    "cells left to right, separated by commas; a cell is one image, or several joined with + "
                    "and stacked top to bottom. The cells of a row share one height and fill the page width. "
                    "Images are resized only, never stretched or redrawn, and cropped only with --trim (each "
                    "image is then cut to the box of what it shows). Writes OUT.compose.png "
                    "(and .pdf / .tiff with --format) and a Record of what lies where. The PDF is the PNG "
                    "page stored without loss; with --pdf vector it is put together from the PDFs saved "
                    "beside the images, so that text stays text.",
        **FC.help_example("figures compose"))
    p.add_argument("--row", action="append", default=[], metavar="CELL[,CELL...]", required=True,
                   help="one row of the page; repeat for each row. CELL is an image file, or FILE+FILE for images "
                        "stacked top to bottom in one cell")
    p.add_argument("--out", "-o", required=True, metavar="OUT", help="output prefix; writes OUT.compose.png ...")
    p.add_argument("--width-mm", type=float, default=180.0, help="page width in mm (default 180)")
    p.add_argument("--max-height-mm", type=float, default=None,
                   help="the tallest the page may be, in mm; a taller page is made narrower until it fits")
    p.add_argument("--gap-mm", type=float, default=2.0, help="space between cells, rows and stacked images, in mm "
                                                             "(default 2)")
    p.add_argument("--dpi", type=int, default=600, help="pixels per inch of the page (default 600)")
    p.add_argument("--letters", nargs="?", const="A", default=None, metavar="FIRST",
                   help="put a bold letter above the top left corner of every image, row by row: A, B, C ... "
                        "(or from FIRST, e.g. --letters D; a lower-case FIRST gives a, b, c)")
    p.add_argument("--letter-pt", type=float, default=9.0, help="letter size in points (default 9)")
    p.add_argument("--format", default="png", metavar="FMT[,FMT]",
                   help=f"files to write besides the Record: a comma list of {', '.join(FORMATS)} (default png)")
    p.add_argument("--pdf", choices=PDF_PAGES, default="raster",
                   help="with --format pdf, what the PDF page holds. raster: the PNG page as one image (default). "
                        "vector: each image is replaced by the PDF saved beside it (the same name with .pdf in "
                        "place of .png), at the same place and size, so text stays text and plots keep their "
                        "lines; an image with no PDF beside it, or with one of another shape or of several pages, "
                        "is put on the page as its own pixels, without loss. Letters are text. Needs pypdf")
    p.add_argument("--pdf-compression", choices=PDF_COMPRESSIONS, default=None,
                   help="with --format pdf (and --pdf raster), how the page image is stored. lossless: the same "
                        "pixels as the PNG (default). jpeg: a JPEG of high quality (95), a smaller file when the "
                        "page holds maps or photographs (not when it holds mostly plots); small text and thin "
                        "lines are then slightly softer than in the PNG")
    p.add_argument("--background", default="white", help="page colour (default white)")
    p.add_argument("--trim", action="store_true",
                   help="cut each image to the box of what it shows before the page is laid out, so that --gap-mm "
                        "sets every gap: the pixels that are not transparent (an image with transparent pixels), "
                        "else the pixels that differ from the colour of the image's corners. Every image is cut, "
                        "a map on a plain background too (to its tissue). The Record lists the "
                        "box cut from each image (default: images are placed whole)")
    p.add_argument("--trim-margin-mm", type=float, default=0.0, metavar="MM",
                   help="with --trim: keep up to MM mm of each image's own border around the box, in mm at the "
                        "image's own resolution (the dpi it records, else 300) (default 0)")
    p.set_defaults(func=run)


def parse_rows(rows):
    """[[cell, ...], ...] with cell = [path, ...] (one image, or a stack)."""
    out = []
    for r in rows:
        cells = [[f.strip() for f in c.split("+") if f.strip()] for c in str(r).split(",")]
        cells = [c for c in cells if c]
        if not cells:
            raise UserFixableError(f"--row '{r}' names no image")
        out.append(cells)
    return out


def letters_from(first, n):
    """n letters from `first` on: A..Z, then AA, AB ...; the case of `first` is kept."""
    first = str(first)
    if len(first) != 1 or not first.isalpha() or not first.isascii():
        raise UserFixableError(f"--letters takes one letter to start from (A, a, D ...), got '{first}'")
    base = ord("a") if first.islower() else ord("A")
    start, out = ord(first) - base, []
    for i in range(start, start + n):
        s, k = "", i
        while True:
            s = chr(base + k % 26) + s
            k = k // 26 - 1
            if k < 0:
                break
        out.append(s)
    return out


def layout(aspects, width, gap, band=0.0):
    """Where every image lies, in the unit of `width`. aspects: [[[w/h, ...] per cell] per row]. band: the
    height kept free above each image (for its letter). Returns (boxes, height): boxes in the order of the
    images, each (x, y, w, h) of the image itself."""
    boxes, y = [], 0.0
    for cells in aspects:
        S = [sum(1.0 / a for a in c) for c in cells]                    # height of a stack per unit of width
        fixed = [len(c) * band + gap * (len(c) - 1) for c in cells]     # letter bands and gaps inside a cell
        h = (width - gap * (len(cells) - 1) + sum(f / s for f, s in zip(fixed, S))) / sum(1.0 / s for s in S)
        if h <= max(fixed):
            raise UserFixableError("a row has too many images for this page width: make the page wider "
                                   "(--width-mm), the gaps smaller (--gap-mm) or put fewer images in the row")
        x = 0.0
        for c, s, f in zip(cells, S, fixed):
            w = (h - f) / s
            yy = y
            for a in c:
                yy += band
                boxes.append((x, yy, w, w / a))
                yy += w / a + gap
            x += w + gap
        y += h + gap
    return boxes, y - gap


def _font(px):
    from PIL import ImageFont
    try:
        from matplotlib import font_manager as fm
        path = fm.findfont(fm.FontProperties(family=["Arial", "Helvetica", "DejaVu Sans"], weight="bold"))
        return ImageFont.truetype(path, px)
    except Exception:   # noqa: BLE001 - any font problem: the built-in font
        try:
            return ImageFont.load_default(size=px)
        except TypeError:
            return ImageFont.load_default()


def _cut(im, margin_mm=0.0):
    """--trim: what is kept of one image. {box_px: [left, top, right, bottom], cut_px: {left, top, right,
    bottom}, background: 'transparent' or the corner colour, full_pixels: [w, h]}. margin_mm: up to that much of
    the image's own border is kept around the box, at the image's own resolution (its dpi, else 300)."""
    from cartoagent import trim as T
    (x0, y0, x1, y1), how = T.image_box(im)
    dpi = im.info.get("dpi", (300, 300))[0] or 300
    m = int(round(margin_mm / MM * float(dpi)))
    x0, y0, x1, y1 = max(0, x0 - m), max(0, y0 - m), min(im.width, x1 + m), min(im.height, y1 + m)
    return {"box_px": [x0, y0, x1, y1], "background": how, "full_pixels": [im.width, im.height],
            "cut_px": {"left": x0, "top": y0, "right": im.width - x1, "bottom": im.height - y1}}


def _raster_pdf(page, dpi, compression="lossless"):
    """The page (a Pillow RGB image) as a one-page PDF (bytes): one image over the whole page, which is as large
    as the image at `dpi`. lossless: the pixels as they are (FlateDecode, PNG row predictor); jpeg: a JPEG of
    quality 95 without colour subsampling (DCTDecode). No dates and no document id: the same bytes on every run."""
    import numpy as np
    w, h = page.size
    if compression == "jpeg":
        buf = io.BytesIO()
        page.save(buf, "JPEG", quality=95, subsampling=0)
        data, how = buf.getvalue(), "/Filter /DCTDecode"
    else:                                        # each row as its difference from the row above (PNG filter 2)
        rows = np.asarray(page, dtype=np.uint8).reshape(h, w * 3)
        out = np.empty((h, w * 3 + 1), np.uint8)
        out[:, 0] = 2
        out[0, 1:] = rows[0]
        out[1:, 1:] = rows[1:] - rows[:-1]
        data = zlib.compress(out.tobytes(), 6)
        how = f"/Filter /FlateDecode /DecodeParms << /Predictor 15 /Colors 3 /BitsPerComponent 8 /Columns {w} >>"
    num = lambda v: f"{v:.4f}".rstrip("0").rstrip(".")      # noqa: E731
    W, H = num(w * 72.0 / dpi), num(h * 72.0 / dpi)
    content = f"q {W} 0 0 {H} 0 0 cm /Im0 Do Q".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] /Resources << /XObject << /Im0 4 0 R >> >> "
               f"/Contents 5 0 R >>".encode(),
               f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
               f"/BitsPerComponent 8 {how} /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream",
               f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
               b"<< /Producer (cartoagent figures compose) >>"]
    pdf, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for i, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    pdf += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {len(objects)} 0 R >>\n" \
           f"startxref\n{xref}\n%%EOF\n".encode()
    return bytes(pdf)


def _beside(panel):
    """--pdf vector: what is placed for one image. {placed: 'pdf', file, page_pt} when the PDF beside the image
    (same name, .pdf) can stand for it: one page, not rotated, the image's shape. Else {placed: 'image', why}."""
    from cartoagent import figures as F
    pypdf = F._pypdf()
    path = Path(panel["file"]).with_suffix(".pdf")
    if not path.is_file():
        return {"placed": "image", "why": "no PDF beside it"}
    try:
        reader = pypdf.PdfReader(str(path))
        n = len(reader.pages)
        box = reader.pages[0].cropbox
        w, h, turned = float(box.width), float(box.height), int(reader.pages[0].get("/Rotate") or 0) % 360
    except Exception:   # noqa: BLE001 - not a PDF pypdf reads
        return {"placed": "image", "file": str(path), "why": f"{path.name} could not be read"}
    out = {"placed": "image", "file": str(path)}
    if n != 1:
        return dict(out, why=f"{path.name} has {n} pages; a PDF of one page is needed")
    if turned or w <= 0 or h <= 0:
        return dict(out, why=f"{path.name} is a rotated page")
    pw, ph = (panel["trim"]["full_pixels"] if panel.get("trim") else panel["pixels"])
    off = abs((w / h) / (pw / ph) - 1.0)
    if off > max(PDF_SHAPE_TOLERANCE, 2.0 / min(pw, ph)):
        return dict(out, page_pt=[round(w, 2), round(h, 2)],
                    why=f"{path.name} has another shape than the image: {w:.1f} x {h:.1f} pt against "
                        f"{pw} x {ph} pixels (width over height differs by {100 * off:.1f} %)")
    return {"placed": "pdf", "file": str(path), "page_pt": [round(w, 2), round(h, 2)]}


def _vector_pdf(size, dpi, background, panels, texts):
    """--pdf vector: the page as PDF bytes. size: the PNG page in pixels; panels: each with px_box (left, top,
    width, height in page pixels, as the PNG places it) and pdf (from _beside); texts: the letters as
    (xy in pixels, text, colour, Pillow font). Same bytes on every run."""
    from cartoagent import figures as F
    pypdf = F._pypdf()
    from pypdf import PageObject, Transformation
    from pypdf.generic import RectangleObject
    k = 72.0 / dpi                                   # points per page pixel
    W, H = size[0] * k, size[1] * k
    ops = [("rect", (0, 0, size[0] - 1, size[1] - 1), background, None, 1)] if background != (255, 255, 255) else []
    ops += [("text", xy, t, ink, font, "la", 0, None) for xy, t, ink, font in texts]
    base = io.BytesIO()
    F.vector_pdf(base, size, dpi, ops)               # the background and the letters, as text
    page = PageObject.create_blank_page(width=W, height=H)
    page.merge_page(pypdf.PdfReader(base).pages[0])
    for p in panels:
        x, top, w, h = (v * k for v in p["px_box"])
        if p["pdf"]["placed"] == "pdf":
            src = pypdf.PdfReader(p["pdf"]["file"]).pages[0]
            b = src.cropbox
            x0, y0, x1, y1 = float(b.left), float(b.bottom), float(b.right), float(b.top)
        else:                                        # its own pixels: a page of one point per pixel
            x0, y0, (x1, y1) = 0.0, 0.0, p["pixels"]
            src = pypdf.PdfReader(io.BytesIO(F._png_pdf(_pixels(p, background), x1, y1))).pages[0]
        if p.get("trim") and p["pdf"]["placed"] == "pdf":        # --trim: the part of the figure the PNG shows
            (l, t, r, b), (fw, fh) = p["trim"]["box_px"], p["trim"]["full_pixels"]
            sx, sy = (x1 - x0) / fw, (y1 - y0) / fh
            x0, y0, x1, y1 = x0 + l * sx, y1 - b * sy, x0 + r * sx, y1 - t * sy
        src.cropbox = RectangleObject([x0, y0, x1, y1])          # merge clips to it
        sx, sy = w / (x1 - x0), h / (y1 - y0)
        if p["pdf"]["placed"] == "pdf":              # never stretched: centred in the image's box
            sx = sy = min(sx, sy)
        dx, dy = (w - (x1 - x0) * sx) / 2, (h - (y1 - y0) * sy) / 2
        page.merge_transformed_page(src, Transformation().translate(-x0, -y0).scale(sx, sy)
                                    .translate(x + dx, H - top - h + dy))
    writer = pypdf.PdfWriter()
    writer.add_page(page)
    writer.add_metadata({"/Creator": "cartoagent figures compose", "/Producer": "pypdf"})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _pixels(panel, background):
    """--pdf vector: the pixels of an image that has no usable PDF, as the PNG page takes them: the file itself,
    or a PNG in memory when the image is cut (--trim) or has transparent pixels (laid on the page colour)."""
    from PIL import Image
    with Image.open(panel["file"]) as im:
        if not panel.get("trim") and im.mode in ("RGB", "L"):
            return panel["file"]
        im = im.convert("RGBA")
        if panel.get("trim"):
            im = im.crop(tuple(panel["trim"]["box_px"]))
        im = Image.alpha_composite(Image.new("RGBA", im.size, background + (255,)), im).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PNG", compress_level=1)
    buf.seek(0)
    return buf


def run(args):
    from PIL import Image, ImageColor, ImageDraw
    Image.MAX_IMAGE_PIXELS = None
    rows = parse_rows(args.row)
    files = [f for cells in rows for c in cells for f in c]
    missing = [f for f in files if not Path(f).is_file()]
    if missing:
        raise UserFixableError("image not found: " + ", ".join(missing))
    formats = [{"tif": "tiff"}.get(f.strip().lower(), f.strip().lower()) for f in args.format.split(",")
               if f.strip()]
    bad = [f for f in formats if f not in FORMATS]
    if bad or not formats:
        raise UserFixableError(f"--format takes a comma list of {', '.join(FORMATS)}, got '{args.format}'")
    if args.width_mm <= 0 or args.gap_mm < 0 or args.dpi <= 0 or args.letter_pt <= 0:
        raise UserFixableError("--width-mm, --dpi and --letter-pt must be above 0, and --gap-mm 0 or more")
    try:
        background = ImageColor.getrgb(args.background)[:3]
    except ValueError:
        raise UserFixableError(f"--background '{args.background}' is not a colour (white, black, #f0f0f0 ...)") \
            from None
    trim, margin = bool(getattr(args, "trim", False)), getattr(args, "trim_margin_mm", 0.0) or 0.0
    if margin < 0:
        raise UserFixableError(f"--trim-margin-mm is a width in mm, 0 or more, got {margin:g}")
    if margin and not trim:
        log.warning("--trim-margin-mm is the margin of --trim; without --trim it is not used")
    vector = getattr(args, "pdf", "raster") == "vector"
    compression = getattr(args, "pdf_compression", None)
    if "pdf" not in formats:
        if vector:
            log.warning("--pdf vector is for the PDF page; without pdf in --format it is not used")
        if compression:
            log.warning("--pdf-compression is for the PDF page; without pdf in --format it is not used")
        vector = False
    elif vector and compression:
        log.warning("--pdf-compression is for the page image of --pdf raster; with --pdf vector it is not used "
                    "(images are kept without loss)")
    sizes, cuts = [], []                         # cuts: per image, the box kept (--trim) or None
    for f in files:
        try:
            with Image.open(f) as im:
                full = im.size
                cuts.append(_cut(im, margin) if trim else None)
        except Exception:   # noqa: BLE001 - not an image PIL reads
            raise UserFixableError(f"{f} is not an image this command reads (PNG, JPEG or TIFF); a PDF panel has "
                                   "to be saved as PNG first") from None
        b = cuts[-1]["box_px"] if trim else (0, 0) + full
        sizes.append((b[2] - b[0], b[3] - b[1]))
    it = iter(sizes)
    aspects = [[[(lambda s: s[0] / s[1])(next(it)) for _ in c] for c in cells] for cells in rows]
    names = letters_from(args.letters, len(files)) if args.letters else [None] * len(files)
    band = args.letter_pt * 1.3 / 72 * MM if args.letters else 0.0       # mm kept free above each image
    width = args.width_mm
    boxes, height = layout(aspects, width, args.gap_mm, band)
    if args.max_height_mm is not None:
        if args.max_height_mm <= 0:
            raise UserFixableError("--max-height-mm must be above 0")
        for _ in range(40):                      # the letter bands and gaps do not shrink, so step towards it
            if height <= args.max_height_mm + 1e-6:
                break
            width *= args.max_height_mm / height
            boxes, height = layout(aspects, width, args.gap_mm, band)
    px = lambda mm: int(round(mm / MM * args.dpi))     # noqa: E731
    panels, enlarged = [], []
    for f, (w0, h0), (x, y, w, h), letter, cut in zip(files, sizes, boxes, names, cuts):
        shown = w0 / (w / MM)
        panels.append({"file": f, "letter": letter, "x_mm": round(x, 3), "y_mm": round(y, 3), "width_mm": round(w, 3),
                       "height_mm": round(h, 3), "pixels": [w0, h0], "shown_dpi": round(shown)})
        if cut:                                  # --trim: the box cut from the image (pixels of the file)
            panels[-1]["trim"] = cut
        if shown < args.dpi * 0.98:
            enlarged.append(f"{f} ({shown:.0f} dpi at {w:.0f} mm wide)")
    if vector:                                   # per image: the PDF beside it, or its own pixels and why
        for p in panels:
            p["pdf"] = _beside(p)
    result = {"width_mm": round(width, 3), "height_mm": round(height, 3), "dpi": args.dpi, "panels": panels,
              "enlarged": enlarged}
    if tools.is_dry_run():
        echo(f"would write a page of {width:.1f} x {height:.1f} mm with {len(files)} image(s) to {args.out}.{KIND}.*")
        return dict(result, dry_run=True)
    page = Image.new("RGB", (max(1, px(width)), max(1, px(height))), background)
    draw = ImageDraw.Draw(page)
    font = _font(max(6, int(round(args.letter_pt / 72 * args.dpi)))) if args.letters else None
    ink = (0, 0, 0) if sum(background) > 382 else (255, 255, 255)
    texts, placed = [], []                       # --pdf vector: the letters and each image's box in page pixels
    for p in panels:
        with Image.open(p["file"]) as im:
            im = im.convert("RGBA")
            if p.get("trim"):
                im = im.crop(tuple(p["trim"]["box_px"]))
            size = (max(1, px(p["width_mm"])), max(1, px(p["height_mm"])))
            im = im.resize(size, Image.LANCZOS)
            under = Image.new("RGBA", size, background + (255,))
            page.paste(Image.alpha_composite(under, im).convert("RGB"), (px(p["x_mm"]), px(p["y_mm"])))
        if p["letter"]:
            draw.text((px(p["x_mm"]), px(p["y_mm"] - band)), p["letter"], fill=ink, font=font)
            texts.append(((px(p["x_mm"]), px(p["y_mm"] - band)), p["letter"], ink, font))
        placed.append(dict(p, px_box=(px(p["x_mm"]), px(p["y_mm"])) + size))
    prefix = f"{args.out}.{KIND}"
    Path(prefix).parent.mkdir(parents=True, exist_ok=True)
    written = []
    for fmt in formats:
        path = f"{prefix}.{fmt}"
        if fmt == "png":
            page.save(path, dpi=(args.dpi, args.dpi))
        elif fmt == "tiff":
            page.save(path, dpi=(args.dpi, args.dpi), compression="tiff_lzw")
        elif vector:
            Path(path).write_bytes(_vector_pdf(page.size, args.dpi, background, placed, texts))
        else:
            Path(path).write_bytes(_raster_pdf(page, args.dpi, compression or "lossless"))
        written.append(path)
    if enlarged:
        log.warning("%d image(s) have fewer pixels than this page needs at %d dpi and are enlarged: %s. Draw them "
                    "larger or finer, or lower --dpi", len(enlarged), args.dpi, "; ".join(enlarged))
    # the images read, as every command names its input files (inputs.files: each one hashed in the Record)
    prov = tools.write_provenance(args.out, kind=KIND, inputs={"files": [{"file": f} for f in files]}, outputs=written,
                                  params={"rows": rows, "width_mm": result["width_mm"],
                                          "height_mm": result["height_mm"], "gap_mm": args.gap_mm, "dpi": args.dpi,
                                          "letters": args.letters, "letter_pt": args.letter_pt,
                                          "max_height_mm": args.max_height_mm, "background": args.background,
                                          "panels": panels,
                                          **({"trim": True, "trim_margin_mm": margin} if trim else {}),
                                          **({"pdf": "vector"} if vector else {}),
                                          **({"pdf_compression": compression}
                                             if compression and "pdf" in formats and not vector else {})},
                                  notes=["finished images placed on one page: resized only, nothing redrawn"]
                                  + (["--pdf vector: in the PDF each image is replaced by the PDF beside it "
                                      "(panels[].pdf.placed = pdf) or put there as its own pixels, without loss "
                                      "(placed = image, with the reason in why); the PNG is the page as before"]
                                     if vector else [])
                                  + (["--trim: each image was first cut to the box of what it shows (panels[].trim: "
                                      "box_px = left, top, right, bottom in the file's pixels)"] if trim else []))
    if trim:
        n_cut = sum(1 for c in cuts if any(c["cut_px"].values()))
        echo(f"trimmed: a blank border was cut from {n_cut} of {len(files)} image(s)")
    if vector:
        n_pdf = sum(1 for p in panels if p["pdf"]["placed"] == "pdf")
        for p in panels:
            if p["pdf"]["placed"] == "image" and p["pdf"].get("file"):
                log.warning("%s is in the PDF as pixels: %s", p["file"], p["pdf"]["why"])
        none = sum(1 for p in panels if p["pdf"]["placed"] == "image" and not p["pdf"].get("file"))
        echo(f"{n_pdf} of {len(files)} images placed as vector PDF"
             + (f"; {len(files) - n_pdf} as their own pixels, without loss" if n_pdf < len(files) else "")
             + (f" ({none} with no PDF beside the image)" if none else ""))
        result["vector_pdf"] = {"placed_as_pdf": n_pdf, "images": len(files)}
    for path in written + ([str(prov)] if prov else []):
        echo(path)
    echo(f"page {result['width_mm']:.1f} x {result['height_mm']:.1f} mm at {args.dpi} dpi, {len(files)} image(s)")
    return dict(result, files=written, provenance=str(prov) if prov else None)
