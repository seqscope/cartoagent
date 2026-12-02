"""`cartoagent draw factors|genes|cells|hex|raster|molecules`: pixel-aligned PNG maps of an ROI, a box or a Sample.

Every image of one run shares one Frame: the box [xmin, xmax) x [ymin, ymax) snapped outward to the --scale
grid, W = (xmax-xmin)/scale and H likewise. Pixel (i, j) covers x in [xmin + i*scale, xmin + (i+1)*scale);
row 0 = ymin (punkst orientation). So images of the same ROI/box/pad/scale are pixel aligned and the same size,
whatever tool drew them (tool outputs are cropped or padded to W x H; spatula/lowres sample pixel centres).

Everything is read from the Dataset's Catalog (local directory or public bucket; docs/adr/0001), or, for a local
Run directory, from its FICTURE2 output (docs/adr/0010): --source auto (factors, genes, hex, molecules) takes the
fic Route when the run has the files (molecules.choose_source), pmtiles forces the Catalog, fic exits 4 when the
fic Route is unavailable. Routes (punkst > spatula > pmpoint):
  factors  punkst draw-pixel-factors on
           - fic:      the decode's own `<s>.<m>_pixel.bin` (--in <prefix> --binary --filter; a pixel-mode decode
                       draws its pixels) [decode layers of a Run directory; ported from miniagent
                       commands/draw.py factor_route / draw_factors, route 'bin']
           - pmtiles:  the genes_all.pmtiles export of the frame (--result-set i: the layer's decode columns)
                       [decode layers]
           - table:    the molecule table written as '#x y K1 P1 [.. K3 P3]'            ['-cell' layers; any layer]
                       (molecules.load_molecules on the Route --source picks)
  genes    punkst draw-pixel-features on the genes PMTiles export of the frame, or (fic Route) on the run's tiled
           molecules `<s>.tiled.tsv` + .index, the genes checked against `<s>.tiled.features.tsv` instead of the
           Catalog's gene bins (ported from miniagent commands/draw.py draw_genes, route 'tiled')
  cells    pmpoint export-polygon (molecules.load_boundaries: cells merged by cell_id, squares deduplicated by
           barcode) -> NDJSON -> spatula draw-polygons (--scale = µm per pixel); polygons without a cluster
           (topK NA) grey (--unlabeled none hides them)
  hex      molecules.load_hexes (pmpoint export-polygon of the hex PMTiles; fic Route: the run's
           `<s>.<m>.results.tsv.gz`) -> '#x y topK topP 0..K-1' TSV ->
           punkst draw-lowres-factors (--offset 4, --radius = hex side)
           --heat K: numpy, the nearest hexagon centre within --radius of each pixel centre, coloured by its
           posterior for K on HEAT_STOPS (0 .. vmax; every hexagon opaque, unlike CartoScope's heatmap, which
           fades hexagons led by another factor). vmax auto = the largest per-Sample 99th percentile of the drawn
           hexagons' posterior rounded up to 0.05, shared by every Sample (--sample all: each Sample drawn at
           one µm/px). Also <out>.<model>-hex-heat-K.colorbar.png and .caption.md (ported from carto-ops-custom
           ms_overview.py)
  raster   go-pmtiles tiles (raster.raster_resample) resampled to the frame: nearest + black background for
           label rasters (model rasters, TopACT: what CartoScope shows), lanczos for continuous basemaps (dapi,
           sge, hne ...; white background for H&E). Source zoom: max zoom for nearest, else the coarsest with
           µm/px <= --scale (--zoom N overrides)
  molecules  numpy, no external tool: the molecule table (molecules.load_molecules, frame + jitter margin, all
           -l layers in one table) -> one point per UMI (--no-expand: per record), moved by a deterministic
           hash jitter of +-J µm (cartoagent/points.py) -> pixel floor((x - xmin) / scale) -> majority K1 per
           pixel (ties: summed P1, then smaller K; no colour averaging); also gene maps (-g, majority gene) and
           point density (--density, --cmap). --point-um D: every point is a filled disc of diameter D µm at its
           exact position (points.paint_discs), painted in hash order.

--scale is µm per pixel. Default (auto): density_scale = the smallest AUTO_SCALES step >= 0.5 at which the
Sample's mean molecule density gives >= MIN_MOL_PER_PX (0.2) molecules per pixel (capped at 2 µm/px; Xenium
kidney: 1 µm/px); 0.5 when the density is unknown. When the frame would exceed MAX_PIXELS (16 Mpx, e.g. a
whole Sample) the next coarser step that fits is used instead (logged; recorded in provenance).
--orient SPEC / --rotate-deg A (cartoagent/orient.py): each image is drawn raw (row 0 = ymin), then
flipped/rotated; --outline and --scalebar are drawn on top after that, in the oriented pixel grid. The
orientation and the affine map µm -> output pixel are recorded per image in provenance and in <png>.json.
Expansion assays (Dataset.expansion E != 1, e.g. Seq-Scope-X: Catalog coordinates are tissue µm x E): --bbox,
--pad and --scale stay in Catalog units; the scale bar and the reported µm/px are tissue µm (bar = UM x E units),
labelled 'expansion-corrected (Ex)', and E is recorded in the result and the provenance.
--fill-empty R [--fill-dim F] (factors, genes, molecules): display fill of the raw image; every pure-black pixel
within R px of a drawn pixel takes the nearest drawn pixel's colour times F.
--mask-roi ROI.geojson (any draw): pixels whose centre lies outside the polygon take the background colour
(raster.polygon_mask on the image as displayed, so the polygon stays in Catalog µm under --orient / --rotate-deg /
--rigid; with --fill-empty also once before the fill). Without --bbox / --roi the frame is the polygon's box.
Recorded in the Record (inputs.mask_roi, notes.images[].mask_roi) and in <png>.json (mask_roi).
factors --pixel-mode: blend | top (punkst: each molecule coloured, the colours of a pixel AVERAGED; --top-only is
not a per-pixel majority, see extern/punkst/script/draw_pixel_factors.cpp) | majority (raster.MajorityRaster, in
chunks: most frequent top label per pixel, ties to the higher summed P1, then the smaller K; request to punkst:
docs/upstream/punkst-pixel-majority.md). --island-smooth N is punkst's own exact count + smoothing.
--channels alone: the other labels are dropped before the count; with --others COLOR / --others-as-background
(modes majority and island-smooth) every label competes for the pixel first.
factors --grow K,K:UM (mode majority; display only): every pixel with >= --grow-min molecules of K (whoever wins
it; MajorityRaster.counts) grows by UM tissue µm into a round disk (raster.grow_disks) painted over the map after
the fill, rarest label last (--grow-order); the Record, <png>.json ('grow'), legend.tsv ('note') and the log
say the labels are enlarged and not to scale.
factors (mode blend) / hex --soft: --stretch quantile [--stretch-quantile Q --stretch-target T --gamma G] (display
only; apply_stretch): over the drawn (non-black) pixels of the map as drawn, the Q quantile of the brightness
max(R, G, B) is shown at T, then b -> b^(1/G); hue kept, black stays black. Recorded (notes.images[].stretch, the
options in params only when given), in <png>.json ('stretch') and in the printed result.
--scalebar-pt PT --print-width-mm MM: the scale-bar label is PT points on a page where the image is MM wide
(default: shorter side / 22 pixels).
--rigid RIGID.json (any draw; `cartoagent align search`): the moving Sample in the fixed Sample's frame. The fixed
frame (--bbox / --roi in fixed µm, else the moving Sample's extent mapped by the rigid) is covered by a moving
frame (align.moving_bounds) that the tools draw; the raw image is oriented with align.rigid_to_orient (mirror ->
yup, the rigid's clockwise angle) and cropped at the fixed frame's corner, so it is a raw image of the fixed frame
(sidecar bounds and um_to_px in fixed µm) and overlays a fixed-Sample draw of the same box. Translation rounded
to whole pixels (residual in provenance); rigid scale not applied.

Outputs: <out>[.<sample>][.<roi>].<layer | genes | <cell>-cells | <model>-hex | <model>-hex-heat-K |
<raster>-raster | <layer|genes|density>-molecules>.png (+ <png>.json sidecar), <out>.<what>.legend.tsv (image layer
K name color) and <out>.<what>.provenance.json, so draws of different kinds can share one --out prefix
(<sample> only with `hex --heat K --sample all`).
"""

import difflib
import json
import logging
import math
import re
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

from cartoagent import colors as colmod, fic as ficmod, groups as grpmod, layers as laymod, molecules as M
from cartoagent import orient as orientmod, points as ptsmod, raster as rastmod, roi as roimod, tools
from cartoagent import figure_commands as FC
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo
from cartoagent.colors import layer_override, split_colors
from cartoagent.dataset import canonical_model_id, open_from_args
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.plugins import register_subcommands
from cartoagent.tsv import read_header, write_tsv

log = logging.getLogger("cartoagent")

DEFAULT_SCALE = 0.5
MIN_MOL_PER_PX = 0.2        # density_scale target: mean molecules per pixel
MAX_DENSITY_SCALE = 2.0     # density_scale never goes coarser than this
AUTO_SCALES = (0.5, 1, 2, 4, 5, 10, 20, 50, 100)
MAX_PIXELS = 16_000_000
UNLABELED = "#4d4d4d"
FACTOR_SOURCES = M.SOURCES + ("table",)   # draw factors --source: the Routes plus the molecule-table input
SOURCE_HELP = ("where to read the molecules from: auto (default: a local Run directory's FICTURE2 output when it "
               "has the files, else the Catalog's PMTiles), pmtiles (the Catalog's PMTiles; reproduces the public "
               "numbers and maps), fic (only the FICTURE2 output; exit 4 when it is missing)")


# ---------------------------------------------------------------- frame

class Frame:
    """Pixel grid shared by all images of a run. whole=True: the whole Sample (cache key 'all')."""

    def __init__(self, xmin, ymin, xmax, ymax, scale, whole=False):
        self.scale = float(scale)
        self.xmin, self.ymin = float(xmin), float(ymin)
        self.width = int(round((float(xmax) - self.xmin) / self.scale))
        self.height = int(round((float(ymax) - self.ymin) / self.scale))
        if self.width < 2 or self.height < 2:
            raise UserFixableError(f"image would be {self.width}x{self.height} px; check --bbox/--scale")
        self.xmax = self.xmin + self.width * self.scale
        self.ymax = self.ymin + self.height * self.scale
        self.whole = whole
        self.given = None       # the box as given (--bbox + --pad) when snapping to the grid changed it

    def __repr__(self):
        return f"Frame({self.bounds}, scale={self.scale:g}, size={self.size})"

    @property
    def bounds(self):
        return (self.xmin, self.ymin, self.xmax, self.ymax)

    @property
    def size(self):
        return (self.width, self.height)

    def punkst_args(self, shift=0.0):
        """--xmin .. --ymax (+ --scale). shift moves the box by `shift` µm (pixel-centre sampling)."""
        f = lambda v: f"{v + shift:.6f}"   # noqa: E731
        return ["--xmin", f(self.xmin), "--xmax", f(self.xmax), "--ymin", f(self.ymin),
                "--ymax", f(self.ymax), "--scale", f"{self.scale:g}"]

    def to_px(self, x, y):
        """µm -> continuous pixel coordinates (row 0 = ymin)."""
        return ((np.asarray(x, dtype=float) - self.xmin) / self.scale,
                (np.asarray(y, dtype=float) - self.ymin) / self.scale)

    def region(self):
        """molecules.Region for extracts covering the frame (cached per box, or 'all')."""
        return M.Region("all") if self.whole else M.regions(bbox=self.bounds)[0]

    def describe(self):
        d = {"bounds": [round(v, 4) for v in self.bounds], "scale": self.scale, "size": list(self.size)}
        if self.given is not None:
            d["bbox_given"] = [round(v, 4) for v in self.given]
            d["bbox_snapped"] = True
        return d


def density_scale(ds, min_per_px=None):
    """Default µm/px: the smallest AUTO_SCALES step >= DEFAULT_SCALE at which the Sample's mean molecule density
    (`ds.molecule_density()`) gives at least `min_per_px` (MIN_MOL_PER_PX) molecules per pixel. Returns
    (scale, density); DEFAULT_SCALE when the density is unknown."""
    min_per_px = MIN_MOL_PER_PX if min_per_px is None else float(min_per_px)
    try:
        dens = ds.molecule_density()
    except Exception as e:     # noqa: BLE001 - the default scale must never fail a draw
        log.debug("no molecule density: %s", e)
        dens = None
    if not dens:
        return DEFAULT_SCALE, None
    for s in AUTO_SCALES:
        if s >= DEFAULT_SCALE and dens * s * s >= min_per_px:
            return float(min(s, MAX_DENSITY_SCALE)), dens
    return float(MAX_DENSITY_SCALE), dens


