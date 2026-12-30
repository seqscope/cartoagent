"""`cartoagent figures compose --row A.png,B.png --row C.png -o OUT`: finished panels laid out as one page.

Each --row is a comma list of cells, left to right; a cell is one image, or several joined with `+`, stacked top
to bottom. The cells of a row get one height, chosen so that the row fills the page width; a stack's images share
one width. Nothing is redrawn: every image is only resized (never stretched, and never cropped unless --trim is
given) and placed on the background, with an optional bold letter above its top left corner. Writes
OUT.compose.png at --dpi (and .pdf / .tiff with --format) and OUT.compose.provenance.json, which lists the images
and where each one lies.

The page is US letter, or the size of --page-size, always at its full size (`figures.COMPOSE_PAGE`). The panels
start at the top margin and are made smaller when they are too tall. With --width-mm or --max-height-mm and no
--page-size (or with --page-size none) the page is instead as large as its panels.

--tag writes a text of one or more lines in a box at a corner of a fixed page, inside its margins; --tag-style sets
its look, size and place (`figures.TAG_STYLE`, `figures.tag_layout`). The panels keep clear of it: they start below
a tag at the top, and end above one at the bottom. Its text is never wrapped or made smaller: a text that does not
fit a width or height that was given stops the command, with the size it needs.

--panel-size own keeps the printed size of every image (its pixels at its own dpi, or |width=MM), so that the text
of the panels keeps its size; only a row that is too wide, or a block that is too tall, is made smaller, as a
whole. own-fill then resizes every row to the full width. `GAP:` in front of a row, --row-gap-mm and
--stack-gap-mm set the gaps one kind at a time, and |letter=, |left= and |right= belong to one image. Letters stand
above the images, or with --letter-place corner on their top left corners. On a fixed page and at the corner they
are drawn in the figure font (`figures.font_file`), elsewhere in the font matplotlib finds.

--trim: each image is first cut to the box of what it shows, so that its own blank border adds nothing to the gaps
and --gap-mm alone sets them. What an image shows is told from its own background: the pixels that are not
transparent when it has transparent pixels, else the pixels that differ from the colour of its corners (the colour
most corners have). A clean image is cut exactly, so the faint outer pixels of a letter are kept; a JPEG or a scan,
whose background is noisy, is cut with a small tolerance. Every image of the page is cut, a map on a plain black
or white background too (to its tissue, which changes the field it shows): leave --trim off for a page with such
maps. The Record lists, per image, the box cut. Figures drawn with `--trim` (`cartoagent
plot ... --trim`, `cartoagent sankey --trim`) have no border to cut; this option is for images made elsewhere.

The panels are --width-mm wide. With --max-height-mm, panels that would be taller are made narrower until they fit.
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
cut to the same part of the figure as the image. Letters and the tag are text in the PNG's font. The Record says, per
image, what was placed and why; the PNG and TIFF of the call do not change. On a fixed page the command also says
how small the smallest text is, and warns below the 5 pt of `figures check`. Needs pypdf.
"""

import io
import logging
import re
import zlib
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
PANEL_SIZES = ("row", "own", "own-fill")
LETTER_PLACES = ("above", "corner")
WIDTH_MM = 180.0                                # the page's width when it is as large as its panels
IMAGE_KEYS = ("letter", "width", "left", "right")       # the options of one image of --row
TEXT_MAX_BYTES = 5_000_000                      # the text of a PDF with a longer page content is not measured
MM = 25.4
_ROW_GAP = re.compile(r"^\s*(\d+(?:\.\d+)?):(.+)$", re.S)


