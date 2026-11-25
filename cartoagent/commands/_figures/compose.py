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
"""

import logging
from pathlib import Path

from cartoagent import figure_commands as FC, tools
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

KIND = "compose"
FORMATS = ("png", "pdf", "tiff")
MM = 25.4


def register(sub):
    p = sub.add_parser(
        KIND, help="lay finished panel images out as one page: rows, stacks, gaps, letters, a height limit",
        description="Place finished images (panels made by other commands) on one page. Each --row lists its "
                    "cells left to right, separated by commas; a cell is one image, or several joined with + "
                    "and stacked top to bottom. The cells of a row share one height and fill the page width. "
                    "Images are resized only, never stretched or redrawn, and cropped only with --trim (each "
                    "image is then cut to the box of what it shows). Writes OUT.compose.png "
                    "(and .pdf / .tiff with --format) and a Record of what lies where.",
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
    result = {"width_mm": round(width, 3), "height_mm": round(height, 3), "dpi": args.dpi, "panels": panels,
              "enlarged": enlarged}
    if tools.is_dry_run():
        echo(f"would write a page of {width:.1f} x {height:.1f} mm with {len(files)} image(s) to {args.out}.{KIND}.*")
        return dict(result, dry_run=True)
    page = Image.new("RGB", (max(1, px(width)), max(1, px(height))), background)
    draw = ImageDraw.Draw(page)
    font = _font(max(6, int(round(args.letter_pt / 72 * args.dpi)))) if args.letters else None
    ink = (0, 0, 0) if sum(background) > 382 else (255, 255, 255)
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
    prefix = f"{args.out}.{KIND}"
    Path(prefix).parent.mkdir(parents=True, exist_ok=True)
    written = []
    for fmt in formats:
        path = f"{prefix}.{fmt}"
        if fmt == "png":
            page.save(path, dpi=(args.dpi, args.dpi))
        elif fmt == "tiff":
            page.save(path, dpi=(args.dpi, args.dpi), compression="tiff_lzw")
        else:
            page.save(path, "PDF", resolution=float(args.dpi))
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
                                          **({"trim": True, "trim_margin_mm": margin} if trim else {})},
                                  notes=["finished images placed on one page: resized only, nothing redrawn"]
                                  + (["--trim: each image was first cut to the box of what it shows (panels[].trim: "
                                      "box_px = left, top, right, bottom in the file's pixels)"] if trim else []))
    if trim:
        n_cut = sum(1 for c in cuts if any(c["cut_px"].values()))
        echo(f"trimmed: a blank border was cut from {n_cut} of {len(files)} image(s)")
    for path in written + ([str(prov)] if prov else []):
        echo(path)
    echo(f"page {result['width_mm']:.1f} x {result['height_mm']:.1f} mm at {args.dpi} dpi, {len(files)} image(s)")
    return dict(result, files=written, provenance=str(prov) if prov else None)