def auto_scale(bounds, scale=None, max_pixels=MAX_PIXELS, base=DEFAULT_SCALE):
    """`scale` if given; else `base`, or the smallest AUTO_SCALES step >= base with <= max_pixels."""
    if scale is not None:
        if scale <= 0:
            raise UserFixableError("--scale must be > 0")
        return float(scale)
    w, h = bounds[2] - bounds[0], bounds[3] - bounds[1]
    for s in (base,) + tuple(v for v in AUTO_SCALES if v > base):
        if (w / s) * (h / s) <= max_pixels:
            if s != base:
                log.info("frame %.0fx%.0f um: --scale %g um/px (auto, <= %d Mpx)", w, h, s, max_pixels // 10**6)
            return float(s)
    return float(AUTO_SCALES[-1])


def make_frame(bounds, scale=None, pad=0.0, whole=False, max_pixels=MAX_PIXELS, base=DEFAULT_SCALE):
    """Frame for (xmin, ymin, xmax, ymax) + pad, snapped outward to the scale grid."""
    xmin, ymin, xmax, ymax = (float(v) for v in bounds)
    xmin, ymin, xmax, ymax = xmin - pad, ymin - pad, xmax + pad, ymax + pad
    if xmin >= xmax or ymin >= ymax:
        raise UserFixableError(f"empty box {bounds}")
    s = auto_scale((xmin, ymin, xmax, ymax), scale, max_pixels, base)
    x0, y0 = math.floor(xmin / s + 1e-9) * s, math.floor(ymin / s + 1e-9) * s
    x1, y1 = math.ceil(xmax / s - 1e-9) * s, math.ceil(ymax / s - 1e-9) * s
    return Frame(x0, y0, x1, y1, s, whole=whole)


def box_frame(bbox, scale=None, pad=0.0, base=DEFAULT_SCALE):
    """make_frame for a box the user gave (--bbox, or the box of --mask-roi). When the box's edges are not on the
    --scale grid the frame is widened outward to it, so that maps of other boxes at the same scale share one
    pixel grid; the log then says so with the frame actually drawn, and the frame keeps the box as given (its
    describe() adds bbox_given, which goes into the sidecar and the Record)."""
    fr = make_frame(bbox, scale, pad, base=base)
    given = tuple(float(v) + d for v, d in zip(bbox, (-pad, -pad, pad, pad)))
    if any(abs(a - b) > 1e-6 for a, b in zip(given, fr.bounds)):
        fr.given = given
        log.info("the box %s was widened to the --scale %g grid (the frame of every map at this scale starts on "
                 "a multiple of %g um): the image covers x %g..%g, y %g..%g, %d x %d px. A box whose edges are "
                 "multiples of %g is drawn exactly", " ".join(f"{v:g}" for v in given), fr.scale, fr.scale,
                 fr.xmin, fr.xmax, fr.ymin, fr.ymax, fr.width, fr.height, fr.scale)
    return fr


def frames_for(ds, rois=None, bbox=None, pad=0.0, scale=None, base=None):
    """[(tag, Frame, [Roi])]: one frame for --bbox (all ROIs outlined), else one per ROI (bounds+pad), else the
    whole Sample. tag is None when there is a single frame. scale None = auto (density_scale of the Dataset, or
    `base` when given), coarser when the frame would exceed MAX_PIXELS."""
    rs = []
    for r in rois or []:
        rs += [r] if isinstance(r, roimod.Roi) else roimod.load_rois(r)
    if base is None and scale is None:
        base, dens = density_scale(ds)
        if dens is not None and base != DEFAULT_SCALE:
            log.info("--scale %g um/px (auto: %.3f molecules/um2 -> >= %g molecules/px; pass --scale to override)",
                     base, dens, MIN_MOL_PER_PX)
    base = DEFAULT_SCALE if base is None else base
    if bbox is not None:
        return [(None, box_frame(bbox, scale, pad, base=base), rs)]
    if rs:
        out = [(M.safe_name(r.name), make_frame(roimod.bounds(r), scale, pad, base=base), [r]) for r in rs]
        return [(None if len(out) == 1 else t, f, r) for t, f, r in out]
    return [(None, make_frame(ds.bbox(), scale, pad, whole=True, base=base), [])]


def fit_image(png, frame):
    """Crop or pad (black, at the far edges) a tool's PNG to exactly frame.size; returns the size the tool
    wrote. Origins agree, so this keeps alignment."""
    im = Image.open(png)
    got = im.size
    if got != frame.size:
        canvas = Image.new(im.mode, frame.size, 0)
        canvas.paste(im.crop((0, 0, min(got[0], frame.width), min(got[1], frame.height))), (0, 0))
        canvas.save(png)
        log.debug("%s: %dx%d -> %dx%d", Path(png).name, *got, *frame.size)
    return got


# ---------------------------------------------------------------- overlays

def _rgb(color):
    return colmod.hex_to_rgb(color)


def add_outline(png, rois, frame, color="#ffffff", width=2):
    """Draw ROI outer boundaries on a frame image. color 'roi' = each ROI's own colour. `frame` is anything
    with to_px(x, y) -> pixel coords: a Frame (raw image) or an orient.Placement."""
    im = Image.open(png).convert("RGB")
    d = ImageDraw.Draw(im)
    for r in rois:
        c = _rgb(r.color if color == "roi" else color)
        for poly in getattr(r.geom, "geoms", [r.geom]):
            x, y = frame.to_px(*np.asarray(poly.exterior.coords).T)
            pts = list(zip(x.tolist(), y.tolist()))
            d.line(pts + pts[:1], fill=c, width=int(width), joint="curve")
    im.save(png)


MASK_RULE = ("a pixel is kept when its centre lies inside the polygon (inside any polygon of the file); every other "
             "pixel takes the background colour")


def load_mask(path):
    """`--mask-roi FILE`: {'file', 'rois', 'geom' (the union of the file's polygons, Catalog µm), 'names',
    'hashes'}."""
    rois = roimod.load_rois(path)
    geom = rois[0].geom if len(rois) == 1 else roimod.union(rois).geom
    return {"file": str(path), "rois": rois, "geom": geom, "names": [r.name for r in rois],
            "hashes": [roimod.roi_hash(r) for r in rois]}


def apply_mask(png, geom, grid, background=(0, 0, 0)):
    """Set every pixel of a PNG whose centre lies outside the polygon `geom` (µm) to `background` (RGB), in
    place. grid: anything with to_px(x, y) -> pixel coordinates of this image: a Frame (raw image) or an
    orient.Placement (the image as displayed), so the polygon stays in tissue coordinates whatever the
    orientation. Returns counts for the Record."""
    im = Image.open(png)
    alpha = "A" in im.mode or "transparency" in im.info
    a = np.asarray(im.convert("RGBA" if alpha else "RGB")).copy()
    inside = rastmod.polygon_mask(geom, grid.to_px, a.shape[1], a.shape[0])
    bg = np.array(background, dtype=np.uint8)[:3]
    out = ~inside
    cleared = int((a[..., :3][out] != bg).any(axis=1).sum())
    a[..., :3][out] = bg
    if alpha:
        a[..., 3][out] = 255
    Image.fromarray(a, "RGBA" if alpha else "RGB").save(png, compress_level=rastmod.PNG_COMPRESS)
    return {"n_pixels_inside": int(inside.sum()), "n_pixels_outside": int(out.sum()), "n_pixels_cleared": cleared,
            "background": colmod.rgb_to_hex(*(int(v) for v in bg))}


def _background_rgb(info):
    """Background colour of a drawn image (black unless the draw says otherwise: raster --background, discs)."""
    bg = (info.get("disc") or {}).get("background") or info.get("background")
    if not bg:
        return (0, 0, 0)
    return tuple(colmod.hex_to_rgb(bg)) if isinstance(bg, str) else tuple(int(v) for v in bg)[:3]


def fill_empty(png, radius, dim=0.5, inside=None, applied="before orientation, outlines and scale bar"):
    """Display fill: every empty (pure black) pixel within `radius` pixels (Euclidean) of a drawn (non-black)
    pixel takes the colour of the nearest drawn pixel times `dim`, so a sparse molecule map reads as tissue
    while drawn pixels keep their full colour. Pixels farther than `radius` stay black. Rewrites the PNG in
    place (an alpha channel is kept). inside: optional boolean mask of the pixels that may be filled (e.g. the
    rotated source frame, so expanded corners stay black). Returns a provenance dict."""
    from scipy import ndimage
    radius, dim = float(radius), float(dim)
    if radius < 0:
        raise UserFixableError(f"--fill-empty must be >= 0 pixels, got {radius:g}")
    if not 0.0 <= dim <= 1.0:
        raise UserFixableError(f"--fill-dim must be in [0, 1], got {dim:g}")
    im = Image.open(png)
    alpha = "A" in im.mode or "transparency" in im.info
    a = np.asarray(im.convert("RGBA" if alpha else "RGB")).copy()
    rgb = a[..., :3]
    empty = ~rgb.any(axis=2)
    n_drawn = int((~empty).sum())
    info = {"radius_px": radius, "dim": dim, "empty": "pure black (0,0,0) pixels", "n_drawn": n_drawn, "n_filled": 0,
            "applied": applied}
    if radius == 0 or n_drawn == 0 or not empty.any():
        return info
    dist, (iy, ix) = ndimage.distance_transform_edt(empty, return_indices=True)
    fill = empty & (dist <= radius)
    if inside is not None:
        fill &= inside
    src = a[iy[fill], ix[fill]]
    src[:, :3] = np.clip(np.rint(src[:, :3].astype(np.float32) * dim), 0, 255).astype(np.uint8)
    a[fill] = src
    Image.fromarray(a, "RGBA" if alpha else "RGB").save(png)
    info["n_filled"] = int(fill.sum())
    return info


# ---------------------------------------------------------------- display brightness (--stretch, blended maps)
# A display rule, not a value tuned on a Dataset: the defaults are the usual percentile stretch of image viewers.

STRETCH_MODES = ("none", "quantile")
STRETCH_DEFAULTS = {"quantile": 0.995, "target": 0.9, "gamma": 1.0}
STRETCH_DESTS = ("stretch", "stretch_quantile", "stretch_target", "gamma")   # recorded only when given


def _stretch_args(p):
    g = p.add_argument_group("display brightness (blended colours only)")
    g.add_argument("--stretch", choices=STRETCH_MODES, default=None,
                   help="brighten a map whose blended colours read dark (e.g. a whole section of a few "
                        "programs): quantile = scale every drawn pixel so that the --stretch-quantile of the drawn "
                        "pixels' brightness (the brightest of R, G, B) is shown at --stretch-target of full "
                        "brightness. Each colour keeps its hue and black (no molecule) stays black; only the "
                        "display changes, and the Record, the <png>.json sidecar and the printed result say so "
                        "('brightness stretched to the 99.5th percentile'); say it in the figure legend too. "
                        "Applied to the map as drawn, before --fill-empty, --orient, --mask-roi, outlines and "
                        "scale bar. Only for blended colours: draw factors in --pixel-mode blend (the default), "
                        "draw hex with --soft. Default none (the colours as drawn)")
    g.add_argument("--stretch-quantile", type=float, default=None, metavar="Q",
                   help=f"with --stretch quantile: the share of drawn pixels at or below the reference brightness, "
                        f"in (0, 1] (default {STRETCH_DEFAULTS['quantile']:g}); brighter pixels saturate")
    g.add_argument("--stretch-target", type=float, default=None, metavar="T",
                   help=f"with --stretch quantile: the brightness, in (0, 1], at which the reference is shown "
                        f"(default {STRETCH_DEFAULTS['target']:g})")
    g.add_argument("--gamma", type=float, default=None, metavar="G",
                   help=f"with --stretch quantile: after the stretch each brightness b becomes b^(1/G); G > 1 "
                        f"lifts dim pixels more than bright ones, G < 1 the opposite (default "
                        f"{STRETCH_DEFAULTS['gamma']:g} = no change)")


def stretch_spec(args, blended=True, why=""):
    """The --stretch options as {'quantile', 'target', 'gamma'}, or None for no stretch. Exit 4 for a value out of
    range, an option given without --stretch quantile, or a map that is not drawn in blended colours (`blended`: a
    bool or a function asked only when --stretch is given; `why` says how to get one)."""
    mode = getattr(args, "stretch", None) or "none"
    vals = {k: getattr(args, d, None) for k, d in (("quantile", "stretch_quantile"), ("target", "stretch_target"),
                                                   ("gamma", "gamma"))}
    if mode not in STRETCH_MODES:
        raise UserFixableError(f"--stretch must be one of {', '.join(STRETCH_MODES)}, got {mode!r}")
    if mode == "none":
        given = [f"--{d.replace('_', '-')}" for k, d in (("quantile", "stretch_quantile"),
                                                         ("target", "stretch_target"), ("gamma", "gamma"))
                 if vals[k] is not None]
        if given:
            raise UserFixableError(f"{', '.join(given)} {'needs' if len(given) == 1 else 'need'} --stretch quantile")
        return None
    out = {k: float(STRETCH_DEFAULTS[k] if v is None else v) for k, v in vals.items()}
    for k, flag in (("quantile", "--stretch-quantile"), ("target", "--stretch-target")):
        if not (math.isfinite(out[k]) and 0 < out[k] <= 1):
            raise UserFixableError(f"{flag} must be in (0, 1], got {out[k]:g}")
    if not (math.isfinite(out["gamma"]) and out["gamma"] > 0):
        raise UserFixableError(f"--gamma must be > 0, got {out['gamma']:g}")
    if not (blended() if callable(blended) else blended):
        raise UserFixableError("--stretch brightens blended colours only; " + why)
    return out


def _ordinal(v):
    """99.5 -> '99.5th', 99 -> '99th', 91 -> '91st'."""
    s = f"{v:g}"
    if "." in s or "e" in s:
        return s + "th"
    n = int(round(v))
    return s + ("th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def stretch_note(spec):
    """The sentence a figure legend gives for a stretched map."""
    note = f"brightness stretched to the {_ordinal(spec['quantile'] * 100)} percentile"
    if spec["target"] != STRETCH_DEFAULTS["target"]:
        note += f" (shown at {spec['target'] * 100:g}% of full brightness)"
    if spec["gamma"] != 1.0:
        note += f", gamma {spec['gamma']:g}"
    return note + "; display only"


def apply_stretch(png, spec):
    """Brighten a drawn map in place (display only): the brightness b of a pixel is the largest of its R, G, B
    (0..1); over the drawn (non-black) pixels the spec['quantile'] of b is the reference r, and every drawn pixel's
    colour is multiplied by min(1, b * target / r) ^ (1 / gamma) / b, so it keeps its hue, never clips a channel, and
    black stays black (a drawn pixel never becomes black). Returns the record dict (gain, reference, pixels)."""
    im = Image.open(png)
    alpha = "A" in im.mode or "transparency" in im.info
    a = np.asarray(im.convert("RGBA" if alpha else "RGB")).copy()
    rgb = a[..., :3].astype(np.float64)
    b = rgb.max(axis=2) / 255.0
    on = b > 0
    rec = {"mode": "quantile", **spec, "brightness": "the largest of R, G, B of a pixel, 0..1",
           "pixels": "the drawn (non-black) pixels of the map as drawn, before --fill-empty, --orient and "
                     "--mask-roi", "n_pixels": int(on.sum()), "note": stretch_note(spec)}
    if not on.any():
        rec.update(reference=None, gain=1.0, n_saturated=0)
        return rec
    ref = float(np.quantile(b[on], spec["quantile"]))
    gain = spec["target"] / ref
    nb = np.minimum(1.0, b[on] * gain)
    sat = int((b[on] * gain >= 1.0).sum())
    if spec["gamma"] != 1.0:
        nb = nb ** (1.0 / spec["gamma"])
    nb = np.maximum(nb, 1.0 / 255.0)             # a drawn pixel stays drawn: its brightest channel at least 1
    a[..., :3][on] = np.clip(np.rint(rgb[on] * (nb / b[on])[:, None]), 0, 255).astype(np.uint8)
    Image.fromarray(a, "RGBA" if alpha else "RGB").save(png, compress_level=rastmod.PNG_COMPRESS)
    rec.update(reference=round(ref, 6), gain=round(gain, 6), n_saturated=sat)
    return rec


def _stretch_png(png, info, spec):
    """--stretch on one drawn map: the Record (info['stretch']), the sidecar (info['sidecar']['stretch']) and
    the log."""
    if spec is None or info is None or tools.is_dry_run():
        return info
    rec = apply_stretch(png, spec)
    info["stretch"] = rec
    info.setdefault("sidecar", {})["stretch"] = {k: rec[k] for k in ("mode", "quantile", "target", "gamma",
                                                                    "reference", "gain", "note")}
    log.info("%s: %s (reference brightness %s, gain %.3g)", Path(png).name, rec["note"],
             "-" if rec["reference"] is None else f"{rec['reference']:.3f}", rec["gain"])
    return info


def parse_grow(specs, order=None, grow_min=1):
    """`--grow K,K:UM` (repeatable) -> {K: UM}; `--grow-order K,K` -> the order given (it must list every grown
    label) or None; exit 4 on a malformed or contradictory spec."""
    grow = {}
    for spec in specs or []:
        ks, sep, um = str(spec).rpartition(":")
        try:
            um = float(um)
            labels = [int(k) for k in ks.split(",") if k.strip()]
        except ValueError:
            labels, um = [], None
        if not sep or not labels or um is None or not math.isfinite(um) or um < 0:
            raise UserFixableError(f"--grow takes K,K:UM (labels, then the radius in tissue µm, >= 0), e.g. "
                                   f"66,93:24; got '{spec}'")
        for k in labels:
            if k in grow:
                raise UserFixableError(f"--grow: label {k} is given twice")
            grow[k] = um
    if order is not None and not grow:
        raise UserFixableError("--grow-order needs --grow")
    if grow_min is not None and int(grow_min) < 1:
        raise UserFixableError(f"--grow-min must be at least 1 molecule, got {grow_min}")
    if order:
        order = [int(k) for k in str(order).split(",") if k.strip()]
        if sorted(order) != sorted(grow):
            raise UserFixableError(f"--grow-order must list every --grow label once ({', '.join(map(str, grow))}), "
                                   f"got {', '.join(map(str, order))}")
    return grow, order or None


def grow_note(rows, short=False, min_molecules=1):
    """The plain sentence every output of `draw factors --grow` carries: which labels were enlarged, by how much
    (short: without the how)."""
    by_um = {}
    for r in rows:
        name = str(r.get("name") or r["K"])
        by_um.setdefault(r["um"], []).append(str(r["K"]) if name == str(r["K"]) else f"{r['K']} ({name})")
    parts = [f"{'label' if len(ks) == 1 else 'labels'} {', '.join(ks)} enlarged by {um:g} µm"
             for um, ks in by_um.items()]
    if short:
        return "; ".join(parts) + " for visibility: not to scale"
    least = "a molecule" if min_molecules == 1 else f"at least {min_molecules} molecules"
    return "; ".join(parts) + f" for visibility (each pixel with {least} of the label grown into a disk of " \
        "that radius and drawn on top): not to scale"


def paint_grow(png, grow, radius_px, inside=None, place=None):
    """`draw factors --grow`: grow the seed pixels of each label (grow['labels'][i]['seed'], a boolean array of
    the raw frame) into disks of radius_px[K] pixels and paint them over the image in the label's colour, in
    the order of grow['labels'] (the last on top). inside: optional boolean mask of the pixels that may seed (the
    --mask-roi polygon). place: an orient.Placement when the PNG is already oriented (the disks are drawn in the
    raw frame, then moved onto its grid, nearest neighbour). In place; returns per-label counts for the Record."""
    im = Image.open(png)
    alpha = "A" in im.mode or "transparency" in im.info
    a = np.asarray(im.convert("RGBA" if alpha else "RGB")).copy()
    rows, top = [], None
    for i, row in enumerate(grow["labels"]):
        seed = row.pop("seed")
        if inside is not None:
            seed = seed & inside
        disk = rastmod.grow_disks(seed, radius_px[row["K"]])
        if top is None:
            top = np.zeros(disk.shape, dtype=np.int16)       # 0 = no disk, i + 1 = the i-th label (the last wins)
        top[disk] = i + 1
        rows.append(dict(row, radius_px=round(float(radius_px[row["K"]]), 4), n_seed_pixels=int(seed.sum())))
    if top is not None and inside is not None:
        top[~inside] = 0                                      # a disk ends at the polygon, as the map does
    if top is not None and place is not None:
        top = place.orient.resample(top, fill=0)
    for i, row in enumerate(rows):
        on = top == i + 1
        a[..., :3][on] = colmod.hex_to_rgb(row["color"])
        if alpha:
            a[..., 3][on] = 255
        row["n_pixels_painted"] = int(on.sum())               # on top in the end (a later label may cover some)
    out = rows
    Image.fromarray(a, "RGBA" if alpha else "RGB").save(png, compress_level=rastmod.PNG_COMPRESS)
    return out


def _apply_grow(png, info, grow, frame, mask=None, expansion=1.0, applied="after the display fill, before "
                "orientation, outlines and scale bar", place=None):
    """Paint the --grow disks on a raw map (frame grid) and say so everywhere: info['grow'] (the Record),
    info['sidecar']['grow'] (<png>.json, for `plot panel`), a note on the legend rows and the log. The radius is
    tissue µm (Catalog units / expansion); with --mask-roi only pixels whose centre is inside the polygon seed."""
    px = {r["K"]: r["um"] * float(expansion or 1.0) / frame.scale for r in grow["labels"]}
    inside = (rastmod.polygon_mask(mask["geom"], frame.to_px, frame.width, frame.height)
              if mask is not None else None)
    rows = paint_grow(png, grow, px, inside, place=place)
    note = grow_note(rows, min_molecules=grow["min_molecules"])
    info["grow"] = {"labels": rows, "min_molecules": grow["min_molecules"], "order": grow["order"],
                    "draw_order": [r["K"] for r in rows], "applied": applied, "not_to_scale": True, "note": note,
                    "frame": "only molecules inside the frame are enlarged: a label just outside it does not "
                             "reach in",
                    **({"seeds": "only pixels whose centre lies inside --mask-roi are enlarged, and a disk ends "
                                 "at the polygon (nothing is drawn outside it)"} if inside is not None else {})}
    absent = [str(r["K"]) for r in rows if not r["n_seed_pixels"]]
    if absent:
        info["grow"]["warning"] = (
            f"--grow: {'label' if len(absent) == 1 else 'labels'} {', '.join(absent)} "
            f"{'has' if len(absent) == 1 else 'have'} no pixel with "
            + ("a molecule" if grow["min_molecules"] == 1 else f"at least {grow['min_molecules']} molecules")
            + " in this frame" + (" inside --mask-roi" if inside is not None else "") + ", so nothing was enlarged")
        log.warning("%s", info["grow"]["warning"])
    info.setdefault("sidecar", {})["grow"] = {
        "note": grow_note(rows, short=True), "not_to_scale": True, "min_molecules": grow["min_molecules"],
        "labels": [{k: r[k] for k in ("K", "name", "color", "um")} for r in rows]}
    um = {r["K"]: r["um"] for r in rows}
    for row in info.get("legend") or []:
        if row.get("layer") != info.get("layer"):
            continue
        if info.get("groups"):                     # a --groups legend lists groups: name the enlarged members
            mine = [k for k in um if str(k) in str(row.get("members") or "").split(",")]
            if mine:
                row["note"] = "; ".join(f"label {k} enlarged by {um[k]:g} µm" for k in mine) \
                    + " for visibility; not to scale"
        elif row.get("K") in um:
            row["note"] = f"enlarged by {um[row['K']]:g} µm for visibility; not to scale"
    log.info("%s: %s", Path(png).name, note)
    return info["grow"]


def _font(px):
    """(font, has_micro): DejaVu Sans from matplotlib when available (has 'µ'), else PIL's default."""
    try:
        from matplotlib import font_manager
        path = font_manager.findfont("DejaVu Sans")
        try:
            return ImageFont.truetype(path, px), True
        except TypeError:     # a Pillow that takes whole pixel sizes only
            return ImageFont.truetype(path, int(round(px))), True
    except Exception:     # noqa: BLE001 - any font problem: fall back to the bitmap font
        px = int(round(px))
        try:
            return ImageFont.load_default(size=px), False
        except TypeError:     # Pillow < 10.1
            return ImageFont.load_default(), False


def expansion_note(expansion):
    """'expansion-corrected (3x)' for an Expansion factor other than 1, else ''."""
    e = float(expansion or 1.0)
    return f"expansion-corrected ({e:g}x)" if e != 1 else ""


def scalebar_units(um, expansion=1.0):
    """Length in Catalog coordinate units of a scale bar of `um` tissue µm: um x the Expansion factor (an expansion
    assay's coordinates are tissue µm times the factor)."""
    return float(um) * float(expansion or 1.0)


def tissue_um_per_px(frame, expansion=1.0):
    """Tissue µm per pixel of a frame (its --scale divided by the Expansion factor)."""
    return frame.scale / float(expansion or 1.0)


PT_MM = 25.4 / 72           # one typographic point in mm
SCALEBAR_LABEL_DIV = 22     # default label height: the shorter image side / 22 pixels (at least 10)


def scalebar_label_px(size, label_pt=None, print_width_mm=None):
    """Font size in pixels of the scale-bar label of an image of `size` (W, H) pixels. Default (no label_pt):
    max(10, shorter side / 22), a size relative to the image, so its size in print depends on how wide the image
    is printed. With label_pt and print_width_mm (the width the image has on the page): label_pt points in
    print, i.e. label_pt x (25.4 / 72) mm x (W / print_width_mm) pixels per mm (a fraction of a pixel is kept:
    the font is scaled to it)."""
    W, H = int(size[0]), int(size[1])
    if label_pt is None and print_width_mm is None:
        return max(10, round(min(W, H) / SCALEBAR_LABEL_DIV))
    if label_pt is None or print_width_mm is None:
        raise UserFixableError("the scale-bar label size in print needs both --scalebar-pt (points) and "
                               "--print-width-mm (the width at which the image is printed)")
    if not (label_pt > 0 and print_width_mm > 0):
        raise UserFixableError("--scalebar-pt and --print-width-mm must be > 0")
    return max(1.0, round(float(label_pt) * PT_MM * W / float(print_width_mm), 2))


def scalebar_label_pt(label_px, width_px, print_width_mm):
    """Points in print of a label of `label_px` pixels on an image `width_px` wide printed `print_width_mm` wide."""
    return float(label_px) * float(print_width_mm) / float(width_px) / PT_MM


def add_scalebar(png, frame, um, color="#ffffff", label=True, expansion=1.0, label_px=None):
    """Scale bar of `um` tissue µm at the bottom right of the image as displayed (after any --orient). With an
    Expansion factor E the bar spans um x E Catalog units and its label adds 'expansion-corrected (Ex)'.
    label_px: font size of the label in pixels (default: scalebar_label_px of the image, shorter side / 22).
    Returns the bar length in pixels."""
    im = Image.open(png).convert("RGB")
    d = ImageDraw.Draw(im)
    W, H = im.size
    L = scalebar_units(um, expansion) / frame.scale
    if L > 0.9 * W:
        log.warning("scale bar of %g um (%d px) is wider than the image (%d px)", um, L, W)
    side = min(W, H)
    t = max(2, round(side / 80))
    m = max(4, round(side * 0.04))
    x1, y1 = W - m, H - m
    # pixels x1 - L .. x1 - 1: exactly L pixels wide (PIL rectangles include both corners)
    d.rectangle([x1 - L, y1 - t, x1 - 1, y1], fill=_rgb(color))
    if label:
        f, micro = _font(label_px if label_px else scalebar_label_px((W, H)))
        lines = [f"{um:g} {'µ' if micro else 'u'}m"]
        if expansion_note(expansion):
            lines.insert(0, expansion_note(expansion))
        gap = 3 if not label_px else max(3, round(label_px * 0.25))
        y = y1 - t - gap
        for text in reversed(lines):   # bottom line (the length) just above the bar, the note above it
            bb = d.textbbox((0, 0), text, font=f)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            tx = min(x1 - L / 2 - tw / 2, W - 2 - tw)   # centred over the bar, kept inside the image
            d.text((max(2, tx) - bb[0], y - th - bb[1]), text, fill=_rgb(color), font=f)
            y -= th + gap
    im.save(png)
    return L


# ---------------------------------------------------------------- helpers

def _num(v):
    return f"{float(v):.6f}".rstrip("0").rstrip(".")


def _color_list(colors, n, fallback):
    """Comma string / list of hex colours -> n '#rrggbb' strings (fallback list if None)."""
    if colors:
        cs = [c.strip() for c in colors.split(",")] if isinstance(colors, str) else list(colors)
        if len(cs) < n:
            raise UserFixableError(f"{n} items but only {len(cs)} colors given")
        return [colmod.rgb_to_hex(colmod.hex_to_rgb(c)) for c in cs[:n]]
    return list(fallback)[:n]


def _apply_override(base, table, layer):
    if table is None:
        return base
    out, uncovered = colmod.override(base, table)
    log.info("%s: colours from %s%s", layer, table.attrs.get("source", "--colors"),
             f" ({len(uncovered)} label(s) not in it keep the layer colour)" if uncovered else "")
    return out


def _check_overrides(tables, lays):
    """Every --colors LAYER:TSV must name a layer that is drawn (a typo would silently do nothing)."""
    bad = [k for k, t in tables.items() if not any(layer_override({k: t}, ly.id) is not None for ly in lays)]
    if bad:
        raise UserFixableError(f"--colors given for layer(s) {bad} that are not drawn ({[ly.id for ly in lays]})")


def _legend(image, layer, ks, names, hexes):
    return [{"image": Path(image).name, "layer": layer, "K": int(k), "name": n, "color": c}
            for k, n, c in zip(ks, names, hexes)]


def _int_list(s):
    if s is None or s == "":
        return None
    items = s.split(",") if isinstance(s, str) else s
    try:
        return [int(v) for v in items]
    except ValueError:
        raise UserFixableError(f"expected a comma list of integers, got {s!r}") from None


def _gene_list(s):
    items = s.split(",") if isinstance(s, str) else list(s or [])
    return [g.strip() for g in items if g and g.strip()]


def _cols(path, wanted):
    """0-based column index of each wanted name (x/y/gene/count aliases) in a punkst TSV header."""
    hdr = [M.RENAME.get(h.lstrip("#"), h.lstrip("#")) for h in read_header(path)]
    out = []
    for w in wanted:
        if w not in hdr:
            raise UserFixableError(f"{path}: no column '{w}' (has {hdr})")
        out.append(hdr.index(w))
    return out


def _genes_export(ds, frame, genes=None, refresh=False, decode_ids=None):
    """Prefix of a genes PMTiles export covering the frame (cached; None in dry-run). Whole Sample + genes in one
    bin: that bin's export, else genes_all. decode_ids: the decode Layers read from the export (punkst
    --result-set); the genes_all export is then measured for lost decode labels (molecules.check_export_labels)."""
    reg = frame.region()
    if frame.whole and genes:
        bins = ds.genes_pmtiles(genes)
        if len(bins) == 1:
            return M.export_pmtiles(ds, reg, next(iter(bins)), refresh=refresh)
    return M.export_genes_all(ds, reg, refresh=refresh, decode_ids=decode_ids)


def _result_set(prefix, decode_id):
    """Index of `<decode_id>_K1` among the *_K1 columns of an export header (punkst --result-set)."""
    ks = [h[:-3] for h in read_header(f"{prefix}.tsv") if h.endswith("_K1")]
    if decode_id not in ks:
        raise UserFixableError(f"{prefix}.tsv has no {decode_id}_K1 column (has {ks})")
    return ks.index(decode_id)


# ---------------------------------------------------------------- factors

def factor_route(ds, lay, source="auto"):
    """(input, Route) of one layer for draw factors. input: 'fic' (the decode's own .bin), 'pmtiles' (its columns
    in the genes PMTiles export) or 'table' (the molecule table); Route: the concrete molecule Route ('fic' |
    'pmtiles', molecules.choose_source) the input comes from. A decode layer takes its Route's own input; any other
    layer (e.g. '<cell>-cell') the molecule table read on the Route. source 'table' = the molecule table on the
    auto Route. An explicit 'fic' that cannot be met, and a local-only layer on 'pmtiles', exit 4 (choose_source).
    Ported from miniagent commands/draw.py factor_route (bin -> fic; no tsv/extra layers, ADR 0010)."""
    if source not in FACTOR_SOURCES:
        raise UserFixableError(f"unknown source '{source}' ({', '.join(FACTOR_SOURCES)})")
    route = M.choose_source(ds, [lay], "auto" if source == "table" else source)
    if source == "table" or lay.kind != "decode":
        return "table", route
    return route, route


def _saved_factor_route(saved, lay):
    """(input, Route) of a layer drawn from a saved table: 'saved-export' (a punkst export with an index and the
    layer's decode columns: punkst reads it directly) or 'table' (the molecule-table input); Route 'saved'."""
    tsv, idx = M.saved_files(saved)
    hdr = read_header(tsv)
    if idx is not None and lay.kind == "decode" and lay.decode_id and f"{lay.decode_id}_K1" in hdr:
        return "saved-export", M.SAVED_ROUTE
    if M.saved_layer_prefix(hdr, lay) is None:
        raise UserFixableError(f"--molecules {tsv}: no columns for layer {lay.id}")
    return "table", M.SAVED_ROUTE


def _layer_table(ds, lay, frame, refresh=False, route="auto", saved=None):
    """The molecule table of the frame with the layer's <id>_K1/_P1.. columns: read on `route`, or the saved
    table `saved` as saved."""
    if saved is not None:
        return M.read_saved(saved, layers=[lay])
    return M.load_molecules(ds, bbox=None if frame.whole else frame.bounds, layers=[lay], refresh=refresh,
                            source=route)


def _write_kp_table(ds, lay, frame, path, refresh=False, route="auto", saved=None):
    """'#x y K1 P1 [.. K3 P3]' TSV of the layer's labelled molecules in the frame (table input, on `route`, or
    from the saved table `saved`, as saved)."""
    df = _layer_table(ds, lay, frame, refresh=refresh, route=route, saved=saved)
    if tools.is_dry_run():
        return 0
    keep = df[f"{lay.id}_K1"].to_numpy() >= 0
    out = pd.DataFrame({"#x": np.char.mod("%.3f", df["x"].to_numpy(dtype=float)[keep]),
                        "y": np.char.mod("%.3f", df["y"].to_numpy(dtype=float)[keep])})
    for i in range(1, lay.top_k + 1):
        out[f"K{i}"] = df[f"{lay.id}_K{i}"].to_numpy()[keep]
        p = df[f"{lay.id}_P{i}"].to_numpy()[keep]
        out[f"P{i}"] = np.where(p > 0, p, 1.0) if lay.hard else p
    out.to_csv(path, sep="\t", index=False, float_format="%.4g")
    log.info("%s: %d/%d molecules labelled in the frame (molecule table route)", lay.id, keep.sum(), len(df))
    return int(keep.sum())


PIXEL_MODES = ("blend", "top", "majority")
PIXEL_RULES = {
    "blend": "punkst draw-pixel-factors: each molecule gets the blend of its top labels' colours, weighted by "
             "their probability; a pixel shows the average colour of its molecules",
    "top": "punkst draw-pixel-factors --top-only: each molecule gets the colour of its own most probable label; a "
           "pixel shows the average colour of its molecules (a pixel with molecules of two labels is a blend, not "
           "the majority label)",
    "island-smooth": "punkst draw-pixel-factors --top-only --island-smooth: each pixel takes the most frequent top "
                     "label of its molecules (ties: the label read first), then isolated pixels are relabelled "
                     "from their neighbours; the pixel is exactly its label's colour",
    "majority": "cartoagent (numpy, in chunks): each pixel takes the most frequent top label of its molecules "
                "(each table row counts once); ties go to the label with the higher summed top-label probability "
                "(each probability rounded to 6 decimals, so the order of the molecules never matters), then to "
                "the smaller label; the pixel is exactly that label's colour",
}


def pixel_mode_for(pixel_mode=None, top_only=False, island_smooth=0, others_as_background=False):
    """The rule that turns the molecules of a pixel into its colour: 'blend' | 'top' | 'island-smooth' (punkst)
    or 'majority' (cartoagent). pixel_mode None: 'top' with --top-only, else 'blend'; --island-smooth N is
    punkst's own exact count plus smoothing; --others-as-background needs one owner per pixel, so without
    --island-smooth it means 'majority'. Contradictions exit 4."""
    if pixel_mode is not None and pixel_mode not in PIXEL_MODES:
        raise UserFixableError(f"unknown --pixel-mode '{pixel_mode}' ({', '.join(PIXEL_MODES)})")
    if island_smooth:
        if pixel_mode == "majority":
            raise UserFixableError("--pixel-mode majority and --island-smooth are two different rules: "
                                   "--island-smooth N also counts the most frequent label of each pixel, then "
                                   "relabels isolated pixels from their neighbours. Give one of them")
        if pixel_mode == "blend":
            raise UserFixableError("--island-smooth works on one label per pixel: not with --pixel-mode blend")
        return "island-smooth"
    if pixel_mode == "blend" and top_only:
        raise UserFixableError("--top-only and --pixel-mode blend contradict each other: give one of them")
    if others_as_background:
        if pixel_mode in ("blend", "top"):
            raise UserFixableError("--others-as-background needs one owner per pixel: use it with --pixel-mode "
                                   "majority (the default with this option) or with --island-smooth N, not with "
                                   f"--pixel-mode {pixel_mode}")
        return "majority"
    return pixel_mode or ("top" if top_only else "blend")


def _highlight(lay, ctab, out_png, channels=None, colors=None, others=None, others_as_background=False):
    """The highlight of a factor map: (ks, hexes, others hex or None, legend rows). ks None = every label in its
    own colour. With --channels the legend lists the highlighted labels only. Wrong combinations exit 4."""
    if others and others_as_background:
        raise UserFixableError("--others COLOR and --others-as-background both say how the other labels are drawn: "
                               "give one of them")
    if not channels:
        if colors:
            raise UserFixableError("--colors HEX,.. needs --channels (recolour a layer with LAYER:TSV)")
        if others:
            raise UserFixableError("--others needs --channels")
        if others_as_background:
            raise UserFixableError("--others-as-background needs --channels")
        return None, None, None, _legend(out_png, lay.id, ctab["K"].tolist(), ctab["name"].tolist(),
                                         ctab["hex"].tolist())
    ks = [int(k) for k in channels]
    by_k = dict(zip(ctab["K"], ctab["hex"]))
    hexes = _color_list(colors, len(ks), [by_k.get(k, colmod.MISSING_HEX) for k in ks])
    oth = colmod.rgb_to_hex(*colmod.hex_to_rgb(others)) if others else None
    return ks, hexes, oth, _legend(out_png, lay.id, ks, [lay.names.get(k, str(k)) for k in ks], hexes)


def _export_chunks(tsv, decode_id, chunk=None):
    """(x, y, K1, P1) arrays of a punkst export TSV, `chunk` rows at a time (never the whole file in memory)."""
    hdr = [M.RENAME.get(h.lstrip("#"), h.lstrip("#")) for h in read_header(tsv)]
    want = ["x", "y", f"{decode_id}_K1", f"{decode_id}_P1"]
    missing = [c for c in want if c not in hdr]
    if missing:
        raise UserFixableError(f"{tsv}: no column(s) {missing} (has {hdr})")
    pos = [hdr.index(c) for c in want]
    for part in pd.read_csv(tsv, sep="\t", header=None, skiprows=1, usecols=pos, dtype="float64",
                            chunksize=chunk or rastmod.MAJORITY_CHUNK):
        yield tuple(part[i].to_numpy() for i in pos)


def _table_chunks(df, lay, chunk=None):
    """(x, y, K1, P1) arrays of a molecule table, `chunk` rows at a time. Hard labels (a cell cluster) carry no
    probability: each counts 1, as in the punkst input of the same table."""
    chunk = chunk or rastmod.MAJORITY_CHUNK
    for i in range(0, len(df), chunk):
        part = df.iloc[i:i + chunk]
        p = part[f"{lay.id}_P1"].to_numpy(dtype=float)
        yield (part["x"].to_numpy(dtype=float), part["y"].to_numpy(dtype=float), part[f"{lay.id}_K1"].to_numpy(),
               np.where(p > 0, p, 1.0) if lay.hard else p)


def _grow_colors(lay, ctab, ks, hexes, grow):
    """{K: hex} of the --grow labels: their --channels colour, else the layer's (or --colors / --groups) colour.
    Exit 4 for a label that is not drawn in a colour of its own."""
    by_k = dict(zip(ks, hexes)) if ks is not None else {int(k): h for k, h in zip(ctab["K"], ctab["hex"])}
    missing = [k for k in grow if k not in by_k]
    if missing:
        raise UserFixableError(
            f"--grow {','.join(map(str, missing))}: " + (
                "not in --channels; --grow enlarges labels that are drawn in their own colour, so list them in "
                "--channels too" if ks is not None else f"no such label in layer {lay.id}"))
    return {k: by_k[k] for k in grow}


def _grow_seeds(lay, mr, ctab, ks, hexes, grow, grow_min=1, grow_order=None):
    """The seeds of `draw factors --grow`, from the per-pixel counts of the majority raster: per label, the pixels
    with at least grow_min of its molecules (counted whichever label wins the pixel), its colour, its molecules
    in the frame and the draw order (grow_order, else the most frequent first and the rarest last, on top)."""
    cols = _grow_colors(lay, ctab, ks, hexes, grow)
    rows = []
    for i, (k, um) in enumerate(grow.items()):
        n = mr.counts(k)
        rows.append({"K": int(k), "name": lay.names.get(k, str(k)), "color": cols[k], "um": float(um),
                     "n_molecules": int(n.sum()), "seed": n >= int(grow_min), "_i": i})
    if grow_order:
        pos = {int(k): j for j, k in enumerate(grow_order)}
        rows.sort(key=lambda r: pos[r["K"]])
    else:
        rows.sort(key=lambda r: (-r["n_molecules"], r["_i"]))
    for r in rows:
        r.pop("_i")
    return {"labels": rows, "min_molecules": int(grow_min),
            "order": "as --grow-order" if grow_order else "the label with the most molecules in the frame first, "
                                                          "the rarest last (on top)"}


def _draw_factors_majority(ds, lay, frame, out_png, route, mroute, ctab, info, channels=None, colors=None,
                           others=None, others_as_background=False, refresh=False, saved=None, min_prob=None,
                           grow=None, grow_min=1, grow_order=None):
    """`draw factors --pixel-mode majority`: the per-pixel majority label (raster.MajorityRaster) of one layer,
    written as PNG. Inputs: the punkst export of the frame read in chunks (pmtiles Route, or a saved export with
    the layer's decode columns), or the molecule table (any other layer, --source table, and the fic Route, whose
    decode .bin is read through the molecule table). With --channels alone only the highlighted labels compete
    for a pixel (as punkst --channel-list, which drops the others first); with --others COLOR or
    --others-as-background every label competes and the pixels won by another label take COLOR / stay
    background."""
    t0 = time.time()
    ks, hexes, oth, info["legend"] = _highlight(lay, ctab, out_png, channels, colors, others, others_as_background)
    if grow:
        _grow_colors(lay, ctab, ks, hexes, grow)          # a label without a colour of its own: exit 4 now
    if min_prob is not None:
        log.info("--min-prob is not used with --pixel-mode majority (every labelled molecule counts once)")
    if route == "fic":
        log.info("%s: --pixel-mode majority reads the molecule table on the fic Route (not the decode .bin)", lay.id)
        route = "table"
    info.update(route=route, pixel_mode="majority", pixel_rule=PIXEL_RULES["majority"])
    if route in ("saved-export", "pmtiles"):
        if route == "saved-export":
            tsv = str(M.saved_files(saved)[0])
        else:
            pre = _genes_export(ds, frame, refresh=refresh, decode_ids=[lay.decode_id])
            if pre is None:
                return None
            tsv = f"{pre}.tsv"
        info["input"] = tsv
        chunks = None if tools.is_dry_run() else _export_chunks(tsv, lay.decode_id)
    else:
        df = _layer_table(ds, lay, frame, refresh=refresh, route=mroute, saved=saved)
        info["input"] = str(M.saved_files(saved)[0]) if saved is not None else f"molecule table ({mroute} Route)"
        chunks = None if tools.is_dry_run() else _table_chunks(df, lay)
    if tools.is_dry_run():
        return info
    compete_all = ks is None or bool(oth) or others_as_background
    mr = rastmod.MajorityRaster(frame.xmin, frame.ymin, frame.scale, frame.width, frame.height)
    for x, y, k, p in chunks:
        if not compete_all:                   # --channels alone: the other labels are dropped before the count
            k = np.where(np.isin(k, ks), k, -1)
        mr.add(x, y, k, p)
    lab, stats = mr.labels()
    on = lab >= 0
    kmax = max([int(lab.max()) if on.any() else 0, 0] + [int(k) for k in ctab["K"]] + list(ks or []))
    lut = _lut(ctab, kmax)
    if ks is not None:
        lut[:] = colmod.hex_to_rgb(oth) if oth else (0, 0, 0)
        for k, h in zip(ks, hexes):
            lut[k] = colmod.hex_to_rgb(h)
        won = on & np.isin(lab, ks)
        info.update(n_pixels_highlighted=int(won.sum()), n_pixels_others=int((on & ~won).sum()),
                    competition="every label competes for a pixel; pixels won by a label outside --channels are "
                                + (f"drawn in {oth}" if oth else "background (black)") if compete_all else
                                "only the --channels labels compete for a pixel (the other labels are dropped "
                                "first)")
        if oth:
            info["others"] = oth
        if others_as_background:
            info["others_as_background"] = True
    img = np.zeros((frame.height, frame.width, 3), dtype=np.uint8)
    img[on] = lut[lab[on]]
    Image.fromarray(img, "RGB").save(out_png, compress_level=rastmod.PNG_COMPRESS)
    info.update(stats, n_molecules_read=int(mr.n_seen), n_labeled=int(mr.n_counted), tool_size=list(frame.size),
                raster_s=round(time.time() - t0, 2))
    info["sidecar"] = {"pixel_mode": "majority", **({"others_as_background": True} if others_as_background else {}),
                       **({"others": oth} if oth else {})}
    if grow:
        info["_grow"] = _grow_seeds(lay, mr, ctab, ks, hexes, grow, grow_min, grow_order)
    log.info("%s: per-pixel majority of %d labelled molecules in the frame (%d read): %d pixels, %d with more than "
             "one label, %d ties in the count (%.1f s)", lay.id, mr.n_counted, mr.n_seen, stats["n_pixels_labeled"],
             stats["n_pixels_mixed"], stats["n_pixels_tied"], info["raster_s"])
    return info


def draw_factors(ds, layer, frame, out_png, top_only=False, channels=None, colors=None,
                 island_smooth=0, fill_empty_islands=False, min_prob=None, source="auto", refresh=False,
                 color_table=None, others=None, saved=None, pixel_mode=None, others_as_background=False,
                 grow=None, grow_min=1, grow_order=None):
    """One layer's factor map over the frame: punkst draw-pixel-factors, or (pixel mode 'majority') the per-pixel
    majority label counted here. channels: list of K to show (others black) with
    `colors` (default: the layer's colours). others: with channels, draw every other label in this colour
    instead of black, so unlabelled (missing) pixels stay distinguishable (black). color_table: a K/hex table
    that recolours the layer (labels it lacks keep their colour). Returns an info dict (+ 'legend' rows), or
    None in dry-run when the input is not cached. saved: a saved molecule table (--molecules): a punkst export
    with the layer's decode columns and an index is read by punkst as on the pmtiles Route (same pixels); any
    other saved table goes through the molecule-table input.
    pixel_mode / top_only / island_smooth / others_as_background: see pixel_mode_for and PIXEL_RULES. In the
    punkst modes --channels alone drops the other labels before anything is drawn, and --others COLOR gives them
    a colour that is AVERAGED with the highlighted colours in a mixed pixel; one owner per pixel exists only in
    the modes 'majority' and 'island-smooth'.
    grow {K: UM} / grow_min / grow_order (--grow, mode 'majority' only): the seeds of the labels to enlarge,
    returned under info['_grow'] for _run to paint (paint_grow)."""
    lay = layer if isinstance(layer, laymod.Layer) else laymod.resolve(ds, layer)
    mode = pixel_mode_for(pixel_mode, top_only, island_smooth, others_as_background)
    if grow and mode != "majority":
        raise UserFixableError(
            f"--grow needs the molecules of each label per pixel, which cartoagent counts itself only with "
            f"--pixel-mode majority (this map is drawn by punkst with the rule '{mode}'): add --pixel-mode majority")
    if saved is not None:
        route, mroute = _saved_factor_route(saved, lay)
    else:
        route, mroute = factor_route(ds, lay, source)
    ctab = _apply_override(lay.colors, color_table, lay.id)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    info = {"path": str(out_png), "kind": "factors", "layer": lay.id, "route": route, "molecule_route": mroute,
            "pixel_mode": mode, "pixel_rule": PIXEL_RULES[mode]}
    if mode == "majority":
        return _draw_factors_majority(ds, lay, frame, out_png, route, mroute, ctab, info, channels=channels,
                                      colors=colors, others=others, others_as_background=others_as_background,
                                      refresh=refresh, saved=saved, min_prob=min_prob, grow=grow,
                                      grow_min=grow_min, grow_order=grow_order)
    ks, hexes, oth, legend = _highlight(lay, ctab, out_png, channels, colors, others, others_as_background)
    info["sidecar"] = {"pixel_mode": mode}
    if others_as_background:        # island-smooth: every label competes in punkst, the others are painted black
        oth = "#000000"
        info["others_as_background"] = True
        info["sidecar"]["others_as_background"] = True
    with tempfile.TemporaryDirectory(prefix="cartoagent-draw-") as td:
        cmd = ["punkst", "draw-pixel-factors"]
        if route == "saved-export":
            tsv, _ = M.saved_files(saved)
            pre = str(tsv)[:-4]
            cmd += ["--in", pre, "--filter", "--result-set", _result_set(pre, lay.decode_id),
                    "--suppress-kp-warnings"]
            info["input"] = str(tsv)
        elif route == "fic":
            pre = ds.pixel_decode(lay.model)      # recorded for provenance_record
            idx = ficmod.index_info(pre)
            if idx["three_d"]:
                raise UserFixableError(f"{pre}.bin is a 3D decode; draw factors reads 2D decodes only")
            cmd += ["--in", pre, "--binary", "--filter"]
            info["input"] = f"{pre}.bin"
            info["decode_records"] = "molecules" if idx["single_molecule"] else "pixels"
        elif route == "pmtiles" and lay.n_labels and tools.punkst_supports("draw-pixel-factors", "--pmtiles"):
            ref = ds.genes_pmtiles()
            if not ref:
                raise UserFixableError(f"{ds.name}/{ds.sample}: no genes_all.pmtiles")
            cmd += ["--pmtiles", M.punkst_src(ref), "--pmtiles-factor-prefix", lay.decode_id,
                    "--K", int(lay.n_labels), "--pmtiles-unit-count"]
            info["input"] = str(ref)
        elif route == "pmtiles":
            pre = _genes_export(ds, frame, refresh=refresh, decode_ids=[lay.decode_id])
            if pre is None:
                return None
            cmd += ["--in", pre, "--filter", "--result-set", _result_set(pre, lay.decode_id),
                    "--suppress-kp-warnings"]
            info["input"] = f"{pre}.tsv"
        else:
            tsv = Path(td) / f"{M.safe_name(lay.id)}.kp.tsv"
            info["n_labeled"] = _write_kp_table(ds, lay, frame, tsv, refresh, route=mroute, saved=saved)
            cmd += ["--in-data", tsv, "--suppress-kp-warnings"]
            info["input"] = str(M.saved_files(saved)[0]) if saved is not None else f"molecule table ({mroute} Route)"
        info["legend"] = legend
        if ks is not None:
            if oth:
                # full colour table: the channels in their colours, every other label in `others`
                sel = dict(zip(ks, hexes))
                full = colmod.make_table(ctab["K"].astype(int).tolist(),
                                         [sel.get(int(k), oth) for k in ctab["K"]], ctab["name"].tolist())
                cmd += ["--in-color", colmod.write_punkst_color_table(full, Path(td) / "colors.tsv")]
                if not others_as_background:
                    info["others"] = oth
            else:
                cmd += ["--channel-list"] + ks + ["--color-list"] + [h.lstrip("#") for h in hexes]
        else:
            cpath = colmod.write_punkst_color_table(ctab, Path(td) / "colors.tsv")
            cmd += ["--in-color", cpath]
        if island_smooth and not top_only:
            log.info("--island-smooth implies --top-only")
        if mode in ("top", "island-smooth"):
            cmd.append("--top-only")
        if island_smooth:
            cmd += ["--island-smooth", int(island_smooth)] + (["--fill-empty-islands"] if fill_empty_islands else [])
        if min_prob is not None:
            cmd += ["--min-prob", min_prob]
        cmd += frame.punkst_args() + ["--out", out_png]
        tools.run(cmd)
    if tools.is_dry_run():
        return info
    info["tool_size"] = list(fit_image(out_png, frame))
    return info


# ---------------------------------------------------------------- genes

def _fic_genes(ds):
    """Genes of the Run directory's tiled molecules (`<s>.tiled.features.tsv`, gene and count, no header), or None
    when the file is missing."""
    p = ds.fic.features() if getattr(ds, "fic", None) is not None else None
    if p is None:
        return None
    t = pd.read_csv(p, sep="\t", header=None, usecols=[0], dtype=str, comment="#")
    return set(t[0].astype(str))


def check_genes(ds, genes, route="pmtiles"):
    """Unknown genes exit 4 with suggestions: on the pmtiles Route against the Catalog's gene bins
    (Dataset.gene_bins), on the fic Route against the run's `<s>.tiled.features.tsv` (a Run directory need not
    publish gene bins; miniagent checked gene bins on every route). No check when the fic list is missing."""
    if route != "fic":
        ds.gene_bins(genes)
        return
    known = _fic_genes(ds)
    if known is None:
        log.info("no %s.tiled.features.tsv: genes not checked", ds.fic_sample)
        return
    bad = [g for g in genes if g not in known]
    if bad:
        hints = {g: difflib.get_close_matches(g, sorted(known), n=3) for g in bad}
        raise UserFixableError("unknown gene(s): not in the Run directory's molecule file (<s>.tiled.features.tsv): "
                               + "; ".join(
            g + (f" (did you mean {', '.join(h)}?)" if h else "") for g, h in hints.items()))


def draw_genes(ds, genes, frame, out_png, colors=None, density_background=False, background_max=None,
               density_quantile=None, refresh=False, source="auto", saved=None):
    """punkst draw-pixel-features for selected genes (+ optional grey density background) on the genes PMTiles
    export of the frame (pmtiles Route), or on the Run directory's tiled molecules `<s>.tiled` (fic Route, read in
    place with its index). Ported from miniagent commands/draw.py draw_genes (route 'tiled' -> fic)."""
    genes = _gene_list(genes)
    if not genes:
        raise UserFixableError("no genes given (--genes G1,G2)")
    if saved is not None:
        route = M.SAVED_ROUTE
        stsv, sidx = M.saved_files(saved)
        if sidx is None:
            raise UserFixableError(f"--molecules {stsv}: draw genes needs a punkst export with its index "
                                   f"({str(stsv)[:-4]}.index)")
    else:
        route = M.choose_source(ds, [], source)
        check_genes(ds, genes, route)          # unknown gene -> UserFixableError with suggestions
    hexes = _color_list(colors, len(genes), colmod.palette(len(genes)))
    if route == "pmtiles" and tools.punkst_supports("draw-pixel-features", "--pmtiles"):
        # A gene bin can cover all requested genes but only genes_all can supply the full density.
        bins = ds.genes_pmtiles(genes) if frame.whole and not density_background else None
        ref = next(iter(bins)) if bins and len(bins) == 1 else ds.genes_pmtiles()
        if not ref:
            raise UserFixableError(f"{ds.name}/{ds.sample}: no genes_all.pmtiles")
        input_args = ["--pmtiles", M.punkst_src(ref)]
        tsv, idx = str(ref), None
    else:
        if saved is not None:
            pre = str(stsv)[:-4]
        elif route == "fic":
            pre = ds.tiled_prefix()            # recorded for provenance_record
        else:
            pre = _genes_export(ds, frame, genes=genes, refresh=refresh)
            if pre is None:
                return None
        tsv, idx = f"{pre}.tsv", f"{pre}.index"
        ix, iy, ig, ic = 0, 1, 2, 3            # dry-run; punkst's tiled column order (x y feature count)
        if Path(tsv).exists():
            try:
                ix, iy, ig, ic = _cols(tsv, ["x", "y", "gene", "count"])
            except UserFixableError:
                if route not in ("fic", M.SAVED_ROUTE):
                    raise
                log.info("%s has no x/y/gene/count header: columns 0-3 (punkst tiled order)", tsv)
        input_args = ["--in-tsv", tsv, "--in-index", idx, "--icol-x", ix, "--icol-y", iy,
                      "--icol-feature", ig, "--icol-val", ic]
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["punkst", "draw-pixel-features", *input_args, "--feature-list"] + genes + \
          ["--color-list"] + [h.lstrip("#") for h in hexes]
    if density_background:
        cmd.append("--density-background")
        if background_max is not None:
            cmd += ["--background-max", background_max]
        if density_quantile is not None:
            cmd += ["--density-adjust-quantile", density_quantile]
    cmd += frame.punkst_args() + ["--threads", tools.threads(), "--out", out_png]
    tools.run(cmd)
    info = {"path": str(out_png), "kind": "genes", "genes": genes, "route": route, "molecule_route": route,
            "input": tsv,
            "legend": _legend(out_png, "genes", list(range(len(genes))), genes, hexes)}
    if not tools.is_dry_run():
        info["tool_size"] = list(fit_image(out_png, frame))
    return info


# ---------------------------------------------------------------- cells

def _spatula_cmap(ctab, path, unlabeled=UNLABELED):
    """spatula draw-polygons cmap (Name R G B, 0-1). (v+0.5)/255 survives spatula's truncation."""
    rows = [(int(r.K), r.r, r.g, r.b) for r in ctab.itertuples(index=False)]
    if unlabeled:
        rows.append((-1, *_rgb(unlabeled)))
    with open(path, "w") as fh:
        fh.write("Name\tR\tG\tB\n")
        for k, r, g, b in rows:
            fh.write(f"{k}\t{(r + 0.5) / 255:.6f}\t{(g + 0.5) / 255:.6f}\t{(b + 0.5) / 255:.6f}\n")
    return path


def write_ndjson(polys, path, attr="topK"):
    """NDJSON Features (single-ring Polygon, string `attr`) for spatula draw-polygons.
    polys: iterable of (label, [[x, y], ..])."""
    n = 0
    with open(path, "w") as fh:
        for lab, ring in polys:
            ring = list(ring)
            if len(ring) < 3:
                continue
            if ring[0] != ring[-1]:
                ring = ring + [ring[0]]
            fh.write(json.dumps({"type": "Feature", "properties": {attr: str(lab)},
                                 "geometry": {"type": "Polygon", "coordinates": [ring]}}) + "\n")
            n += 1
    return n


def draw_polygons(polys, frame, out_png, ctab, opacity=1.0, unlabeled=UNLABELED):
    """spatula draw-polygons onto the frame grid (pixel centres sampled); returns #polygons."""
    with tempfile.TemporaryDirectory(prefix="cartoagent-draw-") as td:
        nd = Path(td) / "polys.ndjson"
        n = write_ndjson(polys, nd)
        cmap = _spatula_cmap(ctab, Path(td) / "cmap.tsv", unlabeled)
        h = frame.scale / 2   # CImg fills pixels whose integer centre is inside: shift by half a pixel
        ullr = ",".join(_num(v + h) for v in frame.bounds)
        tools.run(["spatula", "draw-polygons", "--boundary", nd, "--ullr", ullr, "--cmap", cmap,
                   "--clust-attr", "topK", "--scale", f"{frame.scale:g}", "--opacity", opacity, "--out", out_png])
    if not tools.is_dry_run():
        fit_image(out_png, frame)
    return n


def add_edges(png, polys, frame, color="#000000", width=1, label_colors=None):
    """Outline polygons [(label, ring)] on a frame image. color 'fill': each polygon in its own label colour
    from `label_colors` {K: hex} (full strength, so a translucent fill keeps crisp boundaries); labels missing
    from it are not outlined."""
    im = Image.open(png).convert("RGB")
    d = ImageDraw.Draw(im)
    fixed = None if color == "fill" else _rgb(color)
    for k, ring in polys:
        c = fixed
        if c is None:
            h = (label_colors or {}).get(int(k))
            if not h or h == "none":
                continue
            c = _rgb(h)
        x, y = frame.to_px(*np.asarray(ring, dtype=float).T)
        pts = list(zip(x.tolist(), y.tolist()))
        d.line(pts + pts[:1], fill=c, width=int(width))
    im.save(png)


def _layer_names(lay):
    names = {int(k): v for k, v in (lay.names or {}).items()}
    n = lay.n_labels or (max(names) + 1 if names else 0)
    return {k: names.get(k, str(k)) for k in range(n)}


def group_colors(groups, lay, background=grpmod.DRAW_BACKGROUND_HEX):
    """(K/hex colour table of a layer by group, legend rows per group) for `--groups`."""
    bg = None if str(background).lower() == "table" else background
    return grpmod.draw_color_table(groups, lay.id, _layer_names(lay), background_hex=bg)


def group_legend_extra(groups, lay, legend_rows):
    """Add `members` (the layer's own K in each group, 'K,K'; empty for background groups) and `background` to
    group legend rows, so `plot panel --label-mode members:name` can read them from the legend TSV."""
    mem = grpmod.members_by_group(groups, lay.id, _layer_names(lay))
    for r in legend_rows:
        g = r["name"]
        if g == "unlabeled" and int(r["K"]) < 0:
            continue
        r["members"] = ",".join(map(str, mem.get(g, [])))
        r["background"] = g != grpmod.UNGROUPED and groups.is_background(g)
    return legend_rows


def draw_cells(ds, frame, out_png, cell_model=None, opacity=1.0, edges=None, unlabeled=UNLABELED, refresh=False,
               color_table=None, groups=None, group_background=grpmod.DRAW_BACKGROUND_HEX, edge_width_um=None,
               grow_um=0.0):
    """Cell boundaries coloured by cluster: load_boundaries (pmpoint export-polygon, merged by cell_id) ->
    spatula draw-polygons. edges: outline colour or None; edge_width_um: outline width in µm (rounded to whole
    pixels, at least 1; default 1 pixel). groups: a groups.Groups; each cluster takes its group's colour, the
    legend lists groups. grow_um: grow each polygon by this many µm before drawing (display only; closes
    hairline gaps between cells that share edges)."""
    bnd = M.load_boundaries(ds, bbox=None if frame.whole else frame.bounds, cell_model=cell_model,
                            refresh=refresh)
    cid = bnd.attrs.get("cell_model") or ds.cell_entry(cell_model)["id"]
    group_legend = None
    if groups is not None:
        ctab, group_legend = group_colors(groups, laymod.resolve(ds, f"{cid}-cell"), group_background)
    else:
        ctab = _apply_override(ds.colors(f"{cid}-cell"), color_table, f"{cid}-cell")
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    polys = [(int(k), json.loads(v)) for k, v in zip(bnd["K"], bnd["vertices"])] if len(bnd) else []
    if grow_um and polys:
        import shapely
        grown = shapely.buffer(M.rings_to_polygons([r for _, r in polys]), grow_um, join_style="mitre")
        polys = [(k, [[round(a, 3), round(b, 3)] for a, b in g.exterior.coords])
                 for (k, _), g in zip(polys, grown) if g.geom_type == "Polygon"]
    n = draw_polygons(polys, frame, out_png, ctab, opacity, unlabeled)
    n_unl = sum(1 for k, _ in polys if k < 0)
    if edges and not tools.is_dry_run():
        fills = {int(k): h for k, h in zip(ctab["K"], ctab["hex"])}
        if unlabeled:
            fills[-1] = unlabeled
        width = 1 if not edge_width_um else max(1, int(round(edge_width_um / frame.scale)))
        add_edges(out_png, polys, frame, edges, width=width, label_colors=fills)
    log.info("%s %s: %d polygons drawn (%d unlabelled%s)", cid, "squares" if bnd.attrs.get("family") == "square"
             else "cells", n, n_unl, "" if unlabeled else ", hidden")
    if group_legend is not None:
        leg = _legend(out_png, f"{cid}-cell", [k for k, _, _ in group_legend], [g for _, g, _ in group_legend],
                      [h for _, _, h in group_legend])
        leg = group_legend_extra(groups, laymod.resolve(ds, f"{cid}-cell"), leg)
    else:
        leg = _legend(out_png, f"{cid}-cell", ctab["K"].tolist(), ctab["name"].tolist(), ctab["hex"].tolist())
    if unlabeled and n_unl:
        leg += _legend(out_png, f"{cid}-cell", [-1], ["unlabeled"], [unlabeled])
    return {"path": str(out_png), "kind": "cells", "layer": f"{cid}-cell", "route": "pmpoint+spatula",
            "input": bnd.attrs.get("source"), "n_cells": n, "n_unlabeled": n_unl, "grow_um": grow_um or 0.0,
            "legend": leg}


# ---------------------------------------------------------------- hexagons

def hex_side(model):
    """Hexagon side (= circumradius, µm) from a 't<D>-' model id: D is the flat-to-flat width."""
    m = re.match(r"t(\d+(?:\.\d+)?)-", canonical_model_id(model) or "")
    return float(m.group(1)) / math.sqrt(3) if m else None


def hex_model(ds):
    """The model to draw hexagons of: --model, else the only model with a hex PMTiles (AmbiguousError when
    several have one)."""
    if ds.model is not None:
        return ds.entry(ds.model)["id"]
    cands = [m["id"] for m in ds.models() if ds.hex_pmtiles(m["id"]) is not None]
    if len(cands) == 1:
        return cands[0]
    if not cands:
        raise UserFixableError(f"{ds.name}/{ds.sample}: no model has a hexagon PMTiles")
    raise AmbiguousError(f"{ds.name}: several models with hexagons ({', '.join(cands)}); pass --model",
                         choices=cands)


def draw_hex(ds, frame, out_png, model=None, top_only=True, radius=None, refresh=False, color_table=None,
             source="auto"):
    """Hexagon factor map: load_hexes over the frame (+ radius margin; `source` picks its Route) -> punkst
    draw-lowres-factors."""
    mid = canonical_model_id(model) if model else hex_model(ds)
    side = hex_side(mid)
    radius = float(radius) if radius else (round(side * 1.01, 3) if side else None)
    if radius is None:
        raise UserFixableError(f"cannot infer the hexagon size of '{mid}'; pass --radius (um)")
    lay = laymod.resolve(ds, mid)
    ctab = _apply_override(lay.colors, color_table, mid)
    n = ds.n_factors(mid)
    b = frame.bounds
    hx = M.load_hexes(ds, model=mid, bbox=None if frame.whole else
                      (b[0] - radius, b[1] - radius, b[2] + radius, b[3] + radius), refresh=refresh, source=source)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    hroute = hx.attrs.get("route") or "pmtiles"
    info = {"path": str(out_png), "kind": "hex", "layer": mid, "molecule_route": hroute,
            "route": ("fic results.tsv.gz" if hroute == "fic" else "pmpoint export-polygon") + " + punkst "
            "draw-lowres-factors", "input": hx.attrs.get("source") or str(ds.hex_pmtiles(mid)),
            "radius": radius, "n_hexagons": int(len(hx)),
            "legend": _legend(out_png, f"{mid}-hex", ctab["K"].tolist(), ctab["name"].tolist(), ctab["hex"].tolist())}
    with tempfile.TemporaryDirectory(prefix="cartoagent-draw-") as td:
        tsv = Path(td) / "hex.tsv"
        ks = list(range(n))
        cols = ["x", "y", "topK", "topP"] + ks
        t = hx[cols].copy() if len(hx) else pd.DataFrame(columns=cols)
        t.columns = ["#x", "y", "topK", "topP"] + [str(k) for k in ks]
        t.to_csv(tsv, sep="\t", index=False, float_format="%.5g")
        cpath = colmod.write_punkst_color_table(ctab, Path(td) / "colors.tsv")
        # draw-lowres samples pixel corners xmin + i*scale: shift by half a pixel to sample centres
        cmd = ["punkst", "draw-lowres-factors", "--in-tsv", tsv, "--icol-x", 0, "--icol-y", 1, "--offset", 4,
               "--K", n, "--in-color", cpath, "--radius", radius] + (["--top-only"] if top_only else [])
        tools.run(cmd + frame.punkst_args(shift=frame.scale / 2) + ["--out", out_png])
    if not tools.is_dry_run():
        info["tool_size"] = list(fit_image(out_png, frame))
    return info


# ---------------------------------------------------------------- hexagon heat (one factor's posterior)
# Ported from carto-ops-custom scripts/ms_overview.py (HEAT_STOPS, heat_rgb, heat_vmax; Visium HD single-factor
# views). The ramp and the vmax rule are display conventions, not values tuned on a Dataset.

HEAT_STOPS = [(0.0, "#2a2a2a"), (0.15, "#3b0f70"), (0.4, "#8c2981"), (0.7, "#de4968"), (1.0, "#fcfdbf")]
HEAT_QUANTILE = 0.99       # vmax auto: the largest per-Sample 99th percentile of the posterior ...
HEAT_STEP = 0.05           # ... rounded up to a multiple of 0.05 (at least 0.05)
HEAT_NOT_CARTOSCOPE = ("CartoScope's own hexagon heatmap fades every hexagon whose top factor is another one; "
                       "this map does not: every hexagon is opaque and coloured by its posterior for this factor "
                       "alone, so a weak but widespread program stays visible.")


def heat_rgb(v, vmax):
    """Posterior values (array) -> RGB rows (float 0-255) on HEAT_STOPS scaled to vmax: 0 (and below) = the first
    stop (dark tissue grey), >= vmax = the last stop (brightest); linear between stops."""
    xs = [t for t, _ in HEAT_STOPS]
    cs = np.array([colmod.hex_to_rgb(c) for _, c in HEAT_STOPS], float)
    t = np.clip(np.asarray(v, float) / float(vmax), 0, 1)
    return np.stack([np.interp(t, xs, cs[:, j]) for j in range(3)], -1)


def heat_vmax(values, q=HEAT_QUANTILE, step=HEAT_STEP):
    """Shared top of the ramp: the largest per-Sample q-quantile of the posterior, rounded up to `step` (at least
    `step`), so the strongest Sample saturates only in its top 1% and weaker Samples stay visible on one scale.
    values: {sample: array of posteriors}. Returns (vmax, {sample: quantile or None})."""
    qs = {s: (float(np.quantile(np.asarray(v, float), q)) if len(v) else None) for s, v in values.items()}
    top = max([v for v in qs.values() if v is not None], default=0.0)
    return round(max(step, math.ceil(top / step - 1e-9) * step), 2), qs


def _hex_radius(mid, radius=None):
    side = hex_side(mid)
    radius = float(radius) if radius else (round(side * 1.01, 3) if side else None)
    if radius is None:
        raise UserFixableError(f"cannot infer the hexagon size of '{mid}'; pass --radius (um)")
    return radius


def _hexes_in(ds, mid, frame, radius, refresh=False, source="auto"):
    """load_hexes over the frame plus a radius margin (the whole Sample for a whole frame)."""
    b = frame.bounds
    return M.load_hexes(ds, model=mid, bbox=None if frame.whole else
                        (b[0] - radius, b[1] - radius, b[2] + radius, b[3] + radius), refresh=refresh,
                        source=source)


def heat_values(ds, frame, k, model=None, radius=None, refresh=False, source="auto"):
    """Posterior of factor k of the hexagons whose centre lies in the frame (what heat_vmax pools per Sample)."""
    mid = canonical_model_id(model) if model else hex_model(ds)
    hx = _hexes_in(ds, mid, frame, _hex_radius(mid, radius), refresh, source)
    if tools.is_dry_run() or not len(hx):
        return np.zeros(0)
    x, y = hx["x"].to_numpy(float), hx["y"].to_numpy(float)
    inside = (x >= frame.xmin) & (x < frame.xmax) & (y >= frame.ymin) & (y < frame.ymax)
    return np.nan_to_num(hx[k].to_numpy(float)[inside])


def draw_hex_heat(ds, frame, out_png, k, vmax, model=None, radius=None, refresh=False, background="#000000",
                  source="auto"):
    """One factor's hexagon posterior on the HEAT_STOPS ramp (0 .. vmax), every hexagon opaque: each pixel whose
    centre lies within `radius` of a hexagon centre takes the colour of the nearest hexagon's posterior for K;
    other pixels are `background`. No external tool (numpy + a k-d tree): the colour is continuous, which punkst
    draw-lowres-factors (one colour per factor) cannot show."""
    from scipy.spatial import cKDTree
    mid = canonical_model_id(model) if model else hex_model(ds)
    radius = _hex_radius(mid, radius)
    lay = laymod.resolve(ds, mid)
    n = ds.n_factors(mid)
    k = int(k)
    if not 0 <= k < n:
        raise UserFixableError(f"--heat {k}: '{mid}' has factors 0..{n - 1}")
    hx = _hexes_in(ds, mid, frame, radius, refresh, source)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    name = lay.names.get(k, str(k)) if lay.names else str(k)
    hroute = hx.attrs.get("route") or "pmtiles"
    info = {"path": str(out_png), "kind": "hex-heat", "layer": mid, "factor": k, "factor_name": name,
            "molecule_route": hroute,
            "route": ("fic results.tsv.gz" if hroute == "fic" else "pmpoint export-polygon")
            + " + numpy (nearest hexagon centre within --radius)",
            "input": hx.attrs.get("source") or str(ds.hex_pmtiles(mid)), "radius": radius,
            "n_hexagons": int(len(hx)), "vmax": float(vmax),
            "ramp": [[round(t * float(vmax), 5), c] for t, c in HEAT_STOPS],
            "legend": _legend(out_png, f"{mid}-hex", [k], [f"{name}: posterior 0 to {float(vmax):g}"],
                              [HEAT_STOPS[-1][1]])}
    if tools.is_dry_run():
        return info
    bg = np.array(colmod.hex_to_rgb(background), dtype=np.uint8)
    img = np.empty((frame.height, frame.width, 3), dtype=np.uint8)
    img[:] = bg
    if len(hx):
        cols = np.rint(heat_rgb(np.nan_to_num(hx[k].to_numpy(float)), vmax)).astype(np.uint8)
        tree = cKDTree(np.c_[hx["x"].to_numpy(float), hx["y"].to_numpy(float)])
        for r0 in range(0, frame.height, 512):          # in blocks of rows: bounded memory on whole Samples
            r1 = min(frame.height, r0 + 512)
            yy, xx = np.meshgrid(frame.ymin + (np.arange(r0, r1) + 0.5) * frame.scale,
                                 frame.xmin + (np.arange(frame.width) + 0.5) * frame.scale, indexing="ij")
            d, idx = tree.query(np.c_[xx.ravel(), yy.ravel()], distance_upper_bound=radius)
            hit = np.isfinite(d)
            block = img[r0:r1].reshape(-1, 3)
            block[hit] = cols[idx[hit]]
            img[r0:r1] = block.reshape(r1 - r0, frame.width, 3)
        info["n_pixels_hex"] = int((img != bg).any(axis=2).sum())
    Image.fromarray(img, "RGB").save(out_png, compress_level=rastmod.PNG_COMPRESS)
    info["sidecar"] = {"factor": k, "vmax": float(vmax), "ramp": info["ramp"]}
    return info


def heat_colorbar(path, vmax, label, font_size=6.5):
    """A stand-alone colour bar of the heat ramp (0 .. vmax) as PNG (300 dpi), for the panel or the caption."""
    from matplotlib.colors import LinearSegmentedColormap
    from cartoagent import plotting as P
    P.style(font_size)
    cmap = LinearSegmentedColormap.from_list("heat", [(t, c) for t, c in HEAT_STOPS])
    fig = P.figure(45, 11)
    ax = P.add_axes_mm(fig, 2, 6, 41, 2.6)
    ax.imshow(np.linspace(0, 1, 256)[None, :], aspect="auto", cmap=cmap, extent=(0, float(vmax), 0, 1))
    ax.set_yticks([])
    ax.set_xticks([0, float(vmax) / 2, float(vmax)])
    ax.set_xticklabels(["0", f"{float(vmax) / 2:g}", f"≥ {float(vmax):g}"])
    ax.set_title(label, loc="left", pad=2)
    P.save_figure(fig, str(path)[:-len(".png")], formats=("png",))
    return str(path)


def heat_caption(mid, k, name, vmax, quantiles, auto, n_samples):
    """Caption text of a heat map: what the colour shows, the vmax rule and the CartoScope difference."""
    q = ", ".join(f"{s} {v:.3f}" for s, v in quantiles.items() if v is not None)
    rule = (f"{float(vmax):g} = the largest per-Sample {HEAT_QUANTILE * 100:g}th percentile of the drawn hexagons' "
            f"posterior ({q or 'no hexagons'}), rounded up to {HEAT_STEP:g}"
            + (", shared by every Sample" if n_samples > 1 else "")) if auto else f"{float(vmax):g} (set with --vmax)"
    return (f"Hexagon posterior of factor {k} ({name}) of model {mid}: each hexagon coloured from dark grey "
            f"(posterior 0) to pale yellow (posterior at or above {float(vmax):g}); black = no hexagon. Top of the "
            f"ramp: {rule}. {HEAT_NOT_CARTOSCOPE} Factor names come from the Catalog and stay draft until "
            "approved.\n")


# ---------------------------------------------------------------- --rigid: the moving Sample in the fixed frame

def rigid_frames(ds, rigid, rois=None, bbox=None, pad=0.0, scale=None, base=None):
    """Frames for `draw --rigid`: [(tag, fixed Frame, moving Frame, [Roi])]. The fixed Frame is the image the
    draw ends with (--bbox / each ROI's bounds + pad, in the FIXED Sample's µm; else the moving Sample's extent
    mapped into the fixed frame); the moving Frame (same µm/px) covers it in the moving Sample's µm and is what
    the tools draw. ROIs are in fixed-frame µm."""
    from cartoagent import align as A
    r, _ = A.load_rigid(rigid)
    rs = []
    for x in rois or []:
        rs += [x] if isinstance(x, roimod.Roi) else roimod.load_rois(x)
    if base is None and scale is None:
        base, _ = density_scale(ds)
    base = DEFAULT_SCALE if base is None else base
    whole = False
    if bbox is not None:
        targets = [(None, box_frame(bbox, scale, pad, base=base), rs)]
    elif rs:
        targets = [(M.safe_name(x.name), make_frame(roimod.bounds(x), scale, pad, base=base), [x]) for x in rs]
        targets = [(None if len(targets) == 1 else t, f, x) for t, f, x in targets]
    else:
        x0, y0, x1, y1 = ds.bbox()
        xs, ys = r.apply([x0, x1, x0, x1], [y0, y0, y1, y1])
        targets = [(None, make_frame((xs.min(), ys.min(), xs.max(), ys.max()), scale, pad, base=base), [])]
        whole = True
    out = []
    for tag, fx, x in targets:
        mb = A.moving_bounds(r, fx.bounds, pad=2 * fx.scale)
        out.append((tag, fx, make_frame(mb, fx.scale, whole=whole), x))
    return out


def rigid_to_fixed(png, mframe, frame, rigid, fill=None, fill_dim=0.5):
    """Turn a raw image of the moving Frame into a raw image of the fixed Frame: orient it with
    align.rigid_to_orient (mirror and clockwise angle of the Rigid, so its pixel axes run along the fixed µm
    axes), then crop it at the pixel of the fixed Frame's (xmin, ymin) corner (rigid.invert, then the oriented
    image's µm -> pixel map) to the fixed Frame's size. Translation is rounded to whole pixels (residual
    recorded); a rigid scale other than 1 is not applied. fill: --fill-empty radius, applied on the moving image
    before a 90-degree orientation, or after a free rotation (drawn pixels moved, not resampled). Rewrites the
    PNG; returns a provenance dict."""
    from cartoagent import align as A
    r, _ = A.load_rigid(rigid)
    spec = A.rigid_to_orient(r)
    o = orientmod.Orient.parse(spec["orient"], spec["rotate_deg"])
    place = o.place(mframe.xmin, mframe.ymin, mframe.scale, mframe.width, mframe.height)
    rec = {"rigid": r.to_dict(), "draw_args": spec, "moving_frame": mframe.describe(), "orient": place.describe()}
    if fill:
        if not place.identity and not o.exact:
            inside = place.scatter_png(png)
            rec["fill"] = fill_empty(png, fill, fill_dim, inside=inside,
                                     applied="after the rigid's free rotation (drawn pixels re-projected), "
                                             "before the crop to the fixed frame")
        else:
            rec["fill"] = fill_empty(png, fill, fill_dim, applied="before the rigid's orientation")
            place.apply_png(png)
    elif not place.identity:
        place.apply_png(png)
    mx, my = r.invert(frame.xmin, frame.ymin)
    u0, v0 = (float(v) for v in place.to_px(mx, my))
    c0, r0 = int(round(u0)), int(round(v0))
    im = Image.open(png)
    canvas = Image.new(im.mode, frame.size, (0, 0, 0, 255) if im.mode == "RGBA" else 0)
    canvas.paste(im, (-c0, -r0))
    canvas.save(png, compress_level=rastmod.PNG_COMPRESS)
    rec.update(crop_px=[c0, r0], residual_px=[round(u0 - c0, 4), round(v0 - r0, 4)],
               note="moving image oriented by the rigid, then cropped to the fixed frame (a translation by whole "
                    "pixels; residual_px is the sub-pixel part left out)")
    return rec


# ---------------------------------------------------------------- raster

def draw_raster(ds, name, frame, out_png, zoom=None, resample=None, background=None):
    """Raster PMTiles of the Catalog (dapi, hne, topact_1um, <model> rasters ...) resampled to the frame.
    zoom None: max zoom for nearest (label rasters), else auto (coarsest zoom with µm/px <= frame.scale).
    resample / background None: by raster kind."""
    ref = ds.raster_pmtiles(name)
    if ref is None:
        raise UserFixableError(f"no raster '{name}' in {ds.name}/{ds.sample}; rasters: "
                               f"{', '.join(ds.raster_names()) or '(none)'}")
    kind = rastmod.raster_kind(ds, name)
    resample = resample or ("lanczos" if kind == "continuous" else "nearest")
    bg = rastmod.parse_color(background) if background else rastmod.default_background(name, kind)
    info = rastmod.raster_resample(ref, frame.bounds, frame.size, out_png, zoom=zoom, resample=resample,
                                   background=bg)
    if info is None:
        return {"path": str(out_png), "kind": "raster", "layer": name}
    return dict(info, kind="raster", layer=name, raster_kind=kind, route="go-pmtiles + PIL", input=str(ref))


# ---------------------------------------------------------------- molecules (jittered points)

def molecule_points(ds, frame, lays, genes=None, jitter=0.8, seed=0, expand=True, refresh=False, point_um=None,
                    source="auto", saved=None):
    """Molecule records of the frame (+ jitter margin) with the layers' K1/P1, expanded to points and jittered
    (cartoagent/points.py), as pixel ids of the frame. genes: keep only these genes (gene-only maps). Returns a
    dict: df (records), rec / pix (record index and pixel id per point inside the frame) and info (counts for
    provenance). The same dict serves every layer of the frame, so all maps of one run place the same points.
    point_um (disc rendering): also fx, fy (exact positions in pixel units) and h (point hash) of every point
    whose disc can reach the frame; pix = -1 for those whose centre lies outside it."""
    jitter = float(jitter)
    if jitter < 0:
        raise UserFixableError(f"--jitter must be >= 0 um, got {jitter:g}")
    disc = point_um is not None
    m = jitter + (float(point_um) / 2 + frame.scale if disc else 0.0) + 1e-6
    bbox = None if frame.whole else (frame.xmin - m, frame.ymin - m, frame.xmax + m, frame.ymax + m)
    if saved is not None:     # a saved piece (--molecules): the records the original read, in their order
        lays_r = [] if M._explicit_none(lays) else laymod.resolve_many(ds, lays)
        df = M.read_saved(saved, layers=lays_r, genes=_gene_list(genes) or None)
    else:
        df = M.load_molecules(ds, bbox=bbox, layers=lays, genes=genes, refresh=refresh, source=source)
    if tools.is_dry_run():
        return {"df": df, "rec": np.zeros(0, dtype=np.int64), "pix": np.zeros(0, dtype=np.int64),
                "info": {"route": df.attrs.get("route")}}
    t0 = time.time()
    x, y = df["x"].to_numpy(dtype=float), df["y"].to_numpy(dtype=float)
    keep = (x >= frame.xmin - m) & (x < frame.xmax + m) & (y >= frame.ymin - m) & (y < frame.ymax + m)
    if not keep.all():
        df = df[keep].reset_index(drop=True)
        x, y = x[keep], y[keep]
    gcat = df["gene"].astype("category")
    ghash = ptsmod.gene_hashes(gcat.cat.categories)[gcat.cat.codes.to_numpy()]
    cnt = df["count"].to_numpy(dtype=np.int64)
    n = np.clip(cnt, 0, None) if expand else np.ones(len(df), dtype=np.int64)
    extra = {}
    if disc:
        rec, pix, fx, fy, h = ptsmod.expand_points(x, y, ghash, n, frame, amp=jitter, seed=seed, exact=True,
                                                   margin=float(point_um) / 2 / frame.scale + 1.0)
        extra = {"fx": fx, "fy": fy, "h": h}
    else:
        rec, pix = ptsmod.expand_points(x, y, ghash, n, frame, amp=jitter, seed=seed)
    src = df.attrs.get("source")
    info = {"n_records": int(len(df)), "n_points": int(n.sum()), "n_points_in_frame": int((pix >= 0).sum()),
            "expand": bool(expand), "jitter_um": jitter, "seed": int(seed),
            "source": src[0] if isinstance(src, list) and len(src) == 1 else src,
            "route": df.attrs.get("route"), "points_s": round(time.time() - t0, 2)}
    log.info("%d records -> %d points (%s, jitter +-%g um, seed %d); %d in the frame (%.1f s)",
             info["n_records"], info["n_points"], "one per UMI" if expand else "one per record", jitter, seed,
             info["n_points_in_frame"], info["points_s"])
    return dict({"df": df, "rec": rec, "pix": pix, "info": info}, **extra)


def _density_norm(dens, vmax=None, quantile=0.99):
    """Full-scale points/px for density shading: vmax, else the quantile of the non-empty pixels."""
    if vmax is not None:
        return max(float(vmax), 1e-9)
    nz = dens[dens > 0]
    return float(max(1.0, np.quantile(nz, quantile))) if len(nz) else 1.0


def _lut(ctab, k_max):
    """K -> RGB uint8 lookup (rows 0..k_max); labels without a colour get MISSING_HEX."""
    lut = np.tile(np.array(colmod.hex_to_rgb(colmod.MISSING_HEX), dtype=np.uint8), (k_max + 1, 1))
    for k, h in zip(ctab["K"].astype(int), ctab["hex"]):
        if 0 <= k <= k_max:
            lut[k] = colmod.hex_to_rgb(h)
    return lut


def _point_summary(pts):
    return {k: pts["info"][k] for k in ("n_records", "n_points", "n_points_in_frame", "expand", "jitter_um", "seed")}


def draw_molecules(ds, item, frame, out_png, pts, channels=None, colors=None, others=None, color_table=None,
                   unlabeled=UNLABELED, alpha_by_density=False, density_max=None, density_quantile=0.99,
                   cmap="gray", density_background=False, background_max=0.5, point_um=None, point_edge_um=0.0,
                   background_color="#000000"):
    """One jittered-point map of `pts` (molecule_points) over the frame. item: ('layer', Layer) = majority K1 per
    pixel (ties: summed P1, then the smaller K); ('genes', [G..]) = majority gene among their points (ties: list
    order), optional grey density of all points underneath; ('density', None) = points per pixel through `cmap`
    (0 = black). channels/colors/others: highlight as draw factors. unlabeled: colour of pixels whose points are
    all unlabelled (None = black). alpha_by_density: colour times min(1, points/px / full scale). point_um: discs
    of that diameter (µm) at the exact point positions instead of the majority raster. Returns an info dict."""
    what, obj = item
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    info = {"path": str(out_png), "kind": "molecules", "map": what,
            "route": "molecule table -> jittered points -> numpy majority raster"}
    if point_um is not None:
        if what == "density" or alpha_by_density:
            raise UserFixableError("--density / --alpha-by-density count points per pixel: not with --point-um")
        info["route"] = "molecule table -> jittered points -> numpy discs (painter order by point hash)"
    if tools.is_dry_run():
        return info
    if point_um is not None:
        return _draw_discs(item, frame, out_png, pts, info, channels=channels, colors=colors, others=others,
                           color_table=color_table, unlabeled=unlabeled, density_background=density_background,
                           background_max=background_max, point_um=point_um, point_edge_um=point_edge_um,
                           background_color=background_color)
    t0 = time.time()
    df, rec, pix = pts["df"], pts["rec"], pts["pix"]
    npix = frame.width * frame.height
    dens = ptsmod.density(pix, npix)
    vmax = _density_norm(dens, density_max, density_quantile)
    img = np.zeros((npix, 3), dtype=np.uint8)
    if what == "density":
        import matplotlib
        lut = (np.asarray(matplotlib.colormaps[cmap](np.linspace(0, 1, 256)))[:, :3] * 255).round().astype(np.uint8)
        v = np.clip(dens / vmax, 0, 1)
        on = dens > 0
        img[on] = lut[np.maximum(1, np.rint(v[on] * 255).astype(int))]
        info.update(layer="density", cmap=cmap)
        info["legend"] = [{"image": out_png.name, "layer": "density", "K": 0,
                           "name": f"points per pixel (full scale {vmax:g})", "color": colmod.rgb_to_hex(*lut[-1])}]
    else:
        if what == "layer":
            lay = obj
            k = df[f"{lay.id}_K1"].to_numpy()[rec].astype(np.int64)
            p = df[f"{lay.id}_P1"].to_numpy()[rec].astype(np.float64)
            ctab = _apply_override(lay.colors, color_table, lay.id)
            ks_all, names_all = ctab["K"].astype(int).tolist(), ctab["name"].tolist()
            info["layer"] = lay.id
        else:
            genes = list(obj)
            gidx = {g: i for i, g in enumerate(genes)}
            codes = df["gene"].astype("category")
            look = np.array([gidx.get(g, -2) for g in codes.cat.categories], dtype=np.int64)
            k = look[codes.cat.codes.to_numpy()[rec]]
            sel = k >= 0                  # gene maps: only the listed genes' points take part
            k, pg = k[sel], pix[sel]
            p = np.zeros(len(k))
            hexes = _color_list(colors, len(genes), colmod.palette(len(genes)))
            ctab = colmod.make_table(range(len(genes)), hexes, genes)
            ks_all, names_all = list(range(len(genes))), genes
            info.update(layer="genes", genes=genes)
        lab, nlab, unl = ptsmod.rasterise_labels(pix if what == "layer" else pg, k, p, npix)
        kmax = max([int(lab.max()) if len(lab) else 0, 0] + ks_all)
        lut = _lut(ctab, kmax)
        if channels and what == "layer":
            ks = [int(c) for c in channels]
            by_k = dict(zip(ctab["K"].astype(int), ctab["hex"]))
            hexes = _color_list(colors, len(ks), [by_k.get(c, colmod.MISSING_HEX) for c in ks])
            oth = np.array(colmod.hex_to_rgb(others) if others else (0, 0, 0), dtype=np.uint8)
            lut[:] = oth
            for c, h in zip(ks, hexes):
                if 0 <= c <= kmax:
                    lut[c] = colmod.hex_to_rgb(h)
            info["legend"] = _legend(out_png, info["layer"], ks, [lay.names.get(c, str(c)) for c in ks], hexes)
            if others:
                info["others"] = colmod.rgb_to_hex(*oth)
        else:
            if what == "layer" and (colors or others):
                raise UserFixableError("--colors HEX,.. / --others need --channels (recolour a layer with LAYER:TSV)")
            info["legend"] = _legend(out_png, info["layer"], ks_all, names_all, [colmod.rgb_to_hex(*lut[c]) if c <= kmax
                                                                                 else colmod.MISSING_HEX for c in ks_all])
        on = lab >= 0
        img[on] = lut[lab[on]]
        if unlabeled is not None and what == "layer":
            img[unl] = colmod.hex_to_rgb(unlabeled)
        if what == "genes" and density_background:
            bg = ~on & (dens > 0)
            g = np.clip(dens[bg] / vmax, 0, 1) * float(background_max) * 255
            img[bg] = np.rint(g).astype(np.uint8)[:, None]
            info["density_background"] = {"max_grey": float(background_max)}
        if alpha_by_density:
            a = np.clip(dens / vmax, 0, 1)[:, None]
            img = np.rint(img * a).astype(np.uint8)
        info.update(n_pixels_labeled=int(on.sum()), n_pixels_unlabeled=int(unl.sum()),
                    pixel_rule="majority label of the points in the pixel; ties: highest summed P1, then the "
                               "smaller label" if what == "layer" else "majority gene; ties: list order")
    Image.fromarray(img.reshape(frame.height, frame.width, 3), "RGB").save(out_png, compress_level=rastmod.PNG_COMPRESS)
    info.update(n_pixels_with_points=int((dens > 0).sum()), density_full_scale=vmax,
                alpha_by_density=bool(alpha_by_density), raster_s=round(time.time() - t0, 2), **_point_summary(pts),
                molecule_source=pts["info"].get("source"), molecule_route=pts["info"].get("route"))
    info["sidecar"] = {"jitter_um": pts["info"]["jitter_um"], "seed": pts["info"]["seed"],
                       "expand": pts["info"]["expand"], "molecule_source": pts["info"].get("source")}
    return info


def _draw_discs(item, frame, out_png, pts, info, channels=None, colors=None, others=None, color_table=None,
                unlabeled=UNLABELED, density_background=False, background_max=0.5, point_um=0.15, point_edge_um=0.0,
                background_color="#000000"):
    """Disc rendering of draw_molecules (--point-um): one colour per point, no per-pixel averaging. Points in a
    dim tier (non-channel labels with --others, unlabelled points, non-listed genes under --density-background)
    are painted first, then the label / gene points, each tier in painter order (ascending point hash). Points
    without a colour are not painted."""
    what, obj = item
    t0 = time.time()
    df, rec = pts["df"], pts["rec"]
    n = len(rec)
    if what == "layer":
        lay = obj
        k = df[f"{lay.id}_K1"].to_numpy()[rec].astype(np.int64)
        ctab = _apply_override(lay.colors, color_table, lay.id)
        ks_all, names_all = ctab["K"].astype(int).tolist(), ctab["name"].tolist()
        info["layer"] = lay.id
    else:
        genes = list(obj)
        gidx = {g: i for i, g in enumerate(genes)}
        codes = df["gene"].astype("category")
        look = np.array([gidx.get(g, -2) for g in codes.cat.categories], dtype=np.int64)
        k = look[codes.cat.codes.to_numpy()[rec]]
        hexes = _color_list(colors, len(genes), colmod.palette(len(genes)))
        ctab = colmod.make_table(range(len(genes)), hexes, genes)
        ks_all, names_all = list(range(len(genes))), genes
        info.update(layer="genes", genes=genes)
    kmax = max([int(k.max()) if n else 0, 0] + ks_all)
    lut = _lut(ctab, kmax)
    fg = k >= 0                                   # painted on top
    rgb = np.zeros((n, 3), dtype=np.uint8)
    dim = np.zeros(n, dtype=bool)                 # painted first, underneath
    if channels and what == "layer":
        ks = [int(c) for c in channels]
        by_k = dict(zip(ctab["K"].astype(int), ctab["hex"]))
        hexes = _color_list(colors, len(ks), [by_k.get(c, colmod.MISSING_HEX) for c in ks])
        sel = np.zeros(kmax + 1, dtype=bool)
        for c, h in zip(ks, hexes):
            if 0 <= c <= kmax:
                lut[c] = colmod.hex_to_rgb(h)
                sel[c] = True
        chan = fg & sel[np.clip(k, 0, kmax)]
        if others:
            dim |= fg & ~chan
            rgb[fg & ~chan] = colmod.hex_to_rgb(others)
            info["others"] = others
        fg = chan
        info["legend"] = _legend(out_png, info["layer"], ks, [lay.names.get(c, str(c)) for c in ks], hexes)
    else:
        if what == "layer" and (colors or others):
            raise UserFixableError("--colors HEX,.. / --others need --channels (recolour a layer with LAYER:TSV)")
        info["legend"] = _legend(out_png, info["layer"], ks_all, names_all, [colmod.rgb_to_hex(*lut[c]) if c <= kmax
                                                                             else colmod.MISSING_HEX for c in ks_all])
    rgb[fg] = lut[k[fg]]
    if what == "layer" and unlabeled is not None:
        u = k < 0
        dim |= u
        rgb[u] = colmod.hex_to_rgb(unlabeled)
    if what == "genes" and density_background:
        g = int(round(float(background_max) * 255))
        dim |= k < 0
        rgb[k < 0] = g
        info["density_background"] = {"max_grey": float(background_max), "as": "grey discs of the other points"}
    order = ptsmod.painter_order(pts["h"], pts["fx"], pts["fy"])
    order = np.r_[order[dim[order]], order[fg[order]]]
    s = frame.scale
    if point_edge_um < 0:
        point_edge_um = max(s, 0.15 * point_um)
    try:
        img, st = ptsmod.paint_discs(pts["fx"], pts["fy"], rgb, order, frame.width, frame.height, point_um / s,
                                     background=colmod.hex_to_rgb(background_color), edge_px=point_edge_um / s)
    except ValueError as e:
        raise UserFixableError(f"--point-um {point_um:g} at --scale {s:g}: {e}; draw a smaller --bbox or use a "
                               "coarser --scale / smaller --point-um") from None
    Image.fromarray(img, "RGB").save(out_png, compress_level=rastmod.PNG_COMPRESS)
    disc = {"point_um": float(point_um), "diameter_px": round(point_um / s, 4), "edge_um": float(point_edge_um),
            "background": background_color,
            "painter_order": "dim tier (others / unlabelled / density background) first, then labels; within a "
                             "tier ascending point hash (splitmix64 of x, y, gene, occurrence, seed), then x, y"}
    info.update(n_points_painted=int(len(order)), n_points_fg=int(fg.sum()), n_points_dim=int(dim.sum()),
                pixel_rule="discs of diameter point_um at the exact jittered positions; a pixel shows the last "
                           "disc covering its centre (no averaging)", disc=dict(disc, **st),
                raster_s=round(time.time() - t0, 2), **_point_summary(pts), molecule_source=pts["info"].get("source"),
                molecule_route=pts["info"].get("route"))
    info["sidecar"] = {"jitter_um": pts["info"]["jitter_um"], "seed": pts["info"]["seed"],
                       "expand": pts["info"]["expand"], "molecule_source": pts["info"].get("source"),
                       "point_um": float(point_um), "point_edge_um": float(point_edge_um),
                       "background": background_color, "painter_order": "point hash (dim tier first)"}
    log.info("%s: %d discs of %g um (%.2f px, %d kernel px) in %.1f s", out_png.name, len(order), point_um,
             point_um / s, st["kernel_px"], info["raster_s"])
    return info


# ---------------------------------------------------------------- CLI

def _bbox_arg(vals):
    if not vals:
        return None
    parts = [p for v in vals for p in str(v).replace(",", " ").split()]
    try:
        v = [float(x) for x in parts]
    except ValueError:
        v = []
    if len(v) != 4 or v[0] >= v[2] or v[1] >= v[3]:
        raise UserFixableError(f"--bbox must be XMIN YMIN XMAX YMAX (or a comma list) with min < max, got {vals}")
    return v


def _common(p, model=True):
    add_dataset_args(p, model=model)
    add_output_args(p)
    g = p.add_argument_group("frame and overlays")
    g.add_argument("--bbox", nargs="+", metavar="V",
                   help="XMIN YMIN XMAX YMAX in um (or 'xmin,ymin,xmax,ymax'), in the Catalog's coordinates (as "
                        "CartoScope shows them): one frame; any --roi is only outlined. Without --bbox, one frame "
                        "per --roi (its bounding box + --pad), else the whole Sample. A box whose edges are not "
                        "multiples of --scale is widened outward to them (the log gives the frame drawn), so "
                        "that every map at one scale shares one pixel grid")
    g.add_argument("--pad", type=float, default=0.0, metavar="UM", help="padding (um) around the ROI box / --bbox")
    g.add_argument("--scale", type=float, default=None, metavar="UM_PER_PX",
                   help=f"um per pixel (default: auto from the Sample's molecule density, >= {DEFAULT_SCALE} "
                        f"with >= {MIN_MOL_PER_PX} molecules/px, e.g. 1 for Xenium; coarser above "
                        f"{MAX_PIXELS // 10**6} Mpx, e.g. whole Samples)")
    g.add_argument("--outline", nargs="?", const="#ffffff", default=None, metavar="COLOR",
                   help="draw the ROI outline(s) on top (default white; 'roi' = the ROI's own colour)")
    g.add_argument("--outline-width", type=int, default=2, metavar="PX", help="outline width in pixels (default 2)")
    g.add_argument("--scalebar", "--scale-bar", dest="scalebar", type=float, metavar="UM",
                   help="add a scale bar of UM tissue um (bottom right of the image as displayed). For an expansion "
                        "assay (Expansion factor E, e.g. Seq-Scope-X 3) the bar spans UM x E Catalog units and is "
                        "labelled 'expansion-corrected (Ex)'")
    g.add_argument("--no-scalebar-label", action="store_true", help="scale bar without the 'N um' text")
    g.add_argument("--scalebar-pt", "--scale-bar-pt", dest="scalebar_pt", type=float, metavar="PT",
                   help="size of the scale-bar label in points as printed; needs --print-width-mm. Size rule: "
                        "without this option the label font is (shorter image side / 22) pixels (at least 10), "
                        "so its printed size follows the printed size of the image (about 4.6 pt on a square map "
                        "printed 35 mm wide, 2.5 pt on a 20 mm inset); with it the label is PT x 0.3528 mm x "
                        "(image width in pixels / --print-width-mm) pixels, i.e. PT points on the page")
    g.add_argument("--print-width-mm", type=float, metavar="MM",
                   help="the width at which this image is printed, in mm (the image as displayed, after --orient). "
                        "Used with --scalebar-pt; it does not change the pixels of the map")
    g.add_argument("--mask-roi", metavar="ROI.geojson",
                   help="draw only what lies inside this polygon; everything outside is background (black; for "
                        "`draw raster` its --background, for `draw molecules --point-um` its --background-color). "
                        "A pixel is kept when its centre is inside the polygon (several polygons in the file: "
                        "inside any of them). The polygon is in the Catalog's um (with --rigid: the fixed "
                        "Sample's um), so it works with --orient / --rotate-deg, and with --bbox: panels drawn with one --bbox and different masks share "
                        "one frame. Without --bbox and --roi the frame is the polygon's bounding box + --pad. "
                        "Applied to the finished map (after --fill-empty), under --outline and --scalebar; "
                        "--outline without --roi outlines the mask. No `extract -r ROI` is needed first")
    g.add_argument("--refresh", action="store_true", help="re-extract cached inputs (molecules, cells, hexagons)")
    orientmod.add_args(g)
    g.add_argument("--rigid", metavar="RIGID.json",
                   help="draw this (moving) Sample in the fixed Sample's frame through a rigid alignment (the "
                        "<out>.rigid.json of `cartoagent align search`): the map is drawn in the moving Sample, "
                        "turned by the rigid's mirror and angle (align.rigid_to_orient) and cropped, so it lines up "
                        "pixel for pixel with a map of the fixed Sample drawn with the same --bbox/--roi/--pad/"
                        "--scale. --bbox and --roi are then in the FIXED Sample's um; without them the whole moving "
                        "Sample is drawn. --orient/--rotate-deg apply to the result, as for a fixed-Sample map. "
                        "The rigid's translation is rounded to whole pixels; a scale other than 1 is not applied")


def _frame_bbox(args, mask=None):
    """--bbox, else (with --mask-roi and no --roi) the bounding box of the mask, so that a masked draw never
    falls back to the whole Sample."""
    bbox = _bbox_arg(args.bbox)
    if bbox is None and getattr(args, "mask_roi", None) and not args.roi:
        bbox = list(roimod.bounds((mask or load_mask(args.mask_roi))["rois"]))
    return bbox


def _fill_args(p):
    g = p.add_argument_group("display fill (sparse molecule maps)")
    g.add_argument("--fill-empty", type=float, default=None, metavar="R",
                   help="fill every empty (black) pixel within R pixels of a drawn pixel with the nearest drawn "
                        "pixel's colour times --fill-dim (drawn pixels keep full brightness; farther pixels stay "
                        "black). Applied before --orient/--outline/--scalebar. Default off; 2-3 at 0.5 um/px")
    g.add_argument("--fill-empty-um", type=float, default=None, metavar="UM",
                   help="the same with the radius in tissue µm, so that the fill stays the same in the tissue when "
                        "--scale changes (1 µm = 2 pixels at 0.5 µm/px, 5 at 0.2). Not with --fill-empty")
    g.add_argument("--fill-dim", type=float, default=0.5, metavar="F",
                   help="brightness factor in [0, 1] of filled pixels (default 0.5)")


MOLECULES_HELP = ("draw from a saved molecule table instead of the Dataset's molecules: a punkst export (FILE.tsv + "
                  "FILE.index, the format the extract cache keeps) or a table with x y gene count [cell_id] and "
                  "<layer>_K1 <layer>_P1 .. columns (a layer's columns may carry its id or its decode id). A "
                  "display item keeps such a piece in its inputs/ folder (`cartoagent figures add`). The Dataset "
                  "(-d) still gives the layers, colours and names; --bbox/--roi/--pad/--scale/--orient as usual")


def _molecules_arg(q):
    q.add_argument("--molecules", metavar="TABLE.tsv", help=MOLECULES_HELP)


def register(subparsers):
    sub = add_group(
        subparsers, "draw", help="pixel-aligned PNG maps of a Dataset: factors, genes, cells, hex, raster, molecules",
        description="Draw PNG maps of an ROI (its bounding box + --pad), a --bbox, or the whole Sample of a "
                    "Dataset, read from its Catalog (or a local Run directory's FICTURE2 output: --source). All "
                    "images of one frame (box, pad, scale) are pixel aligned "
                    "and the same size, whatever tool drew them, so they overlay and compare pixel for pixel. "
                    "Each run writes <out>[.<roi>].<what>.png, a <png>.json sidecar (µm -> pixel map), "
                    "<out>.<what>.legend.tsv and <out>.<what>.provenance.json. On a Multi-sample dataset pass "
                    "--sample.")
    FC.group_epilog(subparsers.choices["draw"])

    q = sub.add_parser("factors", **FC.help_example("draw factors"),
                       help="per-pixel factor / cluster map of one or more layers (punkst "
                                       "draw-pixel-factors)",
                       description="Per-pixel factor map: each pixel is coloured by the labels of the molecules in "
                                   "it (the average of their colours by default; one label per pixel with "
                                   "--pixel-mode majority). Decode layers (a "
                                   "model id) come from the genes PMTiles, or from the decode's .bin in a local Run "
                                   "directory (fic Route); '<cell>-cell' layers (each molecule's cell cluster) from "
                                   "the molecule table. Black = no molecule or no label.")
    _common(q)
    q.add_argument("--layers", "-l", help="comma list of layers (default: --model; required when the Dataset has "
                                          "several models), e.g. t12-f48,xeniumranger,xeniumranger-cell "
                                          "(see `cartoagent info`)")
    q.add_argument("--top-only", action="store_true",
                   help="each MOLECULE takes the colour of its own most probable label, and a pixel shows the "
                        "average colour of its molecules. This is not the majority label of the pixel: a pixel "
                        "with molecules of two labels gets a blend of their two colours (punkst "
                        "draw-pixel-factors --top-only). For one label per pixel use --pixel-mode majority, or "
                        "--island-smooth N, which also removes isolated pixels. Default (without --top-only): "
                        "each molecule takes the blend of its top labels' colours, weighted by their "
                        "probability, and the pixel again shows the average")
    q.add_argument("--pixel-mode", choices=PIXEL_MODES, default=None,
                   help="how the molecules of a pixel give its colour. blend (default): the average of the "
                        "molecules' probability-weighted colours. top: the same as --top-only. majority: each "
                        "pixel takes the most frequent top label among its molecules (ties: the label with the "
                        "higher summed probability, then the smaller label) and is exactly that label's colour, "
                        "with no smoothing. majority is computed by cartoagent, not punkst (which has no such mode "
                        "without smoothing), in chunks of 4 million molecules. Supported inputs: every layer "
                        "and every --source. A decode layer on the Catalog (pmtiles) Route and a saved punkst "
                        "export (--molecules) are read from disk chunk by chunk, so a whole Sample works "
                        "(memory grows with the number of pixels that hold molecules, a few GB at 16 Mpx); "
                        "'<cell>-cell' layers, --source table, other --molecules tables and the fic Route go "
                        "through the molecule table, which is held in memory whole (give a --bbox or "
                        "--mask-roi for those). Not with --island-smooth; --min-prob is not used")
    q.add_argument("--channels", help="comma list of K to show (others black, or --others COLOR), e.g. 25,27. "
                                      "Without --others the other labels are dropped first, so a highlighted "
                                      "label is drawn wherever it has a molecule, even in a pixel another label "
                                      "would win")
    q.add_argument("--colors", action="append", default=[], metavar="HEX,HEX|LAYER:TSV",
                   help="comma list of hex colours for --channels (default: the layer's colours), and/or "
                        "LAYER:TSV (repeatable; a repeated LAYER merges in order): recolour that layer from a K/hex "
                        "table (a `colors match` table, a draw legend.tsv, a cartloader -rgb.tsv); labels not in "
                        "it keep their colour")
    q.add_argument("--others", metavar="COLOR",
                   help="with --channels: draw every other label in COLOR (e.g. '#404040') instead of black, "
                        "so black means unlabelled/missing only. With --pixel-mode majority or --island-smooth "
                        "every label first competes for the pixel and the winner's colour is drawn; in the "
                        "blend and top modes COLOR is averaged with the highlighted colours in a mixed pixel")
    q.add_argument("--others-as-background", action="store_true",
                   help="with --channels: every label competes for each pixel, and a pixel won by a label that "
                        "is not in --channels stays background (black), even when a highlighted label has "
                        "molecules there. A highlight panel then shows exactly the pixels the label owns in "
                        "the full map drawn with the same pixel rule. Uses --pixel-mode majority (or "
                        "--island-smooth N when that is given). Not with --others")
    _stretch_args(q)
    g = q.add_argument_group("enlarge rare labels for visibility (display only)")
    g.add_argument("--grow", action="append", default=[], metavar="K,K:UM",
                   help="after the map is drawn, every pixel that holds at least --grow-min molecules of label K "
                        "(counted even where another label wins the pixel) grows by UM tissue um on every side "
                        "into a round dot, painted ON TOP of the map in K's colour, so that a rare label stays "
                        "visible on a whole-section map, e.g. --grow 12,30:24 at --scale 8 (dots of 7 pixels). "
                        "Repeatable for other radii. The labels are then NOT to scale: the Record, the "
                        "<png>.json sidecar (key 'grow'), the legend.tsv ('note' column), the printed result "
                        "and the log say so; say it in the figure legend too. Needs --pixel-mode majority. "
                        "With --channels the labels must be among them. Works with --bbox, --roi, --orient, "
                        "--fill-empty (the dots go on top of the fill) and --mask-roi (only molecules inside "
                        "the polygon are enlarged, and a dot ends at the polygon). Only molecules inside the "
                        "frame are enlarged. Not with --rigid")
    g.add_argument("--grow-min", type=int, default=1, metavar="N",
                   help="with --grow: a pixel seeds a disk when it holds at least N molecules of the label "
                        "(default 1). A larger N keeps single stray molecules from growing")
    g.add_argument("--grow-order", metavar="K,K",
                   help="with --grow: the order in which the disks are painted, the last on top (list every "
                        "--grow label). Default: the label with the most molecules in the frame first, the "
                        "rarest last, so the rarest stays visible")
    q.add_argument("--island-smooth", type=int, default=0, metavar="N",
                   help="each pixel takes its most frequent top label (ties: the label read first), then "
                        "isolated pixels are relabelled from their neighbours, N rounds (punkst; implies "
                        "--top-only). Not with --pixel-mode majority")
    q.add_argument("--fill-empty-islands", action="store_true", help="with --island-smooth: fill enclosed empty pixels")
    q.add_argument("--min-prob", type=float, help="punkst --min-prob: ignore labels below this probability "
                                                  "(punkst default 1e-3)")
    q.add_argument("--source", choices=FACTOR_SOURCES, default="auto",
                   help="input of each layer: 'fic' = a decode layer's own .bin in a local Run directory's FICTURE2 "
                        "output (exit 4 when unavailable), 'pmtiles' = the Catalog (a decode layer's columns in the "
                        "genes PMTiles export; reproduces the public maps), 'table' = the molecule table on the "
                        "auto Route (any layer); auto (default) = fic when the Run directory has the .bin, else "
                        "pmtiles. Layers without decode columns ('<cell>-cell') always use the molecule table, read "
                        "on the fic or pmtiles Route as given")
    _molecules_arg(q)
    q.add_argument("--groups", metavar="GROUPS.tsv",
                   help="colour each layer by label group (a groups file; see `cartoagent groups draft`); "
                        "background groups dim grey, missing black. Not with --channels/--colors")
    q.add_argument("--group-background", default=grpmod.DRAW_BACKGROUND_HEX, metavar="COLOR",
                   help=f"with --groups: colour of background groups (default {grpmod.DRAW_BACKGROUND_HEX}; "
                        "'table' = the group's colour in the groups file)")
    _fill_args(q)
    q.set_defaults(func=run_factors)

    q = sub.add_parser("genes", **FC.help_example("draw genes"),
                       help="selected genes, one colour each (punkst draw-pixel-features)",
                       description="Gene map: each pixel takes the colour of the listed genes' molecules in it, "
                                   "optionally over a grey density of all molecules. Read from the genes PMTiles "
                                   "export of the frame, or from a local Run directory's tiled molecules (fic "
                                   "Route).")
    _common(q)
    q.add_argument("--source", choices=M.SOURCES, default="auto", help=SOURCE_HELP)
    q.add_argument("--genes", "-g", required=True, help="comma list of genes, e.g. PTGDS,PECAM1 (check the panel "
                                                        "with `cartoagent info -g`)")
    q.add_argument("--colors", help="comma list of hex colours, one per gene (default: Okabe-Ito)")
    q.add_argument("--density-background", action="store_true", help="grey background of all-molecule density")
    q.add_argument("--background-max", type=float, help="max background grey in [0,1] (punkst default 1)")
    q.add_argument("--density-quantile", type=float, help="density quantile mapped to the max grey (default 0.99)")
    _molecules_arg(q)
    _fill_args(q)
    q.set_defaults(func=run_genes)

    q = sub.add_parser("cells", **FC.help_example("draw cells"),
                       help="cell (or square) boundaries coloured by cluster (pmpoint + spatula "
                                     "draw-polygons)",
                       description="Cell boundaries of a cell model (or squares of a square-bin model) from the "
                                   "Catalog's boundaries PMTiles, filled with their cluster colour. --cell-model "
                                   "takes a cell model (e.g. xeniumranger, cartloader) or a square-bin model (e.g. "
                                   "spaceranger-sq016); it is required when the Sample has several cell models.")
    _common(q)
    q.add_argument("--opacity", type=float, default=1.0, help="fill opacity over black (default 1)")
    q.add_argument("--edges", metavar="COLOR", help="also outline each cell in COLOR (e.g. '#000000'), or 'fill' = "
                                                    "in its own colour at full strength (pairs with --opacity < 1)")
    q.add_argument("--edge-width", type=float, metavar="UM",
                   help="width of the --edges outlines in um (rounded to whole pixels, at least 1; default 1 pixel)")
    q.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV",
                   help="recolour the cell layer (<cell_model>-cell) from a K/hex table")
    q.add_argument("--grow", type=float, default=0.0, metavar="UM",
                   help="display only: grow every polygon by UM (e.g. 0.1) so cells that share edges leave no "
                        "hairline gaps at fine scales. Default 0")
    q.add_argument("--unlabeled", default=UNLABELED, metavar="COLOR",
                   help=f"fill of cells (squares) without a cluster (default {UNLABELED}; 'none' hides them)")
    q.add_argument("--groups", metavar="GROUPS.tsv",
                   help="colour each cell by its cluster's label group (as `draw factors --groups`; rules of "
                        "<cell_model> apply to <cell_model>-cell); background groups dim grey. Not with --colors")
    q.add_argument("--group-background", default=grpmod.DRAW_BACKGROUND_HEX, metavar="COLOR",
                   help=f"with --groups: fill of background-group cells (default {grpmod.DRAW_BACKGROUND_HEX}; "
                        "'table' = their colour in the groups file)")
    q.set_defaults(func=run_cells)

    q = sub.add_parser("hex", **FC.help_example("draw hex"),
                       help="hexagon factor map of a model (punkst draw-lowres-factors), or one factor's "
                                   "posterior heatmap (--heat K)",
                       description="The model's hexagon results (the units it was fitted on), each hexagon in "
                                   "its top factor's colour (or a P-weighted blend with --soft). The model is "
                                   "--model, else the only model with a hexagon PMTiles. --heat K draws factor K's "
                                   "posterior instead, on a dark-grey-to-pale-yellow ramp with a colour bar, every "
                                   "hexagon opaque (CartoScope's own heatmap fades hexagons led by another factor; "
                                   "this one does not), with --sample all for every Sample of a Multi-sample "
                                   "dataset at one scale and one shared top of the ramp.")
    _common(q)
    q.add_argument("--source", choices=M.SOURCES, default="auto",
                   help="hexagon Route: auto (default: the Run directory's <s>.<m>.results.tsv.gz when it exists, "
                        "else the Catalog's hexagon PMTiles), pmtiles (the Catalog), fic (the run's results only; "
                        "exit 4 when unavailable)")
    q.add_argument("--soft", action="store_true", help="P-weighted colour blend instead of the top factor")
    q.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV",
                   help="recolour the model from a K/hex table")
    q.add_argument("--radius", type=float, metavar="UM", help="max distance (um) from a pixel to a hexagon centre "
                                                              "(default: the hexagon side from the model id)")
    _stretch_args(q)
    g = q.add_argument_group("single-factor heatmap")
    g.add_argument("--heat", type=int, metavar="K",
                   help="draw factor K's hexagon posterior on a ramp from dark grey (0) to pale yellow (vmax), every "
                        "hexagon opaque, and write <out>.<model>-hex-heat-K.colorbar.png and .caption.md. Not "
                        "with --soft/--colors")
    g.add_argument("--vmax", default="auto", metavar="auto|V",
                   help=f"posterior at the top of the ramp (values above saturate). auto (default): the largest "
                        f"per-Sample {HEAT_QUANTILE * 100:g}th percentile of the drawn hexagons' posterior, rounded up to "
                        f"{HEAT_STEP:g} and shared by every Sample drawn (a display rule, ported from carto-ops); "
                        "give the same V to compare separate runs")
    q.set_defaults(func=run_hex)

    q = sub.add_parser("raster", **FC.help_example("draw raster"),
                       help="raster PMTiles of the Catalog resampled to the frame (dapi, model rasters, "
                                      "...)",
                       description="Crop of a raster PMTiles the Catalog references (basemaps such as dapi, sge, "
                                   "hne, topact_1um, and model rasters such as t12-f48: the factor maps CartoScope "
                                   "shows), resampled onto the frame so it overlays the other draws.")
    _common(q, model=False)
    q.add_argument("--raster", required=True, help="comma list of raster names (see `cartoagent info`, assets "
                                                   "rasters)")
    q.add_argument("--zoom", type=int, help="source zoom (default: max zoom with nearest resampling, i.e. label "
                                            "rasters; else auto, the coarsest zoom whose um/px is <= --scale)")
    q.add_argument("--resample", choices=tuple(rastmod.RESAMPLE),
                   help="default: lanczos for continuous basemaps (dapi, sge, hne ...), nearest for label rasters "
                        "(model rasters, TopACT)")
    q.add_argument("--background", metavar="COLOR",
                   help="colour of missing/transparent tiles (name, #rrggbb or r,g,b; default white for hne, "
                        "black otherwise)")
    q.set_defaults(func=run_raster)

    q = sub.add_parser("molecules", **FC.help_example("draw molecules"),
                       help="jittered molecule points coloured by layer label, gene or density "
                                         "(numpy)",
                       description="Every molecule as a point (one per UMI), moved by a small deterministic "
                                   "jitter, then rasterised: each pixel takes the majority label (layers), the "
                                   "majority gene (--genes) or the point count (--density). All maps of one frame "
                                   "share the same points. Suited to binned data (Visium HD 2 um bins) and to "
                                   "individual-molecule views with --point-um.")
    _common(q)
    q.add_argument("--source", choices=M.SOURCES, default="auto", help=SOURCE_HELP)
    _molecules_arg(q)
    q.add_argument("--layers", "-l", help="comma list of layers: one map each, majority K1 per pixel, e.g. "
                                          "t12-f48,xeniumranger-cell (default: --model, unless --genes/--density "
                                          "are given)")
    q.add_argument("--genes", "-g", help="comma list of genes: one map, majority gene per pixel among their points")
    q.add_argument("--density", action="store_true", help="also draw points per pixel through --cmap")
    q.add_argument("--jitter", type=float, default=0.8, metavar="UM",
                   help="move each point by a uniform offset in [-UM, +UM) on x and y (default 0.8, for 2 um "
                        "Visium HD bins; 0 = off). Deterministic hash of (x, y, gene, occurrence, --seed)")
    q.add_argument("--seed", type=int, default=0, help="jitter seed (default 0)")
    q.add_argument("--no-expand", action="store_true", help="one point per record instead of one per UMI (count)")
    q.add_argument("--channels", help="comma list of K to show (others black, or --others COLOR), e.g. 25,27")
    q.add_argument("--colors", action="append", default=[], metavar="HEX,HEX|LAYER:TSV",
                   help="hex colours for --channels or --genes, and/or LAYER:TSV (repeatable) to recolour a layer")
    q.add_argument("--others", metavar="COLOR", help="with --channels: colour of every other label (e.g. '#404040')")
    q.add_argument("--unlabeled", default=UNLABELED, metavar="COLOR",
                   help=f"colour of pixels whose points are all unlabelled (default {UNLABELED}; 'none' = black)")
    q.add_argument("--alpha-by-density", action="store_true",
                   help="scale each pixel's colour by min(1, points/px / full scale) (alpha over black)")
    q.add_argument("--density-max", type=float, metavar="N",
                   help="points per pixel at full brightness (default: --density-quantile of non-empty pixels)")
    q.add_argument("--density-quantile", type=float, default=0.99, help="see --density-max (default 0.99)")
    q.add_argument("--cmap", default="gray", help="matplotlib colormap of --density (default gray; e.g. magma)")
    q.add_argument("--density-background", action="store_true",
                   help="with --genes: grey density of all points under the gene points")
    q.add_argument("--background-max", type=float, default=0.5, help="max grey of --density-background (default 0.5)")
    g = q.add_argument_group("disc rendering (individual molecules)")
    g.add_argument("--point-um", type=float, metavar="D",
                   help="draw every point as a filled disc of diameter D um at its exact jittered position, one "
                        "colour per point, painted in a deterministic hash order (no per-pixel majority). Use a "
                        "fine --scale, e.g. --scale 0.02 --point-um 0.15 on a narrow --bbox. Not with --density, "
                        "--alpha-by-density, --fill-empty. Default off")
    g.add_argument("--point-edge", nargs="?", type=float, const=-1.0, default=None, metavar="UM",
                   help=f"with --point-um: darker rim (colour x {ptsmod.EDGE_DIM}) of width UM um "
                        "(no value: max(1 px, 0.15 D))")
    g.add_argument("--background-color", default="#000000", metavar="COLOR",
                   help="with --point-um: image background (default #000000)")
    _fill_args(q)
    q.set_defaults(func=run_molecules, _base_scale=DEFAULT_SCALE)
    register_subcommands(sub, "cartoagent.commands._draw")