def register(sub):
    p = sub.add_parser(
        KIND, help="lay finished panel images out as one page: rows, stacks, gaps, letters, a height limit",
        description="Place finished images (panels made by other commands) on one page. Each --row lists its "
                    "cells left to right, separated by commas; a cell is one image, or several joined with + "
                    "and stacked top to bottom. The cells of a row share one height and fill the page width, or "
                    "keep their printed size (--panel-size own). The page is US letter with margins "
                    "(--page-size, --margin-mm, --tag); with --width-mm or --max-height-mm and no --page-size "
                    "it is as large as its panels. Images are resized only, never stretched or redrawn, "
                    "and cropped only with --trim (each image is then cut to the box of what it shows). Writes OUT.compose.png "
                    "(and .pdf / .tiff with --format) and a Record of what lies where. The PDF is the PNG "
                    "page stored without loss; with --pdf vector it is put together from the PDFs saved "
                    "beside the images, so that text stays text.",
        **FC.help_example("figures compose"))
    p.add_argument("--row", action="append", default=[], metavar="[GAP:]CELL[,CELL...]", required=True,
                   help="one row of the page; repeat for each row. CELL is an image file, or FILE+FILE for images "
                        "stacked top to bottom in one cell. GAP: in front sets the space between the cells of this "
                        "row in mm (2:a.png,b.png). After an image, |letter=X gives it its own letter (|letter= gives "
                        "none); with --panel-size own or own-fill also |width=MM (printed width) and |left=MM, "
                        "|right=MM (room beside it). Quote a row that holds |")
    p.add_argument("--out", "-o", required=True, metavar="OUT", help="output prefix; writes OUT.compose.png ...")
    p.add_argument("--page-size", default=None, metavar="SIZE",
                   help="the page: letter (215.9 x 279.4 mm), a4 (210 x 297 mm) or WIDTHxHEIGHT in mm. It always has "
                        "this full size: the panels start at its top margin, and are made smaller when they are too "
                        "tall. Rows fill the width between the margins, or start at the left margin (--panel-size "
                        "own); a block made smaller to fit the height is centred. none: the page is as large as "
                        "its panels. Default: letter, or none when --width-mm or --max-height-mm is given")
    p.add_argument("--margin-mm", default=None, metavar="MM[,SIDE=MM...]",
                   help="with a fixed page, its margins in mm: one number for all sides, then any side of its own "
                        "(left, right, top, bottom), e.g. 5,top=3; a side that is not named keeps the default "
                        "(default 5.08,top=2.54)")
    p.add_argument("--tag", default=None, metavar="TEXT",
                   help="with a fixed page, any text in a box at a corner inside the margins; \\n starts a new line. "
                        "The panels keep clear of it (default: none)")
    p.add_argument("--tag-style", default=None, metavar="KEY=VALUE,...",
                   help="the look and place of --tag, lengths in mm. Text: pt (its size), font (a family, e.g. Arial), "
                        "weight (bold, normal), color, align (left, center, right). Box: fill (a colour or none), "
                        "border (a colour or none; it lies inside the box), border-pt, width and height (default: as "
                        "the text needs, and at least 6.5 high; a text that does not fit the size given stops the "
                        "command), pad (left and right of the text). Place: place (top-right, top-left, bottom-right, "
                        "bottom-left), offset-x and offset-y (from that corner of the margins into the page; below 0 "
                        "into the margin), gap (between the tag and the panels). (default "
                        "pt=11, weight=bold, color=#262626, align=center, fill=#d9d9d9, border=none, border-pt=0.5, "
                        "pad=2.5, place=top-right, offset-x=0, offset-y=0, gap=2.25)")
    p.add_argument("--panel-size", choices=PANEL_SIZES, default="row",
                   help="row: the cells of a row get one height and fill the width (default). own: every image keeps "
                        "its printed size (its pixels at its own dpi), so that its text does not shrink; a row wider "
                        "than the page is made smaller as a whole. own-fill: as own, then every row is resized as a "
                        "whole to fill the width. With own and own-fill cells are aligned at the top")
    p.add_argument("--width-mm", type=float, default=None,
                   help="width of the panels in mm (default 180; with a fixed page, all the width between the margins)")
    p.add_argument("--max-height-mm", type=float, default=None,
                   help="the tallest the page may be, in mm (with a fixed page: the panels); taller panels are made "
                        "narrower until they fit")
    p.add_argument("--gap-mm", type=float, default=2.0, help="space between cells, rows and stacked images, in mm "
                                                             "(default 2). GAP: in --row, --row-gap-mm and "
                                                             "--stack-gap-mm set one kind of space alone")
    p.add_argument("--row-gap-mm", type=float, default=None, metavar="MM",
                   help="space between rows, in mm (default: --gap-mm)")
    p.add_argument("--stack-gap-mm", type=float, default=None, metavar="MM",
                   help="space between images stacked in one cell, in mm (default: --gap-mm)")
    p.add_argument("--dpi", type=int, default=600, help="pixels per inch of the page (default 600)")
    p.add_argument("--letters", nargs="?", const="A", default=None, metavar="FIRST",
                   help="put a bold letter above the top left corner of every image, row by row: A, B, C ... "
                        "(or from FIRST, e.g. --letters D; a lower-case FIRST gives a, b, c). The n-th image of the "
                        "page gets the n-th letter; |letter=X in --row replaces it, |letter= leaves it out")
    p.add_argument("--letter-pt", type=float, default=9.0, help="letter size in points (default 9)")
    p.add_argument("--letter-place", choices=LETTER_PLACES, default="above",
                   help="above: a letter has room of its own above the image (default). corner: it is drawn on the "
                        "image's top left corner and takes no room (at the left edge of the room that |left=MM "
                        "keeps, when given)")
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