def _jsonable(v):
    """numpy scalars/arrays -> plain Python (the --json result and provenance)."""
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, Path):
        return str(v)
    return v


def _run(args, what, draw_one):
    """Shared driver: frames x items -> images, overlays, legend, provenance; returns the result dict.
    draw_one(ds, item, frame, png) -> info; items from what(ds) -> [(item, suffix)]."""
    t0 = time.time()
    kind = args.draw_command
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    rigid = getattr(args, "rigid", None)
    base = getattr(args, "_base_scale", None)
    mask = load_mask(args.mask_roi) if getattr(args, "mask_roi", None) else None
    bar_pt, print_mm = getattr(args, "scalebar_pt", None), getattr(args, "print_width_mm", None)
    if bar_pt is not None or print_mm is not None:
        if not args.scalebar or args.no_scalebar_label:
            raise UserFixableError("--scalebar-pt and --print-width-mm size the label of --scalebar UM: give "
                                   "--scalebar UM too" + (", without --no-scalebar-label" if args.scalebar else ""))
        scalebar_label_px((100, 100), bar_pt, print_mm)      # both given and > 0, or exit 4 before anything is drawn
    bbox = _frame_bbox(args, mask)
    if rigid:
        # (tag, fixed frame = the image drawn, moving frame = where the tools draw, ROIs in fixed µm)
        frames = rigid_frames(ds, rigid, args.roi, bbox, args.pad, args.scale, base=base)
    else:
        frames = [(t, f, f, r) for t, f, r in frames_for(ds, args.roi, bbox, args.pad, args.scale, base=base)]
    orient = orientmod.Orient.from_args(args)
    if not orient.identity:
        log.info("orientation %s (%s)", orient.name, "exact" if orient.exact else
                 f"{orient.smooth} x {orient.smooth} samples per pixel, averaged" if orient.smooth > 1 else
                 "nearest-neighbour resampling; --rotate-smooth 2 blends the stair-stepped edges for print")
    items = what(ds)
    expansion = ds.expansion   # Catalog units per tissue µm (Seq-Scope-X: 3); 1 for every other Dataset
    infos, outputs = [], []
    for tag, frame, mframe, rois in frames:
        log.info("frame%s: %s%s", f" {tag}" if tag else "", frame,
                 f" (drawn in the moving Sample as {mframe})" if rigid else "")
        if getattr(args, "fill_empty_um", None) is not None:      # the radius in tissue µm -> pixels of this frame
            if getattr(args, "_fill_px_given", None) is None:
                args._fill_px_given = getattr(args, "fill_empty", None) is not None
            if args._fill_px_given:
                raise UserFixableError("give --fill-empty (pixels) or --fill-empty-um (tissue µm), not both")
            args.fill_empty = float(args.fill_empty_um) * float(expansion or 1.0) / frame.scale
        for item, suffix in items:
            png = f"{out}.{tag}.{suffix}.png" if tag else f"{out}.{suffix}.png"
            info = draw_one(ds, item, mframe, png)
            if info is None or tools.is_dry_run():
                continue
            if rigid:
                info["rigid"] = rigid_to_fixed(png, mframe, frame, rigid, fill=getattr(args, "fill_empty", None),
                                               fill_dim=getattr(args, "fill_dim", 0.5))
                if "fill" in info["rigid"]:
                    info["fill"] = info["rigid"].pop("fill")
                info["rigid"]["file"] = str(rigid)
            place = orient.place(frame.xmin, frame.ymin, frame.scale, frame.width, frame.height)
            oriented = False
            grow = info.pop("_grow", None)      # draw factors --grow: disks painted over the map (raw frame grid)
            if grow is not None and rigid:
                raise UserFixableError("--grow is not available with --rigid")
            if mask is not None and getattr(args, "fill_empty", None) and not rigid:
                # before the display fill, so that no colour from outside the polygon is spread into it; the mask
                # is applied again below, on the finished image, which removes what the fill spread outwards
                apply_mask(png, mask["geom"], frame, _background_rgb(info))
            if getattr(args, "fill_empty", None) and not rigid:
                if not place.identity and not orient.exact:
                    # free rotation: move the drawn pixels onto the rotated grid (no resampling), then fill there,
                    # so every molecule is one round dot of its own colour and none is dropped or doubled
                    inside = place.scatter_png(png)
                    oriented = True
                    info["fill"] = fill_empty(png, args.fill_empty, args.fill_dim, inside=inside,
                                              applied="after a free rotation: drawn pixels re-projected onto the "
                                                      "rotated grid (forward mapping, no resampling), then filled")
                else:
                    info["fill"] = fill_empty(png, args.fill_empty, args.fill_dim)
            if grow is not None:     # (a free rotation with a fill has oriented the map already: disks follow it)
                _apply_grow(png, info, grow, frame, mask, expansion, place=place if oriented else None,
                            applied=("after the display fill, " if info.get("fill") else "")
                            + ("on the rotated map (the disks drawn in the frame, then rotated, nearest "
                               "neighbour), before outlines and scale bar" if oriented else
                               "before orientation, outlines and scale bar"))
            if not place.identity and not oriented:
                place.apply_png(png)
            if mask is not None:
                # on the image as displayed: the polygon (Catalog µm; fixed-Sample µm with --rigid) is mapped
                # through the same µm -> pixel map as the image, so any --orient / --rotate-deg is honoured
                info["mask_roi"] = dict(apply_mask(png, mask["geom"], place, _background_rgb(info)),
                                        file=mask["file"], names=mask["names"], hashes=mask["hashes"],
                                        rule=MASK_RULE)
                if not info["mask_roi"]["n_pixels_inside"]:
                    info["mask_roi"]["warning"] = (
                        f"--mask-roi {' + '.join(mask['names'])} does not overlap this frame ({frame}): the image "
                        "is all background. Check --bbox / --roi against the polygon (both in the Catalog's um)")
                    log.warning("%s", info["mask_roi"]["warning"])
            if args.outline and (rois or mask is not None):
                add_outline(png, rois or mask["rois"], place, args.outline, args.outline_width)
            if args.scalebar:
                lpx = scalebar_label_px(place.size, bar_pt, print_mm) if bar_pt is not None else None
                add_scalebar(png, frame, args.scalebar, label=not args.no_scalebar_label, expansion=expansion,
                             label_px=lpx)
                info["scalebar"] = {"tissue_um": args.scalebar, "units": scalebar_units(args.scalebar, expansion)}
                if lpx is not None:
                    info["scalebar"].update(
                        label_px=lpx, label_pt=round(scalebar_label_pt(lpx, place.size[0], print_mm), 3),
                        label_pt_requested=bar_pt, print_width_mm=print_mm)
            info.update(frame=dict(frame.describe(), orient=place.describe()),
                        roi=tag or (rois[0].name if len(rois) == 1 else None))
            if rigid:
                info["frame"]["drawn_frame"] = mframe.describe()
            if expansion != 1:
                info["frame"]["tissue_um_per_px"] = tissue_um_per_px(frame, expansion)
                info["frame"]["expansion"] = expansion
            infos.append(info)
            outputs.append(png)
            extra = {"kind": info.get("kind"), "layer": info.get("layer")}
            if frame.given is not None:      # the box as given; `bounds` is the frame drawn (snapped to the grid)
                extra["bbox_given"] = info["frame"]["bbox_given"]
            if info.get("fill"):
                extra["fill"] = {k: info["fill"][k] for k in ("radius_px", "dim")}
            if rigid:
                extra["rigid"] = {"file": str(rigid), "frame": "fixed Sample µm (bounds, um_to_px)",
                                  "moving_sample": ds.sample, **{k: info["rigid"][k] for k in
                                                                 ("rigid", "draw_args", "residual_px")}}
            extra.update(info.pop("sidecar", None) or {})
            if info.get("mask_roi"):
                extra["mask_roi"] = info["mask_roi"]
            if info.get("scalebar"):   # the image carries its own bar: `plot panel` then adds none on it
                extra["scalebar"] = info["scalebar"]
            if expansion != 1:
                # um_per_px in the sidecar stays in Catalog units (what orient reads); readers that draw a tissue-µm
                # scale bar (plot panel) divide by `expansion` or use tissue_um_per_px.
                extra.update(expansion=expansion, tissue_um_per_px=tissue_um_per_px(frame, expansion),
                             um_per_px_units="catalog")
            outputs.append(orientmod.write_sidecar(png, place, _jsonable(extra)))
    if tools.is_dry_run():
        cmds = tools.commands_run()
        echo("\n".join(cmds))
        return {"dry_run": True, "commands": cmds, "frames": [dict(f.describe(), roi=t) for t, f, _, _ in frames]}
    legend_path = None
    legend = [r for i in infos for r in i.pop("legend", [])]
    if legend:
        legend_path = f"{out}.{kind}.legend.tsv"
        write_tsv(pd.DataFrame(legend), legend_path)
        outputs.append(legend_path)
    routes = sorted({i["molecule_route"] for i in infos if i.get("molecule_route")})
    ds_routes = [r for r in routes if r in M.ROUTES]
    inputs = {"dataset": ds.provenance_record(route=ds_routes[0] if len(ds_routes) == 1 else None),
              "routes": routes, "model": ds.model, "cell_model": ds.cell_model,
              "expansion": {k: v for k, v in ds.expansion_info.items() if k != "warning"},
              "rois": [{"name": r.name, "hash": roimod.roi_hash(r), "file": str(r.source) if r.source else None}
                       for _, _, _, rs in frames for r in rs]}
    if rigid:
        inputs["rigid"] = str(rigid)
    if getattr(args, "molecules", None):
        inputs["molecules"] = {"file": str(M.saved_files(args.molecules)[0])}
    if mask is not None:
        inputs["mask_roi"] = {"file": mask["file"], "rule": MASK_RULE,
                              "rois": [{"name": n, "hash": h} for n, h in zip(mask["names"], mask["hashes"])]}
    params = {k: v for k, v in vars(args).items() if k not in ("func",) and not k.startswith("_")
              and not (k in STRETCH_DESTS and v is None)}
    params["elapsed_s"] = round(time.time() - t0, 2)
    infos = _jsonable(infos)
    prov = tools.write_provenance(out, kind=kind, inputs=inputs, outputs=outputs, params=params,
                                  notes={"images": infos})
    lines = []
    for i in infos:
        w, h = i["frame"]["orient"]["size"]
        if expansion != 1:
            res = (f"{i['frame']['tissue_um_per_px']:g} tissue um/px, {expansion_note(expansion)} "
                   f"({i['frame']['scale']:g} Catalog units/px)")
        else:
            res = f"{i['frame']['scale']:g} um/px"
        how = str(i.get("route"))
        if i.get("pixel_mode") == "majority":
            how += "; the majority label of each pixel"
        if i.get("mask_roi"):
            how += f"; only inside {' + '.join(i['mask_roi']['names'])}"
        if i.get("grow"):
            how += f"; {grow_note(i['grow']['labels'], short=True)}"
        if i.get("stretch"):
            how += f"; {i['stretch']['note']}"
        lines.append(f"{i['path']}  {w}x{h} px at {res}  ({i.get('layer') or i.get('kind')}; {how})")
        if (i.get("mask_roi") or {}).get("warning"):
            lines.append(f"  WARNING: {i['mask_roi']['warning']}")
        if (i.get("grow") or {}).get("warning"):
            lines.append(f"  WARNING: {i['grow']['warning']}")
    if legend_path:
        lines.append(f"legend      {legend_path}")
    if prov:
        lines.append(f"provenance  {prov}")
    if not infos:
        lines.append("no image drawn")
    echo("\n".join(lines))
    return {"draw": kind, "dataset": ds.name, "sample": ds.sample, "images": infos, "expansion": expansion,
            "outputs": [str(o) for o in outputs], "legend": legend_path,
            "provenance": str(prov) if prov else None}


def run_factors(args):
    hexes, tables = split_colors(args.colors)
    ch = _int_list(args.channels)
    grow, grow_order = parse_grow(getattr(args, "grow", None), getattr(args, "grow_order", None),
                                  getattr(args, "grow_min", 1))
    if grow and getattr(args, "rigid", None):
        raise UserFixableError("--grow is not available with --rigid: draw the moving Sample without --grow, or "
                               "draw it in its own frame")
    groups = None
    if getattr(args, "groups", None):
        if ch or hexes or tables or args.others or args.others_as_background:
            raise UserFixableError("--groups colours every label by its group: drop --channels/--colors/--others")
        groups = grpmod.load_groups(args.groups)
    mode = lambda: pixel_mode_for(args.pixel_mode, args.top_only, args.island_smooth,  # noqa: E731
                                  args.others_as_background)
    st = stretch_spec(args, blended=lambda: mode() == "blend",
                      why="this map is drawn with one label colour per molecule or pixel (--top-only, --pixel-mode "
                          "top or majority, --island-smooth or --others-as-background), exactly as the key shows it. "
                          "Use --pixel-mode blend (the default) without those options, or drop --stretch")

    def what(ds):
        lays = laymod.resolve_many(ds, args.layers)
        _check_overrides(tables, lays)
        return [(ly, M.safe_name(ly.id)) for ly in lays]

    def one(ds, ly, fr, png):
        ctab, legend = (group_colors(groups, ly, args.group_background) if groups is not None
                        else (layer_override(tables, ly.id), None))
        info = draw_factors(ds, ly, fr, png, top_only=args.top_only, channels=ch, colors=hexes,
                            island_smooth=args.island_smooth, fill_empty_islands=args.fill_empty_islands,
                            min_prob=args.min_prob, source=args.source, refresh=args.refresh,
                            color_table=ctab, others=args.others, saved=args.molecules,
                            pixel_mode=args.pixel_mode, others_as_background=args.others_as_background,
                            grow=grow, grow_min=getattr(args, "grow_min", None) or 1, grow_order=grow_order)
        if info is not None and legend is not None:
            info["legend"] = group_legend_extra(
                groups, ly, [{"image": Path(png).name, "layer": ly.id, "K": k, "name": g, "color": h}
                             for k, g, h in legend])
            info["groups"] = str(groups.source)
        return _stretch_png(png, info, st)
    return _run(args, what, one)