def parse_image(text, row):
    """One image of a --row, `FILE[|KEY=VALUE...]`: {file, letter, width, left, right}. letter None: not given (''
    is no letter); width None: the size its dpi gives; the lengths in mm. row: the whole --row, for the messages."""
    path, *options = text.split("|")
    out = {"file": path.strip(), "letter": None, "width": None, "left": 0.0, "right": 0.0}
    if not out["file"]:
        raise UserFixableError(f"--row '{row}': '{text}' names no image")
    for o in options:
        key, sep, v = (x.strip() for x in o.partition("="))
        if not sep or key not in IMAGE_KEYS:
            raise UserFixableError(f"--row '{row}': '{o.strip()}' is not an option of an image; use letter=X, "
                                   "width=MM, left=MM or right=MM")
        if key == "letter":
            out[key] = v
            continue
        try:
            mm = float(v)
        except ValueError:
            mm = -1.0
        if not (mm > 0 or (mm == 0 and key != "width")) or mm == float("inf"):
            raise UserFixableError(f"--row '{row}': {key}= is a length in mm, got '{v}'")
        out[key] = mm
    return out


def parse_row(text):
    """(gap, cells) of one --row: the `GAP:` in front in mm (None without one), and [[image, ...] per cell]."""
    m = _ROW_GAP.match(str(text))
    gap, rest = (float(m.group(1)), m.group(2)) if m else (None, str(text))
    cells = [[parse_image(f, text) for f in c.split("+") if f.strip()] for c in rest.split(",")]
    cells = [c for c in cells if c]
    if not cells:
        raise UserFixableError(f"--row '{text}' names no image")
    return gap, cells


def parse_rows(rows):
    """[[cell, ...], ...] with cell = [path, ...] (one image, or a stack)."""
    return [[[im["file"] for im in c] for c in parse_row(r)[1]] for r in rows]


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


TOO_MANY = ("a row has too many images for this page width: make the page wider (--width-mm), the gaps smaller "
            "(--gap-mm) or put fewer images in the row")


def layout(aspects, width, gap, band=0.0, row_gap=None, stack_gap=None):
    """Where every image lies when each row fills `width` and its cells share one height, in the unit of `width`.
    aspects: [[[w/h, ...] per cell] per row]. gap: the space between cells; band: the height kept free above each
    image (for its letter); each one number, or one per row. row_gap, stack_gap: the space between rows and between
    stacked images (default: the row's gap). Returns (boxes, height): boxes in the order of the images, each
    (x, y, w, h) of the image itself."""
    per_row = lambda v: list(v) if isinstance(v, (list, tuple)) else [v] * len(aspects)      # noqa: E731
    boxes, y, below = [], 0.0, 0.0
    for cells, gap, band in zip(aspects, per_row(gap), per_row(band)):
        inner = gap if stack_gap is None else stack_gap
        below = gap if row_gap is None else row_gap
        S = [sum(1.0 / a for a in c) for c in cells]                    # height of a stack per unit of width
        fixed = [len(c) * band + inner * (len(c) - 1) for c in cells]   # letter bands and gaps inside a cell
        h = (width - gap * (len(cells) - 1) + sum(f / s for f, s in zip(fixed, S))) / sum(1.0 / s for s in S)
        if h <= max(fixed):
            raise UserFixableError(TOO_MANY)
        x = 0.0
        for c, s, f in zip(cells, S, fixed):
            w = (h - f) / s
            yy = y
            for a in c:
                yy += band
                boxes.append((x, yy, w, w / a))
                yy += w / a + inner
            x += w + gap
        y += h + below
    return boxes, y - below