def run_genes(args):
    genes = _gene_list(args.genes)
    return _run(args, lambda ds: [(genes, "genes")], lambda ds, g, fr, png: draw_genes(
        ds, g, fr, png, colors=args.colors, density_background=args.density_background,
        background_max=args.background_max, density_quantile=args.density_quantile, refresh=args.refresh,
        source=args.source, saved=args.molecules))


def run_cells(args):
    unl = None if str(args.unlabeled).lower() == "none" else args.unlabeled
    hexes, tables = split_colors(args.colors)
    if hexes:
        raise UserFixableError("draw cells --colors takes LAYER:TSV only")
    groups = None
    if getattr(args, "groups", None):
        if tables:
            raise UserFixableError("--groups colours every cluster by its group: drop --colors")
        groups = grpmod.load_groups(args.groups)

    def what(ds):
        cid = ds.cell_entry(None)["id"]   # --cell-model, else the only cell model (several: AmbiguousError)
        return [(cid, f"{M.safe_name(cid)}-cells")]
    return _run(args, what, lambda ds, c, fr, png: draw_cells(
        ds, fr, png, cell_model=c, opacity=args.opacity, edges=args.edges, edge_width_um=args.edge_width,
        unlabeled=unl, refresh=args.refresh, grow_um=args.grow,
        color_table=layer_override(tables, f"{c}-cell", c), groups=groups, group_background=args.group_background))