def layout_own(rows, width, gaps, row_gap, stack_gap, bands, fill=False):
    """Where every image lies when it keeps its printed size (--panel-size own, own-fill), in mm. rows: [[[(w, h,
    left, right), ...] per cell] per row], the printed size and the room beside the image; gaps, bands: one per row
    (as in `layout`). A row wider than `width` is made smaller as a whole; with fill every row is resized to
    `width`. Cells are aligned at the top. Returns (boxes, scales, height): the boxes as in `layout`, and per image
    its shown width over its printed width."""
    boxes, scales, y = [], [], 0.0
    for cells, gap, band in zip(rows, gaps, bands):
        columns = [max(left + w + right for w, h, left, right in c) for c in cells]
        room = width - gap * (len(cells) - 1)
        if room <= 0:
            raise UserFixableError(TOO_MANY)
        s = room / sum(columns)
        if not fill:
            s = min(1.0, s)
        x, tallest = 0.0, 0.0
        for c, column in zip(cells, columns):
            yy = y
            for w, h, left, _ in c:
                yy += band
                boxes.append((x + left * s, yy, w * s, h * s))
                scales.append(s)
                yy += h * s + stack_gap
            tallest = max(tallest, yy - stack_gap - y)
            x += column * s + gap
        y += tallest + row_gap
    return boxes, scales, y - row_gap


def _typed(args, dest):
    """Whether an option was given for this call (on the command line or with --set), and not by a spec file, which
    many figures share."""
    from cartoagent import figspec
    if getattr(args, dest) is None:
        return False
    st = figspec.active()
    return st is None or st.values.get(dest, {}).get("from", "command line") in ("command line", "--set")


def _page_block(args):
    """The fixed page: {width_mm, height_mm, margin_mm, tag (figures.tag_layout, or None), top_mm, bottom_mm: the room
    above and below the panels}; or None when the page is as large as its panels. US letter when no size of any kind
    is given."""
    from cartoagent import figures as F
    size, text = args.page_size, (args.tag or "").replace("\\n", "\n").strip()
    if size is None and args.width_mm is None and args.max_height_mm is None:
        size = F.COMPOSE_PAGE["size"]
    fixed = size is not None and str(size).strip().lower() != "none"
    if text and not fixed:
        raise UserFixableError("--tag needs a fixed page: give --page-size letter, a4 or WIDTHxHEIGHT")
    if not text and _typed(args, "tag_style"):
        log.warning("--tag-style is the look of --tag, the text on a fixed page; without --tag it is not used")
    if not fixed:
        if _typed(args, "margin_mm"):
            log.warning("--margin-mm is for a fixed page (--page-size); without one it is not used")
        return None
    w, h = F.page_size(size)
    m = F.COMPOSE_PAGE["margin_mm"]
    m = dict(m) if args.margin_mm is None else F.margins(args.margin_mm, default=m)
    P = {"width_mm": w, "height_mm": h, "margin_mm": m, "tag": None, "top_mm": m["top"], "bottom_mm": m["bottom"]}
    style = F.tag_style(args.tag_style)              # read also without a tag, so that a wrong key is said
    if text:
        P["tag"] = F.tag_layout(P, text, style, args.dpi)
        P.update({k: P["tag"][k] for k in ("top_mm", "bottom_mm")})
    return P


def _printed_mm(image, pixels, dpi):
    """(width, height) in mm an image is printed at: its |width=, else its pixels at the dpi it records."""
    w = image["width"]
    if w is None:
        if not dpi or float(dpi) <= 1:
            raise UserFixableError(f"{image['file']} does not say its printed size (no dpi): add |width=MM after it "
                                   "in --row")
        w = pixels[0] / float(dpi) * MM
    return w, w * pixels[1] / pixels[0]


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


def _shown_part(panel, box):
    """--pdf vector: the part [x0, y0, x1, y1] (pt) of the page beside an image that is shown: all of `box`, or
    with --trim the part the PNG shows."""
    x0, y0, x1, y1 = float(box.left), float(box.bottom), float(box.right), float(box.top)
    if panel.get("trim"):
        (l, t, r, b), (fw, fh) = panel["trim"]["box_px"], panel["trim"]["full_pixels"]
        sx, sy = (x1 - x0) / fw, (y1 - y0) / fh
        x0, y0, x1, y1 = x0 + l * sx, y1 - b * sy, x0 + r * sx, y1 - t * sy
    return [x0, y0, x1, y1]