def _all_samples(args):
    """Sample keys for --sample all (every Sample of a Multi-sample dataset), else [the --sample given]."""
    if (args.sample or "").lower() != "all":
        return [args.sample]
    try:
        ds = open_from_args(args, sample=None)
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or e.choices is None:
            raise
        return list(e.choices)
    return list(ds.samples)


def _vmax_arg(v):
    if v is None or str(v).strip().lower() == "auto":
        return None
    try:
        f = float(v)
    except ValueError:
        raise UserFixableError(f"--vmax must be 'auto' or a number, got {v!r}") from None
    if not (math.isfinite(f) and f > 0):
        raise UserFixableError(f"--vmax must be > 0, got {v!r}")
    return f


def run_hex_heat(args):
    """`draw hex --heat K`: every Sample drawn (one, or all with --sample all) at one µm/px, one vmax for all."""
    import copy
    if args.soft or args.colors:
        raise UserFixableError("--heat colours one factor's posterior: drop --soft/--colors")
    if stretch_spec(args) is not None:
        raise UserFixableError("--heat has its own brightness rule (--vmax): drop --stretch")
    k = int(args.heat)
    fixed_vmax = _vmax_arg(args.vmax)
    multi = (args.sample or "").lower() == "all"
    samples = _all_samples(args)
    bbox = _frame_bbox(args)

    def drawn_frames(ds, scale):
        """The frames the hexagons are read in (the moving Sample's frames with --rigid)."""
        if getattr(args, "rigid", None):
            return [mf for _, _, mf, _ in rigid_frames(ds, args.rigid, args.roi, bbox, args.pad, scale)]
        return [fr for _, fr, _ in frames_for(ds, args.roi, bbox, args.pad, scale)]

    plan = []                     # (sample, ds, model, frames)
    for s in samples:
        ds = open_from_args(args, sample=s)
        mid = canonical_model_id(args.model) if args.model else hex_model(ds)
        if not 0 <= k < ds.n_factors(mid):
            raise UserFixableError(f"--heat {k}: '{mid}' has factors 0..{ds.n_factors(mid) - 1}")
        plan.append((s, ds, mid, drawn_frames(ds, args.scale)))
    scale = args.scale
    if scale is None and len(plan) > 1:
        scale = max(fr.scale for _, _, _, frs in plan for fr in frs)    # every Sample at one magnification
        log.info("--sample all: every Sample at %g um/px (the coarsest automatic scale among them)", scale)
    vmax, quant = fixed_vmax, {}
    if fixed_vmax is None:
        values = {}
        for s, ds, mid, frs in plan:
            if scale is not None and any(abs(fr.scale - scale) > 1e-12 for fr in frs):
                frs = drawn_frames(ds, scale)
            values[ds.sample] = np.concatenate([heat_values(ds, fr, k, model=mid, radius=args.radius,
                                                            refresh=args.refresh, source=args.source)
                                                for fr in frs] or [np.zeros(0)])
        vmax, quant = heat_vmax(values)
        log.info("--vmax auto: %g (per-Sample %.0f%% quantiles: %s)", vmax, HEAT_QUANTILE * 100,
                 ", ".join(f"{s} {v:.3f}" if v is not None else f"{s} -" for s, v in quant.items()))
    results = []
    for s, ds, mid, _ in plan:
        a = copy.copy(args)
        a.sample, a.scale = ds.sample, scale
        if multi:
            a.out = f"{args.out}.{M.safe_name(ds.sample)}"
        results.append(_run(a, lambda d, mid=mid: [(mid, f"{M.safe_name(mid)}-hex-heat-{k}")],
                            lambda d, m, fr, png: draw_hex_heat(d, fr, png, k, vmax, model=m, radius=args.radius,
                                                                refresh=args.refresh, source=args.source)))
    if tools.is_dry_run():
        return results[0] if not multi else {"dry_run": True, "results": results}
    mid = plan[0][2]
    lay = laymod.resolve(plan[0][1], mid)
    name = lay.names.get(k, str(k)) if lay.names else str(k)
    stem = f"{tools.ensure_parent(args.out)}.{M.safe_name(mid)}-hex-heat-{k}"
    cbar = heat_colorbar(f"{stem}.colorbar.png", vmax, f"factor {k} {name}: hexagon posterior")
    caption = heat_caption(mid, k, name, vmax, quant, fixed_vmax is None, len(plan))
    cap = Path(f"{stem}.caption.md")
    cap.write_text(caption)
    heat = {"factor": k, "name": name, "model": mid, "vmax": vmax, "vmax_rule": "auto" if fixed_vmax is None
            else "--vmax", "quantiles": quant, "colorbar": cbar, "caption": str(cap), "caption_text": caption,
            "not_cartoscope_heatmap": HEAT_NOT_CARTOSCOPE}
    echo(f"heat        factor {k} ({name}), vmax {vmax:g}\ncolour bar  {cbar}\ncaption     {cap}")
    if not multi:
        return dict(results[0], heat=heat, outputs=results[0]["outputs"] + [cbar, str(cap)])
    return {"draw": "hex", "heat": heat, "samples": [r["sample"] for r in results], "results": results,
            "outputs": [o for r in results for o in r["outputs"]] + [cbar, str(cap)]}