def _smallest_text(panels):
    """--pdf vector on a fixed page: the text sizes on the page, in points, read from the PDFs placed on it.
    {min_pt, file, measured, images, below: [{file, min_pt, n}]}; below: the files with text under the floor of
    `figures check`. The scale is that of the layout, not of the boxes in whole pixels of the page; an image's own size
    is known to one pixel only, so text counts as under the floor when that pixel does not explain it. A PDF that
    cannot be read, or whose page content is very long, is not measured."""
    from cartoagent import figures as F
    pypdf = F._pypdf()
    floor, smallest, measured, below = F.DEFAULT_LIMITS["min_pt"], None, 0, []
    for p in panels:
        if p["pdf"]["placed"] != "pdf":
            continue
        try:
            src = pypdf.PdfReader(p["pdf"]["file"]).pages[0]
            content = src.get_contents()
            if content is not None and len(content.get_data()) > TEXT_MAX_BYTES:
                continue
            x0, y0, x1, y1 = part = _shown_part(p, src.cropbox)
            spans = F.measure_pdf(p["pdf"]["file"], 0, part, images=False)["spans"]
        except Exception:   # noqa: BLE001 - counted as not measured
            log.debug("cannot measure the text of %s", p["pdf"]["file"], exc_info=True)
            continue
        measured += 1
        k = min(p["width_mm"] / (x1 - x0), p["height_mm"] / (y1 - y0)) * 72.0 / MM
        one_pixel = 1.0 / min(p["pixels"]) + 1e-4                 # and the rounding of the dpi and the mm
        sizes = [s["size"] * k for s in spans]
        if not sizes:
            continue
        if smallest is None or min(sizes) < smallest[0]:
            smallest = (min(sizes), p["file"])
        small = [v for v in sizes if v * (1 + one_pixel) < floor]
        if small:
            below.append({"file": p["file"], "min_pt": round(min(small), 2), "n": len(small)})
    return {"min_pt": round(smallest[0], 2) if smallest else None, "file": smallest[1] if smallest else None,
            "measured": measured, "images": len(panels), "below": below}


def _vector_pdf(size, dpi, background, panels, texts, over=(), fixed=False):
    """--pdf vector: the page as PDF bytes. size: the PNG page in pixels; panels: each with px_box (left, top,
    width, height in page pixels, as the PNG places it) and pdf (from _beside); texts: the letters above the images as
    (xy in pixels, text, colour, Pillow font); over: what is drawn on top of the panels (corner letters, the tag), as
    a figures.Recorder keeps it. fixed: a fixed page, written as PDF 1.7. Same bytes on every run."""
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
            x0, y0, x1, y1 = _shown_part(p, src.cropbox)
        else:                                        # its own pixels: a page of one point per pixel
            x0, y0, (x1, y1) = 0.0, 0.0, p["pixels"]
            src = pypdf.PdfReader(io.BytesIO(F._png_pdf(_pixels(p, background), x1, y1))).pages[0]
        src.cropbox = RectangleObject([x0, y0, x1, y1])          # merge clips to it
        sx, sy = w / (x1 - x0), h / (y1 - y0)
        if p["pdf"]["placed"] == "pdf":              # never stretched: centred in the image's box
            sx = sy = min(sx, sy)
        dx, dy = (w - (x1 - x0) * sx) / 2, (h - (y1 - y0) * sy) / 2
        page.merge_transformed_page(src, Transformation().translate(-x0, -y0).scale(sx, sy)
                                    .translate(x + dx, H - top - h + dy))
    if over:
        top_layer = io.BytesIO()
        F.vector_pdf(top_layer, size, dpi, over, transparent=True, literal=True)
        page.merge_page(pypdf.PdfReader(top_layer).pages[0])
    writer = pypdf.PdfWriter()
    if fixed:                                        # the panels use transparency, which PDF 1.3 (the default) lacks
        writer.pdf_header = "%PDF-1.7"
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