def run_hex(args):
    if getattr(args, "heat", None) is not None:
        return run_hex_heat(args)
    if str(getattr(args, "vmax", "auto")).lower() != "auto":
        raise UserFixableError("--vmax needs --heat K")
    hexes, tables = split_colors(args.colors)
    if hexes:
        raise UserFixableError("draw hex --colors takes LAYER:TSV only")
    st = stretch_spec(args, blended=bool(args.soft),
                      why="without --soft every hexagon is drawn in its top factor's colour, exactly as the key "
                          "shows it. Add --soft (a P-weighted blend), or drop --stretch")

    def what(ds):
        mid = hex_model(ds)
        _check_overrides(tables, [laymod.resolve(ds, mid)])
        return [(mid, f"{M.safe_name(mid)}-hex")]
    return _run(args, what, lambda ds, m, fr, png: _stretch_png(png, draw_hex(
        ds, fr, png, model=m, top_only=not args.soft, radius=args.radius, refresh=args.refresh,
        color_table=layer_override(tables, m), source=args.source), st))


def run_raster(args):
    names = _gene_list(args.raster)
    if not names:
        raise UserFixableError("no raster given (--raster dapi,t12-f48)")
    return _run(args, lambda ds: [(n, f"{M.safe_name(n)}-raster") for n in names], lambda ds, n, fr, png: draw_raster(
        ds, n, fr, png, zoom=args.zoom, resample=args.resample, background=args.background))