def _place(args, P, gaps, per_row, sizes, dpis):
    """Where the images lie, from the top left corner of the block of panels, in mm. P: the page of _page_block;
    gaps: one per row; per_row: the images of each cell of each row; sizes, dpis: the pixels and the dpi of every
    image. {boxes, scales (None with --panel-size row), bands (kept above each image of a row for its letter), width,
    height, fit (what the block, its gaps and its letters were made smaller by)}."""
    row_gap = args.gap_mm if args.row_gap_mm is None else args.row_gap_mm
    stack_gap = args.gap_mm if args.stack_gap_mm is None else args.stack_gap_mm
    width, limit = args.width_mm, args.max_height_mm
    if P:
        m = P["margin_mm"]
        room_w = P["width_mm"] - m["left"] - m["right"]
        room_h = P["height_mm"] - P["top_mm"] - P["bottom_mm"]
        if room_w <= 0 or room_h <= 0:
            raise UserFixableError("the margins and the tag leave no room for panels on a page of "
                                   f"{P['width_mm']:g} x {P['height_mm']:g} mm")
        if width is not None and width > room_w + 0.05:
            raise UserFixableError(f"--width-mm {width:g} is wider than the {room_w:g} mm between the margins")
        width = room_w if width is None else width
        limit = room_h if limit is None else min(limit, room_h)
    elif width is None:
        width = WIDTH_MM
    band = args.letter_pt * 1.3 / 72 * MM if args.letter_place == "above" else 0.0
    bands = [band if any(im["shows"] for c in cells for im in c) else 0.0 for cells in per_row]
    size, scales, fit = iter(zip(sizes, dpis)), None, 1.0
    if args.panel_size == "row":
        aspects = [[[w / h for (w, h), _ in (next(size) for _ in c)] for c in cells] for cells in per_row]
        boxes, height = layout(aspects, width, gaps, bands, row_gap, stack_gap)
        for _ in range(40 if limit is not None else 0):      # the letter bands and gaps do not shrink: step to it
            if height <= limit + 1e-6:
                break
            width *= limit / height
            try:
                boxes, height = layout(aspects, width, gaps, bands, row_gap, stack_gap)
            except UserFixableError:
                if P:                            # the page is as wide as it can be: said below
                    break
                raise
        if P and height > limit + 0.05:
            raise UserFixableError("the panels do not fit the page: fewer rows, smaller gaps, or a larger --page-size")
    else:
        printed = [[[(*_printed_mm(im, *next(size)), im["left"], im["right"]) for im in c] for c in cells]
                   for cells in per_row]
        boxes, scales, height = layout_own(printed, width, gaps, row_gap, stack_gap, bands,
                                           fill=args.panel_size == "own-fill")
        if limit is not None and height > limit:
            fit = limit / height
            boxes = [tuple(v * fit for v in b) for b in boxes]
            scales, bands = [s * fit for s in scales], [b * fit for b in bands]
            width, height = width * fit, limit
    return {"boxes": boxes, "scales": scales, "bands": bands, "width": width, "height": height, "fit": fit}