def run_molecules(args):
    hexes, tables = split_colors(args.colors)
    ch = _int_list(args.channels)
    genes = _gene_list(args.genes) if args.genes else []
    if ch and genes and hexes:
        raise UserFixableError("--colors HEX,..: give it for --channels or for --genes, not both in one run")
    if args.density_quantile is not None and not 0 < args.density_quantile <= 1:
        raise UserFixableError("--density-quantile must be in (0, 1]")
    unl = None if str(args.unlabeled).lower() == "none" else args.unlabeled
    pu, edge = args.point_um, 0.0
    if pu is not None:
        if pu <= 0:
            raise UserFixableError(f"--point-um must be > 0 um, got {pu:g}")
        if args.density or args.alpha_by_density or args.fill_empty or getattr(args, 'fill_empty_um', None):
            raise UserFixableError("--point-um draws each point as its own disc: drop --density / --alpha-by-density "
                                   "/ --fill-empty (they work per pixel)")
        if args.point_edge is not None:
            edge = float(args.point_edge)          # < 0: auto, resolved against the frame's scale
        colmod.hex_to_rgb(args.background_color)
    elif args.point_edge is not None or args.background_color != "#000000":
        raise UserFixableError("--point-edge / --background-color need --point-um")
    state = {}

    def what(ds):
        lays = laymod.resolve_many(ds, args.layers) if (args.layers or not (genes or args.density)) else []
        _check_overrides(tables, lays)
        if args.molecules:
            state["route"] = M.SAVED_ROUTE        # genes are checked against the saved table (read_saved)
        else:
            state["route"] = M.choose_source(ds, lays, args.source)   # one Route for every map of the run
            if genes:
                check_genes(ds, genes, state["route"])   # unknown gene -> UserFixableError with suggestions
        state["lays"] = lays
        return ([(("layer", ly), f"{M.safe_name(ly.id)}-molecules") for ly in lays]
                + ([(("genes", genes), "genes-molecules")] if genes else [])
                + ([(("density", None), "density-molecules")] if args.density else []))

    def one(ds, item, fr, png):
        if state.get("frame") is not fr:      # one point set per frame, shared by all its maps
            state.update(frame=fr, pts=None)
            # gene-only maps load only the listed genes, unless a density (map, grey background or alpha) needs
            # every point
            full = state["lays"] or args.density or args.density_background or args.alpha_by_density
            state["pts"] = molecule_points(ds, fr, state["lays"], genes=None if full else genes,
                                           jitter=args.jitter, seed=args.seed, expand=not args.no_expand,
                                           refresh=args.refresh, point_um=pu, source=state["route"],
                                           saved=args.molecules)
        return draw_molecules(ds, item, fr, png, state["pts"], channels=ch,
                              colors=hexes if (ch or item[0] == "genes") else None, others=args.others,
                              color_table=layer_override(tables, item[1].id) if item[0] == "layer" else None,
                              unlabeled=unl, alpha_by_density=args.alpha_by_density, density_max=args.density_max,
                              density_quantile=args.density_quantile, cmap=args.cmap,
                              density_background=args.density_background, background_max=args.background_max,
                              point_um=pu, point_edge_um=edge, background_color=args.background_color)
    return _run(args, what, one)