def run(args):
    from PIL import Image, ImageColor, ImageDraw
    from cartoagent import figures as F
    Image.MAX_IMAGE_PIXELS = None
    parsed = [parse_row(r) for r in args.row]
    rows = parse_rows(args.row)
    images = [im for _, cells in parsed for c in cells for im in c]
    files = [f for cells in rows for c in cells for f in c]
    missing = [f for f in files if not Path(f).is_file()]
    if missing:
        raise UserFixableError("image not found: " + ", ".join(missing))
    formats = [{"tif": "tiff"}.get(f.strip().lower(), f.strip().lower()) for f in args.format.split(",")
               if f.strip()]
    bad = [f for f in formats if f not in FORMATS]
    if bad or not formats:
        raise UserFixableError(f"--format takes a comma list of {', '.join(FORMATS)}, got '{args.format}'")
    gaps = (args.gap_mm, args.row_gap_mm, args.stack_gap_mm)
    if (args.width_mm is not None and args.width_mm <= 0) or args.dpi <= 0 or args.letter_pt <= 0 \
            or any(g is not None and g < 0 for g in gaps):
        raise UserFixableError("--width-mm, --dpi and --letter-pt must be above 0, and --gap-mm, --row-gap-mm and "
                               "--stack-gap-mm 0 or more")
    if args.max_height_mm is not None and args.max_height_mm <= 0:
        raise UserFixableError("--max-height-mm must be above 0")
    own = args.panel_size != "row"
    for text, (_, cells) in zip(args.row, parsed):
        used = [k for c in cells for im in c for k in ("width", "left", "right") if im[k]]
        if used and not own:
            raise UserFixableError(f"--row '{text}': {used[0]}= needs --panel-size own or own-fill (with row, the "
                                   "images are sized to fill the width)")
    P = _page_block(args)
    tag = P["tag"] if P else None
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
    sizes, cuts, dpis = [], [], []               # cuts: per image, the box kept (--trim) or None
    for f in files:
        try:
            with Image.open(f) as im:
                full = im.size
                dpis.append((im.info.get("dpi") or (None,))[0])
                cuts.append(_cut(im, margin) if trim else None)
        except Exception:   # noqa: BLE001 - not an image PIL reads
            raise UserFixableError(f"{f} is not an image this command reads (PNG, JPEG or TIFF); a PDF panel has "
                                   "to be saved as PNG first") from None
        b = cuts[-1]["box_px"] if trim else (0, 0) + full
        sizes.append((b[2] - b[0], b[3] - b[1]))
    names = letters_from(args.letters, len(files)) if args.letters else [None] * len(files)
    for im, name in zip(images, names):
        im["shows"] = name if im["letter"] is None else im["letter"] or None
    lay = _place(args, P, [args.gap_mm if g is None else g for g, _ in parsed], [cells for _, cells in parsed],
                 sizes, dpis)
    # the page, and the top left corner of the panels on it
    width, height, x0, y0 = lay["width"], lay["height"], 0.0, 0.0
    if P:
        m = P["margin_mm"]
        x0, y0 = m["left"] + (P["width_mm"] - m["left"] - m["right"] - width) / 2, P["top_mm"]
        width, height = P["width_mm"], P["height_mm"]
    px = lambda mm: int(round(mm / MM * args.dpi))     # noqa: E731
    corner = args.letter_place == "corner"
    bands = [b for b, (_, cells) in zip(lay["bands"], parsed) for c in cells for _ in c]
    panels, enlarged, drawn = [], [], []         # drawn: each image's box and its letter's place in page pixels
    for i, (f, (w0, h0), box, cut) in enumerate(zip(files, sizes, lay["boxes"], cuts)):
        x, y, w, h = x0 + box[0], y0 + box[1], box[2], box[3]
        shown = w0 / (w / MM)
        panels.append({"file": f, "letter": images[i]["shows"], "x_mm": round(x, 3), "y_mm": round(y, 3),
                       "width_mm": round(w, 3), "height_mm": round(h, 3), "pixels": [w0, h0],
                       "shown_dpi": round(shown)})
        if cut:                                  # --trim: the box cut from the image (pixels of the file)
            panels[-1]["trim"] = cut
        if own:
            panels[-1]["scale"] = round(lay["scales"][i], 4)
        if shown < args.dpi * 0.98:
            enlarged.append(f"{f} ({shown:.0f} dpi at {w:.0f} mm wide)")
        if not P:                                # a page as large as its panels is drawn from the rounded numbers
            x, y, w, h = (panels[-1][k] for k in ("x_mm", "y_mm", "width_mm", "height_mm"))
        at = (px(x - images[i]["left"] * lay["scales"][i]) if own else px(x), px(y)) if corner else \
            (px(x), px(y - bands[i]))
        drawn.append(((px(x), px(y), max(1, px(w)), max(1, px(h))), at))
    if vector:                                   # per image: the PDF beside it, or its own pixels and why
        for p in panels:
            p["pdf"] = _beside(p)
    result = {"width_mm": round(width, 3), "height_mm": round(height, 3), "dpi": args.dpi, "panels": panels,
              "enlarged": enlarged}
    lettered, new_font = any(p["letter"] for p in panels), bool(P) or corner
    extra = {}                                   # what the Record says of the options that were used
    if own:
        extra["panel_size"] = args.panel_size
    extra.update({k: getattr(args, k) for k in ("row_gap_mm", "stack_gap_mm") if getattr(args, k) is not None})
    if corner:
        extra["letter_place"] = args.letter_place
    if lettered and new_font:
        extra["letter_font"] = F.font_file(bold=True)[1]
    if any(g is not None for g, _ in parsed):
        extra["row_gaps_mm"] = [args.gap_mm if g is None else g for g, _ in parsed]
    options = [{"file": im["file"], **({} if im["letter"] is None else {"letter": im["letter"]}),
                **{k: im[k] for k in ("width", "left", "right") if im[k]}} for im in images]
    if any(len(o) > 1 for o in options):
        extra["image_options"] = [o for o in options if len(o) > 1]
    if P:
        extra["fixed_page"] = {"size_mm": [P["width_mm"], P["height_mm"]], "margins_mm": P["margin_mm"],
                               "panels_mm": [round(v, 3) for v in (x0, y0, lay["width"], lay["height"])],
                               "fit": round(lay["fit"], 4)}
        result["fixed_page"] = extra["fixed_page"]
    if tag:
        result["tag"] = extra["tag"] = tag["record"]
    if own:
        lo, hi = min(lay["scales"]), max(lay["scales"])
        echo(f"panels shown at {100 * lo:.0f}" + (f" to {100 * hi:.0f}" if round(100 * hi) != round(100 * lo) else "")
             + " % of their printed size")
        small = [p["file"] for p, s in zip(panels, lay["scales"]) if s < 0.999]
        if small:
            log.warning("%d image(s) are shown smaller than they were printed (smallest %.1f %%), and their text with "
                        "them: %s", len(small), 100 * lo, "; ".join(small))
    if tools.is_dry_run():
        echo(f"would write a page of {width:.1f} x {height:.1f} mm with {len(files)} image(s) to {args.out}.{KIND}.*")
        return dict(result, dry_run=True)
    page = Image.new("RGB", (max(1, px(width)), max(1, px(height))), background)
    draw = ImageDraw.Draw(page)
    letter_px = args.letter_pt * lay["fit"] / 72 * args.dpi
    font = (F.pil_font(letter_px, bold=True) if new_font else _font(max(6, int(round(letter_px))))) if lettered \
        else None
    ink = (0, 0, 0) if sum(background) > 382 else (255, 255, 255)
    texts, placed = [], []                       # --pdf vector: the letters and each image's box in page pixels
    for p, (box, at) in zip(panels, drawn):
        with Image.open(p["file"]) as im:
            im = im.convert("RGBA")
            if p.get("trim"):
                im = im.crop(tuple(p["trim"]["box_px"]))
            im = im.resize(box[2:], Image.LANCZOS)
            under = Image.new("RGBA", box[2:], background + (255,))
            page.paste(Image.alpha_composite(under, im).convert("RGB"), box[:2])
        if p["letter"] and not corner:
            draw.text(at, p["letter"], fill=ink, font=font)
            texts.append((at, p["letter"], ink, font))
        placed.append(dict(p, px_box=box))
    over = F.Recorder(page)                      # on top of the panels: corner letters and the tag
    for p, (_, at) in zip(panels, drawn):
        if p["letter"] and corner:
            over.text(at, p["letter"], fill=ink, font=font, anchor="lt")
    if tag:
        F.draw_tag(over, tag)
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
            Path(path).write_bytes(_vector_pdf(page.size, args.dpi, background, placed, texts, over.ops, bool(P)))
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
                                          "panels": panels, **extra,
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
        if P:                                    # the page is the printed page: say how small its text is
            t = result["smallest_text"] = _smallest_text(placed)
            echo("smallest text: " + (f"{t['min_pt']:.2f} pt ({t['file']})" if t["file"] else "none found")
                 + f"; measured in {t['measured']} of {t['images']} images")
            if t["below"]:
                log.warning("text below %g pt on the page: %s; draw the panel larger or with larger text. Subscripts "
                            "count as text of their own", F.DEFAULT_LIMITS["min_pt"], "; ".join(
                                f"{b['file']} (smallest {b['min_pt']:.2f} pt, {b['n']} texts)" for b in t["below"]))
    for path in written + ([str(prov)] if prov else []):
        echo(path)
    echo(f"page {result['width_mm']:.1f} x {result['height_mm']:.1f} mm at {args.dpi} dpi, {len(files)} image(s)")
    return dict(result, files=written, provenance=str(prov) if prov else None)
