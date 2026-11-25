"""`cartoagent roi make|detect|show`: write ROIs from coordinates, auto-detect ROIs from factor density, and
draw ROIs (outlines + names) on a factor map.

Coordinates are µm in the Catalog frame. ROI files are CartoScope single-ROI wrappers that punkst, pmpoint and
CartoScope all read (cartoagent.roi); several ROIs also go into one FeatureCollection (`<out>.rois.geojson`).
cartoagent commands read that file as one ROI per feature (features sharing a name are merged into one ROI):
extract, raster, composition, crosstab, pseudobulk, sankey, compare-models, draw and roi show each take every
ROI in it, while de, markers and `roi make --from` (without --from-name) need a file holding exactly one ROI and
refuse it, so pass them the per-ROI files. punkst run directly on the file reads the union of all its ROIs.

detect: the steps are DETECT_STEPS below (also in `cartoagent roi detect --help`).

Molecule Route (detect, show; docs/adr/0010): --source auto (default) reads a local Run directory's FICTURE2
output when it has the files (detect: molecules.load_decode, the fic molecule table; window fields: the run's
results.tsv.gz hexagons or tiled molecules), pmtiles forces the Catalog (reproduces the public ROIs), fic exits 4
when the fic Route is unavailable. The Route is recorded in the provenance (inputs.dataset.route).

Overview maps (detect, show): the factor map behind the outlines comes from
 - punkst: `punkst draw-pixel-factors --result-set i` on the genes_all export of the drawn region (the same
   cached export detect reads), or, on the fic Route, `punkst draw-pixel-factors --in <decode> --binary --filter`
   on the decode's own .bin (ported from miniagent commands/roi.py, route bin); needed to highlight factors (-k)
   or recolour them (--colors);
 - raster: the model's own pixel raster PMTiles of the Catalog (what CartoScope shows), resampled with
   go-pmtiles + PIL; no molecules are read, so whole-Sample overviews are fast.
 --map auto (default) uses the raster when the model has one and nothing is highlighted or recoloured.
ROI names are placed next to their outlines (above, else below/right/left; never over another ROI or a
label already placed; large ROIs first).

make --ring: a control ring around the --from ROI(s): the annulus between GAP and OUTER µm, optionally kept to the
hexagons whose top factor is one of --within-factors of --within-layer (roi.ring_roi). It never touches the source;
the reported min_distance is measured on the written file, which rounding and the punkst nudge can bring up to
~0.3 µm closer than GAP.

detect --shape window: the best --top non-overlapping --size W,H µm fields (rect ROIs) where target factors (hexagon
posteriors) or target genes (co-enrichment) are strongest; WINDOW_STEPS below. With --roi the windows are searched
inside each region (shrunk by --erode, at least --min-inside of the window inside); --score molecules scores the soft
mass of the -k factors among the window's molecules (every molecule of the box a window can reach, on either Route)
on a --grid µm grid slid by --step-um (_window_search; ported from the miniagent zoom-window pick).

show --highlight: the named ROIs in distinct colours (red first), every other ROI pale.

Outputs: make: <out>.geojson (one ROI) or <out>.<name>.geojson each + <out>.rois.geojson; detect:
<out>.rois.tsv (roi_id kind cx cy radius area score n_molecules factors genes target_mass min_frac sigma),
<out>.rois.geojson, <out>.<roi_id>.geojson (one per ROI), <out>.overview.png, <out>.factors.tsv (marker
picking table); detect --shape window: <out>.rois.tsv (WINDOW_COLS of cartoagent.roi), the same GeoJSON files and
overview, under <out>.<sample> for each Sample with --sample all; show: <out>.overview.png.
Provenance: <out>.rois.provenance.json / <out>.overview.provenance.json.
"""

import argparse
import logging
import tempfile
import textwrap
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import colors as colmod, layers as laymod, molecules as M, orient as orientmod, params, roi as roimod
from cartoagent import tools
from cartoagent import figure_commands as FC
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo
from cartoagent.colors import layer_override, split_colors
from cartoagent.dataset import open_from_args
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.plugins import register_subcommands
from cartoagent.roi import SHAPE_DEFAULTS, detect, parse_bbox
from cartoagent.tsv import read_header, write_tsv

SHAPES = tuple(SHAPE_DEFAULTS) + ("window",)
WINDOW_SCORES = ("hexagons", "molecules")
RING_COLOR = "#B0B0B0"
HIGHLIGHT_COLORS = ("#d62728", "#1f77b4", "#2ca02c", "#9467bd", "#8c564b", "#e377c2")   # red first
PALE = "#d9d9d9"

log = logging.getLogger("cartoagent")

MAP_SOURCES = ("auto", "punkst", "raster")
SOURCE_HELP = ("where to read the molecules from: auto (default: a local Run directory's FICTURE2 output when it "
               "has the files, else the Catalog's PMTiles), pmtiles (the Catalog's PMTiles; reproduces the public "
               "ROIs), fic (only the FICTURE2 output; exit 4 when it is missing)")

DETECT_STEPS = """\
 1. target factors: --factors, and/or --marker-genes. Each marker gene votes for the factor that holds the
    largest share of its model-matrix weight; a voted factor is kept when it holds at least --pick-min-share of
    the markers' weight (shares averaged over genes). With --target genes no factor is picked: the
    --marker-genes themselves are the target (model-free; use it when the ROIs will be used to compare models).
 2. molecules of one decode layer (molecules.load_decode: punkst export-pmtiles of the Catalog's genes_all
    PMTiles, or the fic molecule table of a local Run directory; whole Sample or --bbox plus a margin); per
    molecule, target mass = sum of P over the top-3 slots whose K is a target (--target genes: 1 for a molecule
    of a marker gene, else 0).
 3. rasterize total and target mass on a --grid µm grid, gaussian-smooth both (--sigma µm),
    target fraction = smoothed target / smoothed total.
 4. mask = fraction >= --min-frac and smoothed density >= --min-density molecules/µm²; 8-connected components;
    components smaller than a circle of radius --min-radius/2 are dropped.
 5. circle: equal-area circle per component; overlapping circles are merged and refit on the union of their
    components. blob: union of the component's grid cells, closed and simplified by one grid step, holes filled;
    overlapping blobs are merged.
 6. grow by --pad µm, then keep ROIs whose equal-area radius minus the pad is in [--min-radius, --max-radius]
    and whose target mass (molecules inside the final ROI) is >= --min-mass.
 7. score = target mass / molecules inside the ROI. ROIs are numbered by descending score.
"""


WINDOW_STEPS = """\
 --shape window (fields of a fixed size, e.g. for magnified views; ported from carto-ops ms_hex_pick / field_pick):
 1. a grid of --step-um µm over the Sample (or --bbox); a window spans --size W,H µm (rounded up to grid cells).
 2. factors (-k and/or -g picking, as above): per window, the mean over its hexagons (the model's hexagon PMTiles)
    of the summed posterior of the target factors. With --within-factors, only hexagons whose top factor (the
    target factors excluded) is one of those host factors count, and a window needs at least --min-host of its
    hexagons kept (halved down to 0.02 when no window reaches it; the value used is recorded).
    genes (--target genes -g G1,G2): per window, the mean over genes of min(log((c + 1) / (E + 1)), log(--max-ratio)),
    c = the gene's molecules in the window, E = its Sample total x the window's share of the grid cells holding
    molecules.
 3. windows whose tissue (hexagons, or grid cells holding molecules) is below --min-tissue x the fullest window's
    are skipped.
 4. greedy picks: the best window (equal scores: the one with more kept hexagons, or more tissue), then the best
    one that does not overlap it, up to --top. Each ROI is the
    W x H rectangle centred on its window, with score, section_mean (factors: the Sample's mean summed posterior;
    genes: the mean score of the windows that pass the tissue gate) and kept_share (share of the window's
    hexagons that --within-factors kept; 1 without it).
 Inside a region (--roi ROI.geojson; ported from the miniagent zoom-window pick):
 5. the region is shrunk by --erode µm; the grid origin is a multiple of --step-um, so the windows of every
    region lie on one lattice. A window is eligible only when at least --min-inside (default 0.99) of its grid
    cells have their centre inside the shrunk region. The tissue gate (--min-tissue, default 0 with --roi) is
    measured against the fullest eligible window. --top windows are picked per ROI (columns region, inside).
 6. --score molecules (-k factors only): the molecules of the box a window can reach (the region's box, widened
    by the part of a window that --min-inside lets lie outside; read on either Route, like the molecules of
    composition and crosstab) are counted on a --grid µm grid (default 4; --size must be a whole number of grid
    cells) and the window slides by --step-um (default 2 grid cells). Every molecule of a window counts, also
    the few outside the region. score = soft mass of the -k factors (count x P over the top-3
    labels) / molecules in the window; columns molecules and share_<K> (each -k factor, and --report-factors,
    which are reported but not scored); section_mean = the factors' share among all the region's molecules. The
    window is chosen by the -k factors alone, so a partner label shown with --report-factors cannot make the
    choice circular.
"""

DETECT_EXAMPLE = """\
example (the best 200 x 200 µm window of factor 12 inside a region shrunk by 25 µm, scored on molecules):
  cartoagent roi detect -d DS -k 12 --shape window --size 200,200 --roi REGION.geojson --erode 25 --score molecules --grid 4 --step-um 8 --top 5 -o OUT
"""


# ---------------------------------------------------------------- parser

def register(subparsers):
    sub = add_group(subparsers, "roi", help="make, auto-detect and show ROIs (CartoScope GeoJSON)",
                    description="ROI utilities: make (circles, rectangles, polygons, or a renamed copy), detect "
                                "(auto-detect ROIs where target factors or genes dominate: circles, blobs or "
                                "fixed-size windows), show (ROI outlines and names on the factor map of a Sample), "
                                "from-cells (one ROI per segmented cell), from-hex (one ROI per hexagon label), pack "
                                "(many ROIs fitted into one CartoScope Bookmark), concordance (how labelled ROIs "
                                "cover a partition), review (per-cell review sheets and verdicts), export (ROI files "
                                "packaged for a collaborator) and from-bookmark (the ROIs of a saved CartoScope "
                                "Bookmark, opt-in). ROI files load in CartoScope, punkst and pmpoint.")

    m = sub.add_parser(
        "make", help="circle / rectangle / polygon ROIs from coordinates, or a renamed copy -> CartoScope GeoJSON",
        description="Write CartoScope-format ROI GeoJSON from coordinates in µm (the Catalog frame), or copy an "
                    "existing ROI file (--from) under a new name (--name: the title tables and plots show), "
                    "optionally grown or shrunk (--buffer). One ROI: <out>.geojson; several: <out>.<name>_<i>.geojson "
                    "each + <out>.rois.geojson (a FeatureCollection of all of them: extract, composition, "
                    "crosstab, pseudobulk, draw and the other --roi commands read it as one ROI per feature; "
                    "de and markers refuse it and need the per-ROI files). --ring writes a control ring around "
                    "the --from ROI(s) instead.")
    add_output_args(m)
    add_dataset_args(m, model=False, roi=False, required=False)
    m.add_argument("--circle", nargs=3, type=float, action="append", default=[], metavar=("CX", "CY", "R"),
                   help="circle centre and radius in µm (repeatable); written as a 72-gon")
    m.add_argument("--rect", "--box", nargs=4, type=float, action="append", default=[], dest="rect",
                   metavar=("XMIN", "YMIN", "XMAX", "YMAX"), help="rectangle in µm (repeatable)")
    m.add_argument("--polygon", action="append", default=[], metavar="X,Y X,Y X,Y ...",
                   help="polygon from at least 3 vertices in µm, one quoted argument (repeatable), e.g. "
                        "--polygon '100,100 300,120 250,300'; the ring is closed for you")
    m.add_argument("--from", dest="from_file", metavar="FILE",
                   help="copy the ROI in FILE under --name. FILE: a CartoScope export, any GeoJSON form, the browser "
                        "download (downloadRoisGeojson; 'roi-bookmark-' ids lose the prefix) or a Playwright MCP "
                        "result saved to a file (plain or double-encoded); pick one of several with --from-name")
    m.add_argument("--from-name", help="with --from: the ROI to take from a file holding several")
    m.add_argument("--buffer", type=float, default=0.0, metavar="UM",
                   help="with --from: grow (> 0) or shrink (< 0) the copied ROI by UM µm")
    m.add_argument("--name", help="ROI name (one ROI) or name prefix (several; default: the --out file name)")
    m.add_argument("--color", default=None,
                   help=f"ROI outline colour (default {roimod.DEFAULT_COLOR}; with --from: the source's)")
    m.add_argument("--catalog-id", default=None,
                   help="CartoScope catalogId written into the file (CartoScope refuses an upload whose catalogId "
                        "differs from the loaded Dataset; with --from: the source's; with -d: the Catalog id; "
                        "default empty). The zoomLevel is the Catalog's when -d is given and catalog.yaml states "
                        "one, else 18")
    m.add_argument("--ring", metavar="GAP,OUTER",
                   help="with --from: a control ring, the tissue between GAP and OUTER µm from the source ROI(s) "
                        "(all of them, or --from-name). It never touches the source (GAP > 0; the written file "
                        "can sit up to ~0.3 µm closer than GAP after rounding, see min_distance). Holes are opened "
                        "by a 0.5 µm slit so punkst and pmpoint read the ring")
    m.add_argument("--within-layer", metavar="MODEL",
                   help="with --ring and -d: keep the ring to the hexagons of this model whose top factor is in "
                        "--within-factors (e.g. the same tissue type as around the source)")
    m.add_argument("--within-factors", metavar="K,K",
                   help="with --within-layer: the context factors (comma list of K); their hexagons are unioned "
                        "and smoothed by one hexagon pitch before the ring is cut")
    m.set_defaults(func=run_make)

    d = sub.add_parser(
        "detect", help="auto-detect ROIs where target factors dominate (circles, blobs or fixed-size windows)",
        description=textwrap.fill(
            "Detect ROIs where target factors dominate the molecules of one decode layer of a Sample: smoothed "
            "target-factor fraction above a threshold, connected components, circles or blobs, size and mass "
            "filters. Target factors come from --factors and/or --marker-genes. Restrict to --bbox for a quick "
            "look: the whole Sample streams every molecule once (cached afterwards). Defaults depend on --shape: "
            + "; ".join(f"{k}: " + ", ".join(f"{a}={b}" for a, b in v.items()) for k, v in SHAPE_DEFAULTS.items())
            + ". Every step is a parameter, recorded in provenance:", 110) + "\n\n" + DETECT_STEPS + "\n"
        + WINDOW_STEPS, epilog=DETECT_EXAMPLE,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_dataset_args(d, roi=False)
    for a in d._actions:   # --sample all: only window fields, one run per Sample
        if "--sample" in a.option_strings:
            a.help += "; with --shape window, 'all' picks windows on every Sample (outputs <out>.<sample>.*)"
    add_output_args(d)
    params.add_params_arg(d)
    d.add_argument("--layer", "--layers", "-l", dest="layer",
                   help="decode layer (a factor model or a cell model decoded per pixel; default: the model)")
    d.add_argument("--factors", "-k", help="comma list of target factor ids (K)")
    d.add_argument("--marker-genes", "-g", help="comma list of marker genes; picks the target factors from the "
                                               "model matrix (table in <out>.factors.tsv)")
    d.add_argument("--target", choices=("factors", "genes"), default="factors",
                   help="factors (default): the target is the factors given or picked by marker genes; genes: the "
                        "molecules of --marker-genes themselves, with no model involved (fair ROIs for comparing "
                        "models; the layer only supplies the molecules and the overview map)")
    d.add_argument("--pick-min-share", type=float, default=None,
                   help="with -g and factor targets: min gene-averaged weight share for a marker-voted factor "
                        "(default 0.1)")
    d.add_argument("--shape", choices=SHAPES, default="circle",
                   help="circle: compact structures (e.g. glomeruli); blob: irregular ones (e.g. infiltrates); "
                        "window: the best --top fields of --size W,H µm (see the window steps below)")
    d.add_argument("--grid", type=float, default=None,
                   help="circle/blob: raster grid in µm (default 4). --shape window --score molecules: the grid "
                        "the molecules are counted on (default 4 µm; or roi.window_grid_um in --params); other "
                        "windows use --step-um as their grid")
    d.add_argument("--sigma", type=float, help="gaussian smoothing sd in µm (default: by --shape)")
    d.add_argument("--min-frac", type=float, help="min smoothed target-factor fraction (default: by --shape)")
    d.add_argument("--min-density", type=float, default=None,
                   help="circle/blob: min smoothed molecule density per µm² (default 0.05)")
    d.add_argument("--min-mass", type=float, help="min target mass (molecules x P) inside the ROI (default: by --shape)")
    d.add_argument("--min-radius", type=float, help="min equal-area radius in µm (default: by --shape)")
    d.add_argument("--max-radius", type=float, help="max equal-area radius in µm (default: by --shape; blob: none)")
    d.add_argument("--pad", type=float, help="grow ROIs by this many µm (default 0)")
    d.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm: detect only ROIs whose centre lies here (molecules "
                                  "are loaded with a margin, so ROIs near the edge stay whole)")
    d.add_argument("--name", default="roi", help="ROI id prefix: <name>_01, <name>_02 .. (default %(default)s)")
    d.add_argument("--color", default=roimod.DEFAULT_COLOR, help="ROI outline colour (default %(default)s)")
    d.add_argument("--catalog-id", help="CartoScope catalogId written into the ROI files (default: the Catalog id)")
    d.add_argument("--scale", type=float, help="overview µm per pixel (default: auto, <= 4000 px on the long side)")
    d.add_argument("--no-overview", action="store_true", help="skip the overview PNG")
    d.add_argument("--source", choices=M.SOURCES, default="auto", help=SOURCE_HELP)
    w = d.add_argument_group("--shape window")
    w.add_argument("--size", metavar="W,H",
                   help="window width and height in µm (required with --shape window; no default: the field a "
                        "figure needs depends on its panel and zoom)")
    w.add_argument("--top", type=int, default=None, metavar="N",
                   help="number of non-overlapping windows to pick (default 1)")
    w.add_argument("--within-factors", metavar="K,K",
                   help="factor scoring only: count only hexagons whose top factor, the target factors excluded, "
                        "is one of these host factors (e.g. a program inside one tissue compartment)")
    w.add_argument("--min-host", type=float, default=None,
                   help="with --within-factors: min share of a window's hexagons led by the host factors (no "
                        "default: carto-ops used 0.3, tuned on colon crypt and tumour views; or roi.window_min_host "
                        "in --params)")
    w.add_argument("--min-tissue", type=float, default=None,
                   help="skip windows whose tissue is below this share of the fullest window's (default 0.8, the "
                        "carto-ops ms_hex_pick / field_pick default; 0 with --roi, where the region keeps the "
                        "windows on tissue; or roi.window_min_tissue in --params)")
    w.add_argument("--step-um", type=float, default=None,
                   help="window grid step in µm (default 12; or roi.window_step_um in --params). Factor "
                        "scoring: the carto-ops ms_hex_pick step. Gene scoring: the same step by convention "
                        "(carto-ops field_pick scored genes on 50 µm bins; pass --step-um 50 to match it). "
                        "--score molecules: how far the window slides, a whole multiple of --grid (default two "
                        "grid cells, 8 µm on the 4 µm grid)")
    w.add_argument("--score", choices=WINDOW_SCORES, default=None,
                   help="what a factor window is scored on: hexagons (default: the mean summed posterior of the "
                        "target factors over the window's hexagons) or molecules (the soft mass of the -k factors "
                        "among the window's molecules / its molecules, counted on a --grid µm grid of the "
                        "molecule table of the --layer)")
    w.add_argument("--roi", "-r", action="append", default=None, metavar="ROI.geojson",
                   help="search for windows inside this region only (repeatable; a file holding several ROIs "
                        "searches each one, --top windows per ROI). A window counts only when --min-inside of it "
                        "lies inside the region (after --erode)")
    w.add_argument("--min-inside", type=float, default=None, metavar="SHARE",
                   help="with --roi: the share of a window's grid cells whose centre must lie inside the region "
                        "(default 0.99, almost entirely inside; or roi.window_min_inside in --params)")
    w.add_argument("--erode", type=float, default=None, metavar="UM",
                   help="with --roi: shrink the region by UM µm before searching, e.g. to keep windows off a "
                        "border drawn generously (default 0)")
    w.add_argument("--report-factors", metavar="K,K",
                   help="with --score molecules: also write the share of these labels per window (share_<K> "
                        "columns); they are reported only, never used to choose the window")
    w.add_argument("--max-ratio", type=float, default=None,
                   help="gene scoring: cap of each gene's observed / expected ratio (default 8, as in carto-ops "
                        "field_pick, so one dense gene cannot carry a window; or roi.window_max_ratio in --params)")
    w.add_argument("--gene-weights", metavar="W,W",
                   help="gene scoring: one weight per -g gene (default equal)")
    d.set_defaults(func=run_detect)

    s = sub.add_parser(
        "show", help="overview PNG of ROI outlines and names on the factor map of a Sample",
        description="Draw ROI outlines and names on the factor map of a whole Sample, a --bbox, or the ROIs' "
                    "bounding box (--zoom). Factors given with -k are drawn in their colours over the other "
                    "labelled pixels in --others, so black stays 'no molecules'. The map comes from punkst (the "
                    "molecules) or from the model's raster PMTiles (--map).",
        **FC.help_example("roi show"))
    add_dataset_args(s)
    add_output_args(s)
    s.add_argument("--layer", "--layers", "-l", dest="layer", help="decode layer to draw (default: the model)")
    s.add_argument("--factors", "-k", help="highlight these factors (comma list of K); the others are drawn in --others")
    s.add_argument("--others", default="#404040", metavar="COLOR|dim",
                   help="with -k: colour for every other labelled pixel (default %(default)s); 'dim' keeps the other "
                        "factors' own colours at 40%% brightness")
    s.add_argument("--zoom", action="store_true", help="draw only the bounding box of the ROIs (plus --pad)")
    s.add_argument("--pad", type=float, default=50.0, help="padding in µm around the ROIs with --zoom (default %(default)s)")
    s.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm to draw (default: the whole Sample)")
    s.add_argument("--scale", type=float, help="µm per pixel (default: auto, <= 4000 px on the long side, 2000 with --zoom)")
    s.add_argument("--title", help="figure title (default: Dataset/Sample, layer and factors); '' for none")
    s.add_argument("--no-labels", action="store_true", help="draw the outlines without ROI names")
    s.add_argument("--highlight", metavar="NAME[,NAME]",
                   help="draw these ROIs (by name) in distinct colours, red first, and every other ROI pale "
                        "(e.g. a candidate against the ROI it might merge with)")
    s.add_argument("--highlight-colors", metavar="HEX,..",
                   help="with --highlight: colours for the named ROIs in order (the rest from the default "
                        "order: " + ", ".join(HIGHLIGHT_COLORS) + ")")
    s.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV|HEX,HEX",
                   help="recolour the drawn layer from a K/hex table (`LAYER:TSV`, e.g. a `colors match` output or a "
                        "cartloader -rgb.tsv); a comma list of hex colours gives the -k factors' colours in order")
    s.add_argument("--map", dest="map_source", choices=MAP_SOURCES, default="auto",
                   help="factor map source: punkst (draw-pixel-factors on the molecules), raster (the model's raster "
                        "PMTiles; no highlighting or recolouring), auto (default: raster when the model has one and "
                        "nothing is highlighted or recoloured, else punkst)")
    s.add_argument("--source", choices=M.SOURCES, default="auto",
                   help="where a punkst map reads the molecules from: auto (default: the decode file in a local "
                        "Run directory's FICTURE2 output when it exists, else the Catalog's genes PMTiles), "
                        "pmtiles (the Catalog's PMTiles), fic (only the FICTURE2 output; exit 4 when it is "
                        "missing). The raster map always comes from the Catalog")
    orientmod.add_args(s)
    s.set_defaults(func=run_show)
    register_subcommands(sub, "cartoagent.commands._roi")


# ---------------------------------------------------------------- helpers

def _list(s):
    return [t.strip() for t in str(s).split(",") if t.strip()] if s else []


def parse_factors(s, n=None):
    """'3,5' -> [3, 5], checked against 0..n-1."""
    try:
        ks = [int(t) for t in _list(s)]
    except ValueError as e:
        raise UserFixableError(f"--factors must be comma-separated integers, got '{s}'") from e
    bad = [k for k in ks if k < 0 or (n is not None and k >= n)]
    if bad:
        raise UserFixableError(f"factor id(s) {bad} out of range 0..{(n or 0) - 1}")
    return ks


def parse_polygon(s):
    """'x,y x,y x,y' (µm) -> shapely Polygon (ring closed; validity checked when written)."""
    from shapely.geometry import Polygon
    try:
        pts = [tuple(float(v) for v in p.split(",")) for p in str(s).replace(";", " ").split()]
    except ValueError:
        pts = []
    if len(pts) < 3 or any(len(p) != 2 for p in pts):
        raise UserFixableError(f"--polygon needs at least 3 'x,y' vertices separated by spaces, got '{s}'")
    poly = Polygon(pts)
    if not poly.is_valid or poly.area <= 0:
        raise UserFixableError(f"--polygon '{s}' is not a simple polygon with an area (self-intersecting or flat)")
    return poly


def where(ds):
    """'Dataset/Sample' for titles; just the Dataset when it has a single Sample of the same id."""
    return ds.name if ds.sample in (ds.name, ds.id) else f"{ds.name}/{ds.sample}"


catalog_id = roimod.catalog_id    # kept here for callers that import it from this module


def parse_pair(s, flag, what):
    """'a,b' -> (float, float) for flags such as --ring GAP,OUTER and --size W,H."""
    try:
        v = [float(t) for t in _list(s)]
    except ValueError:
        v = []
    if len(v) != 2:
        raise UserFixableError(f"{flag} must be {what} (two numbers in µm), got '{s}'")
    return v[0], v[1]


def decode_layer(ds, layer):
    """The decode layer to detect on / draw: --layer, else the model; several models: AmbiguousError."""
    if layer is None:
        if ds.model is None:
            choices = [lid for lid in ds.layer_ids() if not lid.endswith("-cell")]
            raise AmbiguousError(f"{ds.name}/{ds.sample} has several models; pass --layer or --model "
                                 f"({', '.join(choices)})", choices=choices)
        layer = ds.model
    ly = laymod.resolve(ds, layer)
    if ly.kind != "decode":
        raise UserFixableError(f"--layer must be a decode layer (a factor model, or a cell model decoded per pixel), "
                               f"not '{ly.id}' ({ly.kind})")
    return ly


def ds_bounds(ds, bbox):
    """bbox clipped to the Sample bbox (the Sample bbox when bbox is None)."""
    full = tuple(ds.bbox())
    if bbox is None:
        return full
    b = (max(bbox[0], full[0]), max(bbox[1], full[1]), min(bbox[2], full[2]), min(bbox[3], full[3]))
    if b[0] >= b[2] or b[1] >= b[3]:
        raise UserFixableError(f"--bbox {tuple(bbox)} does not overlap the Sample bbox {full}")
    return b


def load_bounds(ds, bbox, shape, max_radius=None, pad=None):
    """Bounds whose molecules detect loads for a --bbox: the bbox grown by the largest ROI radius + pad (so ROIs
    centred inside it are whole), clipped to the Sample. None when there is no --bbox (the whole Sample)."""
    if bbox is None:
        return None
    margin = (max_radius or SHAPE_DEFAULTS[shape]["max_radius"] or 200.0) + (pad or 0.0)
    return ds_bounds(ds, (bbox[0] - margin, bbox[1] - margin, bbox[2] + margin, bbox[3] + margin))


def auto_scale(bounds, max_px=4000, min_scale=0.5):
    """µm per pixel so that the longer side has at most max_px pixels."""
    span = max(bounds[2] - bounds[0], bounds[3] - bounds[1])
    return max(min_scale, round(span / max_px, 2))


def layer_colors(ds, lid, color_table=None):
    col = ds.colors(lid)
    return col if color_table is None else colmod.override(col, color_table)[0]


def factor_legend(ds, lid, factors, color_table=None):
    col = layer_colors(ds, lid, color_table).set_index("K")
    return [(f"{k}: {col.loc[k, 'name']}" if k in col.index else str(k),
             col.loc[k, "hex"] if k in col.index else "#ffffff") for k in factors]


# ---------------------------------------------------------------- factor map (overview background)

def _result_set(prefix, decode_id):
    """Index of `<decode_id>_K1` among the *_K1 columns of a genes_all export (punkst --result-set)."""
    ks = [h[:-3] for h in read_header(f"{prefix}.tsv") if h.endswith("_K1")]
    if decode_id not in ks:
        raise UserFixableError(f"{prefix}.tsv has no {decode_id}_K1 column (has {ks})")
    return ks.index(decode_id)


def _punkst_image(prefix, result_set, bounds, scale, out_png, colors=None, channels=None):
    """punkst draw-pixel-factors of one result set of a genes_all export (result_set None: a decode's own binary
    .bin, fic Route) over bounds -> RGB array (row 0 = ymin), or None in dry-run. colors: punkst --in-color table;
    channels: ([K], [hex])."""
    from PIL import Image
    src = (["--binary"] if result_set is None else ["--result-set", result_set, "--suppress-kp-warnings"])
    cmd = ["punkst", "draw-pixel-factors", "--in", prefix, "--filter", *src, "--scale", scale,
           "--xmin", bounds[0], "--ymin", bounds[1], "--xmax", bounds[2], "--ymax", bounds[3], "--out", out_png]
    if channels is not None:
        cmd += ["--channel-list", *channels[0], "--color-list", *channels[1]]
    else:
        cmd += ["--in-color", colors]
    tools.run(cmd)
    if tools.is_dry_run():
        return None
    return np.asarray(Image.open(out_png).convert("RGB"))


def _raster_image(ref, bounds, scale, out_png):
    """The model's raster PMTiles resampled onto the overview grid -> RGB array (row 0 = ymin), or None."""
    from PIL import Image
    from cartoagent import raster as rastmod
    size = (max(1, int(round((bounds[2] - bounds[0]) / scale))), max(1, int(round((bounds[3] - bounds[1]) / scale))))
    info = rastmod.raster_resample(ref, bounds, size, out_png, resample="box", background=(0, 0, 0))
    if info is None:
        return None
    return np.asarray(Image.open(out_png).convert("RGB"))


def map_route(ds, ly, source="auto", highlight=False):
    """('raster', ref) or ('punkst', None) for the overview's factor map (see the module docstring)."""
    if source not in MAP_SOURCES:
        raise UserFixableError(f"unknown --map '{source}' ({', '.join(MAP_SOURCES)})")
    ref = ds.raster_pmtiles(ly.model) if source in ("auto", "raster") else None
    if source == "raster":
        if ref is None:
            raise UserFixableError(f"{ds.name}/{ds.sample}: no raster PMTiles for {ly.model}; use --map punkst")
        if highlight:
            raise UserFixableError("--map raster cannot highlight (-k) or recolour (--colors) factors; use --map punkst")
        return "raster", ref
    if source == "auto" and ref is not None and not highlight:
        return "raster", ref
    return "punkst", None


def background(ds, ly, bounds, scale, factors=None, dim=0.4, color_table=None, others=None, source="auto",
               export_bbox=None, mol_route="pmtiles"):
    """RGB array of the factor map over bounds (row 0 = ymin) and the route used. With factors: the target factors
    at full brightness over the other labelled pixels, drawn in `others` (a hex colour) or, when None, the full
    map dimmed by `dim`. color_table: K/hex rows overriding the layer's colours. export_bbox: the region whose
    genes_all export punkst draws from (None: the whole Sample; detect passes the bounds it loaded, a cache hit).
    mol_route: the concrete molecule Route of a punkst map (molecules.choose_source): 'fic' draws the decode's own
    .bin (no export), 'pmtiles' the genes_all export."""
    route, ref = map_route(ds, ly, source, highlight=bool(factors) or color_table is not None)
    with tempfile.TemporaryDirectory(prefix="cartoagent-roi-") as td:
        if route == "raster":
            return _raster_image(ref, bounds, scale, Path(td) / "raster.png"), route
        if mol_route == "fic":
            prefix, rs = ds.pixel_decode(ly.model), None      # recorded for provenance_record
        else:
            prefix = M.export_genes_all(ds, bbox=export_bbox, decode_ids=[ly.decode_id])
            if prefix is None:   # dry-run: the planned commands are recorded
                return None, route
            rs = _result_set(prefix, ly.decode_id)
        col = layer_colors(ds, ly.id, color_table)
        cmap = colmod.write_punkst_color_table(col, Path(td) / "cmap.tsv")
        full = _punkst_image(prefix, rs, bounds, scale, Path(td) / "full.png", colors=cmap)
        hi = None
        if factors:
            hexes = dict(zip(col["K"].astype(int), col["hex"]))
            ch = ([str(k) for k in factors], [hexes.get(int(k), "#ffffff") for k in factors])
            hi = _punkst_image(prefix, rs, bounds, scale, Path(td) / "hi.png", channels=ch)
    if full is None or hi is None:
        return full, route
    h, w = min(full.shape[0], hi.shape[0]), min(full.shape[1], hi.shape[1])
    if others:
        img = np.zeros_like(full[:h, :w])
        img[full[:h, :w].sum(axis=2) > 0] = np.array(colmod.hex_to_rgb(others), dtype=np.uint8)
    else:
        img = (full[:h, :w] * dim).astype(np.uint8)
    on = hi[:h, :w].sum(axis=2) > 0
    img[on] = hi[:h, :w][on]
    return img, route


# ---------------------------------------------------------------- overview rendering

def _oriented_view(img, bounds, scale, rois, orient):
    """(oriented image, display limits (x0, x1, y0, y1), ROIs in display units, Placement) for render_overview:
    display units = oriented pixels x scale (µm-sized, x right, y down)."""
    from types import SimpleNamespace

    from shapely import affinity
    H, W = (img.shape[:2] if img is not None else
            (int(round((bounds[3] - bounds[1]) / scale)), int(round((bounds[2] - bounds[0]) / scale))))
    place = orient.place(bounds[0], bounds[1], scale, W, H)
    u, v = place.to_px([bounds[0], bounds[2], bounds[2], bounds[0]], [bounds[1], bounds[1], bounds[3], bounds[3]])
    lims = (u.min() * scale, u.max() * scale, v.min() * scale, v.max() * scale)
    m = place.display_matrix()
    shown = [SimpleNamespace(name=r.name, color=r.color, geom=affinity.affine_transform(r.geom, m)) for r in rois]
    return (place.apply(img) if img is not None else None), lims, shown, place


def _oriented_ticks(ax, place, lims):
    """µm tick labels on an oriented overview: each display axis runs along one µm axis (90-degree multiples);
    arbitrary angles keep display µm (distance along the rotated frame)."""
    from matplotlib.ticker import FixedLocator, MaxNLocator
    axes = place.axes()
    note = f"orient {place.orient.name}"
    if axes is None:
        ax.set_xlabel(f"µm along the rotated frame ({note}, clockwise)", fontsize=6)
        ax.set_ylabel("µm", fontsize=6)
        return
    s = place.scale
    for which, (d0, d1), lab in (("x", lims[:2], axes["right"]), ("y", lims[2:], axes["down"])):
        i = "xy".index(lab[1])
        p0 = place.to_um(*((d0 / s, 0.0) if which == "x" else (0.0, d0 / s)))[i]
        p1 = place.to_um(*((d1 / s, 0.0) if which == "x" else (0.0, d1 / s)))[i]
        lo, hi = sorted((float(p0), float(p1)))
        ticks = [t for t in MaxNLocator(nbins=8).tick_values(lo, hi) if lo <= t <= hi]
        pos = [d0 + (t - p0) / (p1 - p0) * (d1 - d0) for t in ticks]
        axis = ax.xaxis if which == "x" else ax.yaxis
        axis.set_major_locator(FixedLocator(pos))
        axis.set_ticklabels([f"{t:g}" for t in ticks])
        axis.set_label_text(f"{lab[1]} (µm)" + (f"  [{note}]" if which == "x" else ""), fontsize=6)


def _figure(w, h):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    long_in = 12.0
    fw, fh = (long_in, max(3.0, long_in * h / w)) if w >= h else (max(3.0, long_in * w / h), long_in)
    fig, ax = plt.subplots(figsize=(fw, fh), dpi=200)
    ax.set_facecolor("black")
    return fig, ax, fw


def outline_styles(rois, highlight=None, colors=None):
    """{ROI name: {color, lw, alpha, highlight}} for --highlight: the named ROIs in `colors` (then
    HIGHLIGHT_COLORS, red first), every other ROI pale. None when nothing is highlighted (own colours)."""
    names = _list(highlight)
    if not names:
        if colors:
            raise UserFixableError("--highlight-colors needs --highlight NAME[,NAME]")
        return None
    have = list(dict.fromkeys(r.name for r in rois))
    miss = [n for n in names if n not in have]
    if miss:
        raise UserFixableError(f"--highlight: no ROI named {', '.join(miss)} (ROIs: {', '.join(have) or 'none'})")
    given = ["#" + c.lstrip("#") for c in _list(colors)]
    if len(given) > len(names):
        raise UserFixableError(f"--highlight-colors gives {len(given)} colours for {len(names)} ROI(s)")
    for c in given:
        colmod.hex_to_rgb(c)                                   # a bad colour exits 4 here
    rest = [c for c in HIGHLIGHT_COLORS if c not in given]
    pal = given + [rest[i % len(rest)] for i in range(len(names) - len(given))]
    out = {n: {"color": PALE, "lw": 0.6, "alpha": 0.6, "highlight": False} for n in have}
    for n, c in zip(dict.fromkeys(names), pal):
        out[n] = {"color": c, "lw": 1.6, "alpha": 1.0, "highlight": True}
    return out


def _finish(fig, ax, rois, out_png, title, legend, label, fw, span, styles=None):
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    styles = styles or {}
    for r in sorted(rois, key=lambda r: styles.get(r.name, {}).get("highlight", False)):   # highlighted on top
        st = styles.get(r.name, {})
        for poly in roimod._polygons(r.geom):
            ax.plot(*poly.exterior.xy, color=st.get("color", r.color), lw=st.get("lw", 0.8),
                    alpha=st.get("alpha", 1.0))
    if title:
        ax.set_title("\n".join(textwrap.wrap(title, max(30, int(fw * 14)))), fontsize=6)
    if legend:
        ax.legend(handles=[Patch(color=c, label=t) for t, c in legend], fontsize=5, loc="best", framealpha=0.6)
    fig.tight_layout()
    if label:   # after layout, so label extents are final
        place_labels(fig, ax, rois, 0.004 * span, [pe.withStroke(linewidth=1.5, foreground="black")])
    Path(out_png).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, facecolor="white", bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)
    return out_png


def render_overview(img, bounds, scale, rois, out_png, title="", legend=None, label=True, orient=None, styles=None):
    """matplotlib figure: factor map + ROI outlines and names. Returns out_png.
    orient: an orient.Orient (None / raw = y down, row 0 = ymin at the top). styles: outline_styles()."""
    if orient is not None and not orient.identity:
        img, lims, shown, place = _oriented_view(img, bounds, scale, rois, orient)
        w, h = lims[1] - lims[0], lims[3] - lims[2]
        fig, ax, fw = _figure(w, h)
        if img is not None:
            ax.imshow(img, origin="upper", interpolation="nearest", extent=(0, img.shape[1] * scale, img.shape[0] * scale, 0))
        ax.set_xlim(lims[0], lims[1])
        ax.set_ylim(lims[3], lims[2])
        ax.set_aspect("equal")
        ax.tick_params(labelsize=5)
        _oriented_ticks(ax, place, lims)
        return _finish(fig, ax, shown, out_png, title, legend, label, fw, max(w, h), styles)
    w, h = bounds[2] - bounds[0], bounds[3] - bounds[1]
    fig, ax, fw = _figure(w, h)
    if img is not None:
        ax.imshow(img, origin="lower", interpolation="nearest",
                  extent=(bounds[0], bounds[0] + img.shape[1] * scale, bounds[1], bounds[1] + img.shape[0] * scale))
    ax.set_xlim(bounds[0], bounds[2])
    ax.set_ylim(bounds[3], bounds[1])   # y down (row 0 = ymin at the top), as in `cartoagent draw`
    ax.set_aspect("equal")
    ax.tick_params(labelsize=5)
    ax.set_xlabel("x (µm)", fontsize=6)
    ax.set_ylabel("y (µm)", fontsize=6)
    return _finish(fig, ax, rois, out_png, title, legend, label, fw, max(w, h), styles)


def place_labels(fig, ax, rois, gap, stroke):
    """ROI names next to their outlines: above, else below/right/left (tall frames, e.g. a long tissue strip:
    left, else right/above/below, so the name does not sit on the next structure along the strip). Picks the
    first spot that overlaps neither a label already placed nor another ROI outline and stays on the map, else
    the first spot clear of labels (greedy; large ROIs first, so small neighbours move)."""
    from shapely.geometry import box
    renderer = fig.canvas.get_renderer()
    inv = ax.transData.inverted()
    placed = []
    frame = ax.get_window_extent(renderer)
    for r in sorted(rois, key=lambda r: -r.geom.area):
        minx, miny, maxx, maxy = r.geom.bounds
        cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
        top, bottom = (miny - gap, maxy + gap) if ax.yaxis_inverted() else (maxy + gap, miny - gap)
        spots = [(cx, top, "center", "bottom"), (cx, bottom, "center", "top"),
                 (maxx + gap, cy, "left", "center"), (minx - gap, cy, "right", "center")]
        x_lo, x_hi = sorted(ax.get_xlim())
        y_lo, y_hi = sorted(ax.get_ylim())
        if (y_hi - y_lo) > 1.5 * (x_hi - x_lo):
            spots = [spots[3], spots[2], spots[0], spots[1]]
        others = [o.geom for o in rois if o is not r]
        best, fallback = None, None
        for x, y, ha, va in spots:
            t = ax.text(x, y, r.name, color="white", fontsize=5, ha=ha, va=va, path_effects=stroke)
            bb = t.get_window_extent(renderer)
            t.remove()
            if any(bb.expanded(1.05, 1.1).overlaps(p) for p in placed):
                continue
            if bb.x0 < frame.x0 or bb.x1 > frame.x1 or bb.y0 < frame.y0 or bb.y1 > frame.y1:
                continue                     # would leave the map
            (x0, y0), (x1, y1) = inv.transform([(bb.x0, bb.y0), (bb.x1, bb.y1)])
            fallback = fallback or (x, y, ha, va)
            if not any(box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)).intersects(g) for g in others):
                best = (x, y, ha, va)
                break
        x, y, ha, va = best or fallback or spots[0]
        t = ax.text(x, y, r.name, color="white", fontsize=5, ha=ha, va=va, path_effects=stroke)
        placed.append(t.get_window_extent(renderer))


# ---------------------------------------------------------------- make

def _echo_outputs(outputs, prov):
    for o in [str(o) for o in outputs] + ([str(prov)] if prov else []):
        echo(o)


def _make_dataset(args):
    """The Dataset of `roi make -d` (its Catalog id and zoom go into the files), or None without -d."""
    return open_from_args(args) if getattr(args, "dataset", None) else None


def run_copy(args):
    """roi make --from FILE --name NEW: the same geometry (optionally buffered) under a new title."""
    if args.circle or args.rect or args.polygon:
        raise UserFixableError("--from cannot be combined with --circle/--rect/--polygon")
    src = roimod.load_roi(args.from_file, args.from_name)
    ds = _make_dataset(args)
    geom = src.geom if not args.buffer else roimod.buffer(src, args.buffer).geom
    out = Path(args.out)
    name = args.name or out.name
    color = args.color or src.props.get("color") or roimod.DEFAULT_COLOR
    cat = args.catalog_id if args.catalog_id is not None else (src.props.get("catalogId") or
                                                                roimod.catalog_id(ds))
    zoom = roimod._zoom_prop(src.props) if ds is None else None
    props = src.props.get("properties")
    keep = dict(props) if isinstance(props, dict) else {}
    for k in ("kind", "score", "radius", "factors", "genes", "target"):
        if k in src.props and not isinstance(src.props[k], (dict, list)):
            keep[k] = src.props[k]
    keep["copied_from"] = f"{args.from_file}:{src.name}"
    if args.buffer:
        keep["buffer_um"] = args.buffer
    result = {"rois": [{"name": name, "area": round(float(geom.area), 2), "from": src.name}],
              "outputs": [f"{out}.geojson"]}
    if tools.is_dry_run():
        echo(f"dry-run: would write {out}.geojson ({src.name} -> {name})")
        return dict(result, dry_run=True)
    tools.ensure_parent(out)
    path = roimod.write_roi(f"{out}.geojson", geom, name, color, cat, zoom=zoom, dataset=ds, **keep)
    prov = tools.write_provenance(out, kind="rois", inputs={"from": str(args.from_file), "from_name": src.name},
                                  outputs=[path], params={"name": name, "color": color, "buffer": args.buffer,
                                                          "catalog_id": cat, "zoom": roimod.roi_zoom(ds, zoom)})
    echo(f"ROI {src.name} copied as {name} (area {geom.area:,.0f} µm²"
         + (f", buffer {args.buffer:g} µm)" if args.buffer else ")"))
    _echo_outputs([path], prov)
    return dict(result, outputs=[str(path)], provenance=str(prov) if prov else None)


def run_ring(args):
    """roi make --from HOT --ring GAP,OUTER [--within-layer MODEL --within-factors K,K]: a control ring."""
    if args.circle or args.rect or args.polygon or args.buffer:
        raise UserFixableError("--ring cannot be combined with --circle/--rect/--polygon/--buffer")
    gap, outer = parse_pair(args.ring, "--ring", "GAP,OUTER")
    if not (gap > 0 and outer > gap):
        raise UserFixableError(f"--ring GAP,OUTER needs 0 < GAP < OUTER (µm), got '{args.ring}'")
    src = [roimod.load_roi(args.from_file, args.from_name)] if args.from_name else roimod.load_rois(args.from_file)
    if bool(args.within_layer) != bool(args.within_factors):
        raise UserFixableError("--within-layer MODEL and --within-factors K,K go together")
    if args.within_layer and not args.dataset:
        raise UserFixableError("--within-layer needs the Dataset (-d) whose hexagons it reads")
    ds = _make_dataset(args)
    out = Path(args.out)
    name = args.name or out.name
    ctx, ctx_info = None, None
    if args.within_layer:
        mid = ds.entry(args.within_layer)["id"]
        ks = parse_factors(args.within_factors, ds.n_factors(mid))
        box = ds_bounds(ds, roimod.bounds(src, outer + 1.0))
        hexes = M.load_hexes(ds, model=mid, bbox=box)
        if tools.is_dry_run():
            return {"dry_run": True, "commands": tools.commands_run()}
        if len(hexes) < 2:
            raise UserFixableError(f"{where(ds)}: fewer than two {mid} hexagons around the source; no context")
        from cartoagent.hexgrid import sample_pitch
        pitch = sample_pitch(hexes[["x", "y"]].to_numpy())
        sel = hexes["topK"].astype(int).isin(ks).to_numpy()
        ctx = roimod.hex_union(hexes["x"].to_numpy()[sel], hexes["y"].to_numpy()[sel], pitch)
        ctx_info = {"layer": mid, "factors": ks, "pitch": round(pitch, 3), "n_hexes": int(len(hexes)),
                    "n_context_hexes": int(sel.sum()), "smooth_um": round(pitch, 3)}
    min_part = 0.0 if ctx_info is None else 0.866 * ctx_info["pitch"] ** 2   # drop slivers below one hexagon
    ring = roimod.ring_roi(src, gap, outer, context=ctx, name=name, min_part=min_part)
    color = args.color or RING_COLOR
    cats = [r.props.get("catalogId") for r in src if r.props.get("catalogId")]
    cat = args.catalog_id if args.catalog_id is not None else (cats[0] if cats else roimod.catalog_id(ds))
    zoom = next((z for z in (roimod._zoom_prop(r.props) for r in src) if z is not None), None) if ds is None else None
    hot = roimod.union(src).geom
    ring.geom = roimod.tool_safe(ring.geom, name)   # the geometry as written (rounded, nudged for punkst)
    dist = float(ring.geom.distance(hot))
    if dist <= 0:
        raise UserFixableError(f"--ring GAP {gap:g} µm is too small: the written ring touches the source after "
                               "rounding (use GAP >= 1 µm)")
    result = {"rois": [{"name": name, "area": round(float(ring.geom.area), 2), "from": [r.name for r in src],
                        "gap": gap, "outer": outer, "min_distance": round(dist, 3),
                        "context": ctx_info}], "outputs": [f"{out}.geojson"]}
    if tools.is_dry_run():
        echo(f"dry-run: would write {out}.geojson (ring {gap:g}-{outer:g} µm around {len(src)} ROI(s))")
        return dict(result, dry_run=True)
    tools.ensure_parent(out)
    props = {"kind": "ring", "ring_gap_um": gap, "ring_outer_um": outer,
             "ring_of": ",".join(r.name for r in src)}
    if ctx_info:
        props.update(within_layer=ctx_info["layer"], within_factors=",".join(map(str, ctx_info["factors"])))
    path = roimod.write_roi(f"{out}.geojson", ring.geom, name, color, cat, zoom=zoom, dataset=ds, **props)
    prov = tools.write_provenance(
        out, kind="rois", inputs={"from": str(args.from_file), "from_name": args.from_name,
                                  "dataset": ds.name if ds else None, "sample": ds.sample if ds else None},
        outputs=[path], params={"name": name, "ring": [gap, outer], "within_layer": args.within_layer,
                                "within_factors": args.within_factors, "color": color, "catalog_id": cat,
                                "slit_um": roimod.SLIT_UM, "min_part_um2": round(min_part, 2)},
        notes={"context": ctx_info, "method": "annulus between GAP and OUTER around the union of the source ROIs, "
               "intersected with the smoothed union of the context hexagons; holes opened by a slit "
               "(carto-ops-custom roi_story.hotspots_and_ring)"})
    echo(f"ring {name}: {gap:g}-{outer:g} µm around {', '.join(r.name for r in src)}, area {ring.area:,.0f} µm²"
         + (f", within {ctx_info['layer']} factors {','.join(map(str, ctx_info['factors']))}" if ctx_info else ""))
    _echo_outputs([path], prov)
    return dict(result, outputs=[str(path)], provenance=str(prov) if prov else None)


def run_make(args):
    if args.ring:
        if not args.from_file:
            raise UserFixableError("--ring needs --from FILE (the ROI(s) to ring)")
        return run_ring(args)
    if args.within_layer or args.within_factors:
        raise UserFixableError("--within-layer and --within-factors need --ring")
    if args.from_file:
        return run_copy(args)
    if args.from_name or args.buffer:
        raise UserFixableError("--from-name and --buffer need --from FILE")
    ds = _make_dataset(args)
    color = args.color or roimod.DEFAULT_COLOR
    cat = args.catalog_id if args.catalog_id is not None else roimod.catalog_id(ds)
    shapes = ([("circle", roimod.circle(*c)) for c in args.circle] + [("rect", roimod.rect(*r)) for r in args.rect]
              + [("polygon", parse_polygon(p)) for p in args.polygon])
    if not shapes:
        raise UserFixableError("give at least one --circle CX CY R, --rect XMIN YMIN XMAX YMAX or --polygon 'X,Y ...'")
    out = Path(args.out)
    base = args.name or out.name
    names = [base] if len(shapes) == 1 else [f"{base}_{i}" for i in range(1, len(shapes) + 1)]
    rows = [{"name": n, "kind": k, "area": round(float(g.area), 2), "bounds": [round(v, 2) for v in g.bounds]}
            for n, (k, g) in zip(names, shapes)]
    if tools.is_dry_run():
        echo(f"dry-run: would write {len(shapes)} ROI file(s) at {out}.*")
        return {"rois": rows, "outputs": [], "dry_run": True}
    tools.ensure_parent(out)
    outputs = []
    if len(shapes) == 1:
        outputs.append(roimod.write_roi(f"{out}.geojson", shapes[0][1], base, color, cat, dataset=ds))
    else:
        rois = []
        for name, (kind, g) in zip(names, shapes):
            rois.append(roimod.Roi(name, g, {"color": color, "kind": kind}))
            outputs.append(roimod.write_roi(f"{out}.{name}.geojson", g, name, color, cat, dataset=ds))
        outputs.append(roimod.write_roi_collection(f"{out}.rois.geojson", rois))
    par = {"circles": args.circle, "rects": args.rect, "polygons": args.polygon, "name": base, "color": color,
           "catalog_id": cat, "zoom": roimod.roi_zoom(ds)}
    prov = tools.write_provenance(out, kind="rois", outputs=outputs, params=par,
                                  inputs={"dataset": ds.name, "sample": ds.sample} if ds else None)
    for r in rows:
        echo(f"{r['name']:<16} {r['kind']:<8} area {r['area']:>12,.0f} µm²  bounds {r['bounds']}")
    _echo_outputs(outputs, prov)
    return {"rois": rows, "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}


# ---------------------------------------------------------------- detect

def write_detect_outputs(out, table, rois, color, cat_id, ds=None):
    """rois.tsv, rois.geojson and one CartoScope GeoJSON per ROI. Returns the output paths."""
    for r in rois:
        r.props["color"] = color
        r.geom = roimod.tool_safe(r.geom, r.name)   # nudge once (it would be logged per file written)
    outs = [write_tsv(table, f"{out}.rois.tsv")]
    outs.append(roimod.write_roi_collection(f"{out}.rois.geojson", rois))
    for r, rec in zip(rois, table.to_dict("records")):
        genes = rec.get("genes")
        target = ({"genes": genes, "target": "genes"} if isinstance(genes, str) and genes
                  else {"factors": rec["factors"]})        # --target genes: the marker genes, no factors
        outs.append(roimod.write_roi(f"{out}.{r.name}.geojson", r.geom, r.name, color, catalog_id=cat_id,
                                     dataset=ds, kind=rec["kind"], score=round(rec["score"], 4),
                                     radius=round(rec["radius"], 2), **target))
    return [str(o) for o in outs]


def target_factors(ds, ly, args, out, outputs, notes):
    """Target factors of detect: --factors plus those picked by --marker-genes (table <out>.factors.tsv)."""
    factors = parse_factors(args.factors, ly.n_labels)
    if args.marker_genes:
        names = ds.factor_names(ly.id)
        share = PICK_MIN_SHARE if args.pick_min_share is None else args.pick_min_share
        picked, tab = roimod.pick_factors(ds.model_matrix(ly.model), _list(args.marker_genes), share)
        tab.insert(1, "name", [names.get(int(k), str(k)) for k in tab["K"]])
        if not tools.is_dry_run():
            outputs.append(str(write_tsv(tab.head(10), f"{out}.factors.tsv")))
        for r in tab.head(6).itertuples(index=False):
            log.info("K%-3d %-32s share %.3f enrichment %5.1f votes %-20s %s", r.K, r.name, r.share,
                     r.enrichment, r.votes or "-", "PICKED" if r.picked else "")
        echo("target factors from markers: " + ", ".join(f"{k} ({names.get(k, k)})" for k in picked))
        notes["marker_pick"] = tab.head(10).to_dict("records")
        factors = sorted(set(factors) | set(picked))
    return factors


WINDOW_ONLY = ("size", "top", "within_factors", "min_host", "min_tissue", "step_um", "max_ratio", "gene_weights",
               "score", "roi", "min_inside", "erode", "report_factors")
NOT_WINDOW = ("grid", "min_density", "sigma", "min_frac", "min_mass", "min_radius", "max_radius", "pad")
DETECT_GRID, DETECT_MIN_DENSITY, PICK_MIN_SHARE = 4.0, 0.05, 0.1   # --grid, --min-density, --pick-min-share


def _check_pick_min_share(args):
    """--pick-min-share only acts when marker genes pick the target factors."""
    if args.pick_min_share is not None and not (args.marker_genes and args.target == "factors"):
        raise UserFixableError("--pick-min-share needs --marker-genes with --target factors (it sets how marker "
                               "genes pick the target factors)")


def _flag(dest):
    return "--" + dest.replace("_", "-")


def run_detect(args):
    if args.shape == "window":
        return run_window(args)
    used = [_flag(k) for k in WINDOW_ONLY if getattr(args, k, None) is not None]
    if used:
        raise UserFixableError(f"{', '.join(used)} only work with --shape window")
    _check_pick_min_share(args)
    if (args.sample or "").lower() == "all":
        raise UserFixableError("--sample all works with --shape window only; pass one Sample")
    t0 = time.time()
    ds = open_from_args(args)
    ly = decode_layer(ds, args.layer)
    out = tools.ensure_parent(args.out)
    outputs, notes = [], {}
    names = ds.factor_names(ly.id)
    genes = None
    if args.target == "genes":
        if not args.marker_genes or args.factors:
            raise UserFixableError("--target genes needs --marker-genes and no --factors")
        genes = list(dict.fromkeys(_list(args.marker_genes)))   # checked against the molecules once loaded
        factors = []
    else:
        factors = target_factors(ds, ly, args, out, outputs, notes)
    if not factors and not genes:
        raise UserFixableError("give --factors and/or --marker-genes")
    bbox = parse_bbox(args.bbox)
    bounds = ds_bounds(ds, bbox)
    lb = load_bounds(ds, bbox, args.shape, args.max_radius, args.pad)
    mroute = M.choose_source(ds, [ly], args.source)
    df = M.load_decode(ds, ly, bbox=lb, source=mroute)
    if tools.is_dry_run():   # the overview would draw from this same export
        return {"dry_run": True, "factors": factors, "genes": genes, "commands": tools.commands_run()}
    if genes:
        seen = set(df["gene"].astype(str).unique())
        missing = [g for g in genes if g not in seen]
        genes = [g for g in genes if g in seen]
        if missing:
            log.warning("no molecules of these genes in the loaded region (not in the panel?), ignored: %s",
                        ", ".join(missing))
        if not genes:
            raise UserFixableError(f"none of --marker-genes has molecules in {where(ds)} (check the gene names: "
                                   "`cartoagent info -g`)")
        notes["missing_genes"] = missing
        echo(f"target genes (model-free): {', '.join(genes)}")
    lbx = lb or bounds
    log.info("%s: %d molecules loaded in %.0f x %.0f µm (%.1f s)", ly.id, len(df), lbx[2] - lbx[0],
             lbx[3] - lbx[1], time.time() - t0)
    table, rois, _maps, _grid, par = detect(
        df, ly.id, factors, shape=args.shape, grid=DETECT_GRID if args.grid is None else args.grid,
        sigma=args.sigma, min_frac=args.min_frac,
        min_density=DETECT_MIN_DENSITY if args.min_density is None else args.min_density, min_mass=args.min_mass, min_radius=args.min_radius,
        max_radius=args.max_radius, pad=args.pad, bounds=lb or bounds, centre_box=bounds if bbox else None,
        prefix=args.name, genes=genes)
    cat_id = args.catalog_id if args.catalog_id is not None else catalog_id(ds)
    outputs += write_detect_outputs(out, table, rois, args.color, cat_id, ds)
    route = None
    if not args.no_overview:
        scale = args.scale or auto_scale(bounds)
        if genes:   # model-free target: draw the layer's own factor map (raster when it has one)
            img, route = background(ds, ly, bounds, scale, None, export_bbox=lb, source="auto", mol_route=mroute)
            what = f"genes {','.join(genes)}" if len(genes) <= 6 else f"{len(genes)} marker genes"
            legend = None
        else:       # punkst on the export detect just read (cached), or on the fic route the decode's .bin:
                    # highlights the target factors
            img, route = background(ds, ly, bounds, scale, factors, export_bbox=lb, source="punkst",
                                    mol_route=mroute)
            what = f"factors {','.join(map(str, factors))}"
            legend = factor_legend(ds, ly.id, factors)
        title = (f"{where(ds)} {ly.id}: {len(rois)} {args.shape} ROI(s), {what}, min_frac {par['min_frac']}, "
                 f"sigma {par['sigma']} µm")
        outputs.append(str(render_overview(img, bounds, scale, rois, f"{out}.overview.png", title,
                                           legend=legend)))
        par["overview_scale"] = scale
    for r in table.itertuples(index=False):
        echo(f"{r.roi_id}  {r.kind:<6} c=({r.cx:.1f}, {r.cy:.1f}) r={r.radius:.1f} µm  score {r.score:.3f}  "
             f"target mass {r.target_mass:,.0f}  molecules {r.n_molecules:,}")
    if genes:
        echo(f"{len(table)} ROI(s) on {where(ds)} from {len(genes)} marker genes (model-free)")
    else:
        echo(f"{len(table)} ROI(s) on {where(ds)} {ly.id}, factors {','.join(map(str, factors))} "
             f"({', '.join(str(names.get(k, k)) for k in factors)})")
    par["elapsed_s"] = round(time.time() - t0, 2)
    inputs = {"dataset": ds.provenance_record(route=mroute), "layer": ly.id, "bbox": bounds,
              "loaded_bounds": lb, "n_molecules": len(df), "rows": df.attrs.get("rows"),
              "marker_genes": _list(args.marker_genes), "map": route}
    prov = tools.write_provenance(out, kind="rois", inputs=inputs, outputs=outputs, params=par, notes=notes)
    _echo_outputs(outputs, prov)
    return {"dataset": ds.name, "sample": ds.sample, "layer": ly.id, "route": mroute, "factors": factors,
            "genes": genes, "factor_names": {int(k): names.get(int(k), str(k)) for k in factors},
            "bounds": list(bounds),
            "n_molecules": len(df), "rois": table.to_dict("records"), "params": par,
            "marker_pick": notes.get("marker_pick"), "outputs": outputs, "provenance": str(prov) if prov else None}


# ---------------------------------------------------------------- detect --shape window

def _window_samples(args):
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


def _overview_layer(ds, layer):
    """The decode layer the window overview draws (--layer, else the model), or None when the Sample has several
    models and none was named (gene scoring needs no model; the overview is then skipped)."""
    if layer is None and ds.model is None:
        return None
    return decode_layer(ds, layer)


def window_gates(args):
    """(Params, gates) of --shape window: --size, --top, --min-tissue, --step-um, --max-ratio, --min-host."""
    if not args.size:
        raise UserFixableError("--shape window needs --size W,H (µm): there is no default field size")
    size = parse_pair(args.size, "--size", "W,H")
    top = 1 if args.top is None else int(args.top)
    if top < 1:
        raise UserFixableError(f"--top must be >= 1, got {top}")
    P = params.from_args(args)
    mol, region = args.score == "molecules", bool(args.roi)
    g = {"size": size, "top": top}
    if mol:
        g["grid"] = float(P.get("roi", "window_grid_um", flag="--grid", default=DETECT_GRID,
                                provenance="CONVENTION: the 4 µm grid of roi detect circle/blob, also the grid of "
                                           "the miniagent zoom-window pick"))
        if not g["grid"] > 0:
            raise UserFixableError(f"--grid must be > 0 µm, got {g['grid']:g}")
    g["min_tissue"] = float(P.get("roi", "window_min_tissue", flag="--min-tissue", default=0.0 if region else 0.8,
                                  provenance=("CONVENTION: no tissue gate inside a region (--roi and --min-inside "
                                              "keep the windows on tissue; the miniagent zoom-window pick had none)"
                                              if region else
                                              "INHERITED: carto-ops ms_hex_pick / field_pick default; keeps a field "
                                              "off section edges, tears and empty lumen")))
    g["step"] = float(P.get("roi", "window_step_um", flag="--step-um", default=2 * g["grid"] if mol else 12.0,
                            provenance=("CONVENTION: two grid cells (the miniagent zoom-window pick slid its "
                                        "window by 8 µm on a 4 µm grid)" if mol else
                                        "CONVENTION: the factor-window step (carto-ops ms_hex_pick); carto-ops "
                                        "field_pick scored genes on 50 µm bins" if args.target == "genes" else
                                        "INHERITED: carto-ops ms_hex_pick window grid step")))
    if not 0 <= g["min_tissue"] <= 1:
        raise UserFixableError(f"--min-tissue must be in [0, 1], got {g['min_tissue']}")
    if region:
        g["min_inside"] = float(P.get("roi", "window_min_inside", flag="--min-inside", default=0.99,
                                      provenance="CONVENTION: almost entirely inside the region (the miniagent "
                                                 "zoom-window pick)"))
        if not 0 < g["min_inside"] <= 1:
            raise UserFixableError(f"--min-inside must be in (0, 1], got {g['min_inside']:g}")
        g["erode"] = float(args.erode or 0.0)
        if g["erode"] < 0:
            raise UserFixableError(f"--erode shrinks the region: give a distance >= 0 µm, got {g['erode']:g}")
    if args.target == "genes":
        g["max_ratio"] = float(P.get("roi", "window_max_ratio", flag="--max-ratio", default=roimod.GENE_LOG_CAP,
                                     provenance="INHERITED: carto-ops field_pick caps each gene's log ratio at "
                                                "log(8)"))
        if g["max_ratio"] <= 1:
            raise UserFixableError(f"--max-ratio must be > 1, got {g['max_ratio']}")
    if args.within_factors:
        g["min_host"] = float(P.get("roi", "window_min_host", flag="--min-host"))
    return P, g


def run_window(args):
    """roi detect --shape window: the best --top non-overlapping --size fields per Sample (WINDOW_STEPS)."""
    mol = args.score == "molecules"
    used = [_flag(k) for k in NOT_WINDOW if getattr(args, k, None) is not None and not (k == "grid" and mol)]
    if used:
        raise UserFixableError(f"{', '.join(used)} do not apply to --shape window"
                               + (" (--grid needs --score molecules)" if "--grid" in used else ""))
    _check_pick_min_share(args)
    if mol and args.target == "genes":
        raise UserFixableError("--score molecules scores the -k factors; --target genes already scores molecules "
                               "(drop one)")
    if mol and (args.within_factors or args.min_host is not None):
        raise UserFixableError("--within-factors and --min-host apply to hexagon scoring, not --score molecules")
    if args.report_factors and not mol:
        raise UserFixableError("--report-factors needs --score molecules")
    if not args.roi and (args.min_inside is not None or args.erode is not None):
        raise UserFixableError("--min-inside and --erode need --roi ROI.geojson (the region to search in)")
    if args.roi and args.bbox:
        raise UserFixableError("give --roi or --bbox, not both: the region already bounds the search")
    if args.roi and (args.sample or "").lower() == "all":
        raise UserFixableError("--roi belongs to one Sample: pass that Sample with -s, not --sample all")
    if args.target == "genes":
        if not args.marker_genes or args.factors:
            raise UserFixableError("--target genes needs --marker-genes and no --factors")
        if args.within_factors:
            raise UserFixableError("--within-factors applies to factor scoring (hexagons), not --target genes")
    elif not args.factors and not args.marker_genes:
        raise UserFixableError("give --factors and/or --marker-genes (or --target genes -g G1,G2)")
    if args.gene_weights and args.target != "genes":
        raise UserFixableError("--gene-weights needs --target genes")
    if args.min_host is not None and not args.within_factors:
        raise UserFixableError("--min-host needs --within-factors")
    P, gates = window_gates(args)
    samples = _window_samples(args)
    multi = (args.sample or "").lower() == "all"
    results = [_window_sample(args, s, f"{args.out}.{s}" if multi else args.out, gates, P, multi) for s in samples]
    if not multi:
        return results[0]
    return {"samples": [r.get("sample") for r in results], "results": results, "gates": P.report(),
            "outputs": [o for r in results for o in r.get("outputs", [])]}


def _window_sample(args, sample, out_prefix, gates, P, multi):
    if args.roi or args.score == "molecules":
        return _window_search(args, sample, out_prefix, gates, P, multi)
    t0 = time.time()
    ds = open_from_args(args, sample=sample)
    out = tools.ensure_parent(out_prefix)
    outputs, notes = [], {}
    bbox = parse_bbox(args.bbox)
    genes, factors, within, ly = None, None, None, None
    if args.target == "genes":
        genes = list(dict.fromkeys(_list(args.marker_genes)))
        weights = [float(w) for w in _list(args.gene_weights)] if args.gene_weights else None
        if weights is not None and len(weights) != len(genes):
            raise UserFixableError(f"--gene-weights needs one weight per -g gene ({len(genes)}), got {len(weights)}")
        bounds = _search_bounds(ds, bbox)
        mroute = M.choose_source(ds, [], args.source)
        df = M.load_molecules(ds, layers=[], bbox=bounds if bbox else None, source=mroute)
        if bounds is None and len(df):
            bounds = (float(df["x"].min()), float(df["y"].min()), float(df["x"].max()), float(df["y"].max()))
        if tools.is_dry_run():
            return {"dry_run": True, "sample": ds.sample, "genes": genes, "commands": tools.commands_run()}
        seen = set(df["gene"].astype(str).unique())
        missing = [g for g in genes if g not in seen]
        if missing:
            log.warning("no molecules of these genes in %s (not in the panel?), ignored: %s", where(ds),
                        ", ".join(missing))
            keep = [i for i, g in enumerate(genes) if g in seen]
            genes = [genes[i] for i in keep]
            weights = [weights[i] for i in keep] if weights else None
        if not genes:
            raise UserFixableError(f"none of --marker-genes has molecules in {where(ds)} (check the gene names: "
                                   "`cartoagent info -g`)")
        notes["missing_genes"] = missing
        n_in = len(df)
        table, rois, info = roimod.detect_windows(gates["size"], gates["top"], gates["min_tissue"], gates["step"],
                                                  bounds, prefix=_window_prefix(args, ds, multi), molecules=df,
                                                  genes=genes, weights=weights, cap=gates["max_ratio"])
        ly = _overview_layer(ds, args.layer)
    else:
        ly = decode_layer(ds, args.layer)
        factors = target_factors(ds, ly, args, out, outputs, notes)
        within = parse_factors(args.within_factors, ly.n_labels) or None
        bounds = _search_bounds(ds, bbox)
        hexes = M.load_hexes(ds, model=ly.model, bbox=bounds if bbox else None, source=args.source)
        mroute = hexes.attrs.get("route") or "pmtiles"
        if tools.is_dry_run():
            return {"dry_run": True, "sample": ds.sample, "factors": factors, "commands": tools.commands_run()}
        n_in = len(hexes)
        if n_in == 0:
            raise UserFixableError(f"{where(ds)}: no {ly.model} hexagons in the searched area")
        if bounds is None:
            bounds = (float(hexes["x"].min()), float(hexes["y"].min()), float(hexes["x"].max()),
                      float(hexes["y"].max()))
        table, rois, info = roimod.detect_windows(gates["size"], gates["top"], gates["min_tissue"], gates["step"],
                                                  bounds, prefix=_window_prefix(args, ds, multi), hexes=hexes,
                                                  factors=factors, within=within, min_host=gates.get("min_host"))
    cat_id = args.catalog_id if args.catalog_id is not None else roimod.catalog_id(ds)
    outputs += write_window_outputs(out, table, rois, args.color, cat_id, ds)
    route = None
    if not args.no_overview and ly is not None:
        scale = args.scale or auto_scale(bounds)
        img, route = background(ds, ly, bounds, scale, None, source="auto", export_bbox=bounds if bbox else None,
                                mol_route=M.choose_source(ds, [ly], args.source))
        what = (f"genes {','.join(genes)}" if genes else f"factors {','.join(map(str, factors))}"
                + (f" within {','.join(map(str, within))}" if within else ""))
        title = (f"{where(ds)}: {len(rois)} window(s) of {gates['size'][0]:g} x {gates['size'][1]:g} µm, {what}")
        outputs.append(str(render_overview(img, bounds, scale, rois, f"{out}.overview.png", title)))
    for r in table.itertuples(index=False):
        echo(f"{r.roi_id}  c=({r.cx:.1f}, {r.cy:.1f}) {r.width:g} x {r.height:g} µm  score {r.score:.4f}  "
             f"section mean {r.section_mean:.4f}  kept {r.kept_share:.2f}  tissue {r.tissue:.2f}"
             + (f"  {r.counts}" if genes else f"  field {r.field_top}"))
    echo(f"{len(table)} window(s) on {where(ds)}" + (f" from genes {','.join(genes)}" if genes else
                                                     f" {ly.id}, factors {','.join(map(str, factors))}"))
    info["elapsed_s"] = round(time.time() - t0, 2)
    inputs = {"dataset": ds.provenance_record(route=mroute), "layer": ly.id if ly else None,
              "bbox": list(bounds), "n_inputs": n_in, "source": "molecules" if genes else "hexagons",
              "marker_genes": _list(args.marker_genes), "map": route}
    gates_rep = P.report()
    prov = tools.write_provenance(out, kind="rois", inputs=inputs, outputs=outputs,
                                  params=dict(info, size=list(gates["size"]), top=gates["top"]),
                                  notes=dict(notes, gates=gates_rep))
    _echo_outputs(outputs, prov)
    return {"dataset": ds.name, "sample": ds.sample, "layer": ly.id if ly else None, "factors": factors,
            "genes": genes, "within_factors": within, "bounds": list(bounds), "rois": table.to_dict("records"),
            "params": info, "gates": gates_rep, "marker_pick": notes.get("marker_pick"), "outputs": outputs,
            "provenance": str(prov) if prov else None}


def _window_regions(args, gates):
    """[(Roi, search area)] of --roi: every ROI of every file, shrunk by --erode; [(None, None)] without --roi."""
    if not args.roi:
        return [(None, None)]
    rois = [r for p in args.roi for r in roimod.load_rois(p)]
    names = [r.name for r in rois]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise UserFixableError(f"--roi: several ROIs are named {', '.join(dup)}; rename them (each region gets its "
                               "own windows)")
    out = []
    for r in rois:
        area = r.geom
        if gates.get("erode"):
            try:
                area = roimod.buffer(r, -gates["erode"]).geom
            except UserFixableError:
                raise UserFixableError(f"ROI {r.name}: nothing is left after --erode {gates['erode']:g} µm; give a "
                                       "smaller distance") from None
        out.append((r, area))
    return out


def _window_search(args, sample, out_prefix, gates, P, multi):
    """--shape window with --roi and/or --score molecules: the best --top windows inside each region, scored on
    hexagons, on genes or on the soft mass of the -k factors among the molecules (WINDOW_STEPS 5-6)."""
    t0 = time.time()
    ds = open_from_args(args, sample=sample)
    out = tools.ensure_parent(out_prefix)
    outputs, notes = [], {}
    bbox = parse_bbox(args.bbox)
    mol = args.score == "molecules"
    regions = _window_regions(args, gates)
    genes0, weights0, factors, within, report, ly = None, None, None, None, [], None
    if args.target == "genes":
        genes0 = list(dict.fromkeys(_list(args.marker_genes)))
        weights0 = [float(w) for w in _list(args.gene_weights)] if args.gene_weights else None
        if weights0 is not None and len(weights0) != len(genes0):
            raise UserFixableError(f"--gene-weights needs one weight per -g gene ({len(genes0)}), got {len(weights0)}")
        mroute = M.choose_source(ds, [], args.source)
    else:
        ly = decode_layer(ds, args.layer)
        factors = target_factors(ds, ly, args, out, outputs, notes)
        within = parse_factors(args.within_factors, ly.n_labels) or None
        report = [k for k in parse_factors(args.report_factors, ly.n_labels) if k not in factors]
        mroute = M.choose_source(ds, [ly], args.source) if mol else None
    source = "molecules" if (mol or genes0) else "hexagons"
    tables, wins, infos, searched, n_in, missing_all = [], [], {}, [], 0, []
    genes = genes0
    base = _window_prefix(args, ds, multi)
    for roi, area in regions:
        name = roi.name if roi is not None else None
        if roi is not None:
            bounds, kw = tuple(float(v) for v in area.bounds), {"rois": [roi]}
            if mol:   # every molecule of a window counts, also the few a window may hold outside the region
                box = roimod.window_reach(bounds, gates["size"], gates["min_inside"], gates["grid"])
                kw = {"bbox": _search_bounds(ds, box) or box}
        else:
            bounds = _search_bounds(ds, bbox)
            kw = {"bbox": bounds if bbox else None}
        if genes0 is not None:
            data = M.load_molecules(ds, layers=[], source=mroute, **kw)
        elif mol:
            data = M.load_decode(ds, ly, source=mroute, **kw)
            mroute = data.attrs.get("route") or mroute
        else:
            data = M.load_hexes(ds, model=ly.model, source=args.source, **kw)
            mroute = data.attrs.get("route") or "pmtiles"
        if tools.is_dry_run():
            return {"dry_run": True, "sample": ds.sample, "factors": factors, "genes": genes0,
                    "regions": [r.name for r, _ in regions if r is not None], "commands": tools.commands_run()}
        what_in = f"ROI {name}" if name else "the searched area"
        if not len(data):
            raise UserFixableError(f"{where(ds)}: no {source} in {what_in}"
                                   + ("" if source == "molecules" else f" (model {ly.model})"))
        if bounds is None:
            bounds = (float(data["x"].min()), float(data["y"].min()), float(data["x"].max()),
                      float(data["y"].max()))
        weights = weights0
        if genes0 is not None:
            seen = set(data["gene"].astype(str).unique())
            missing = [g for g in genes0 if g not in seen]
            if missing:
                log.warning("no molecules of these genes in %s %s (not in the panel?), ignored: %s", where(ds),
                            what_in, ", ".join(missing))
                missing_all += [g for g in missing if g not in missing_all]
            keep = [i for i, g in enumerate(genes0) if g in seen]
            genes = [genes0[i] for i in keep]
            weights = [weights0[i] for i in keep] if weights0 else None
            if not genes:
                raise UserFixableError(f"none of --marker-genes has molecules in {where(ds)} {what_in} (check the "
                                       "gene names: `cartoagent info -g`)")
        prefix = f"{M.safe_name(name)}_{base}" if len(regions) > 1 else base
        table, rois, info = roimod.detect_windows(
            gates["size"], gates["top"], gates["min_tissue"], gates["step"], bounds, prefix=prefix,
            hexes=None if source == "molecules" else data, molecules=data if source == "molecules" else None,
            factors=factors, within=within, min_host=gates.get("min_host"), genes=genes, weights=weights,
            cap=gates.get("max_ratio", roimod.GENE_LOG_CAP), layer=ly.id if mol else None, cell=gates.get("grid"),
            area=area, min_inside=gates.get("min_inside"), region=name, report=report)
        tables.append(table)
        wins += rois
        infos[name or "all"] = dict(info, n_inputs=len(data), bounds=list(bounds),
                                    **({"molecules_read_in": list(kw["bbox"])} if mol and roi is not None else {}))
        searched.append((name, area, bounds))
        n_in += len(data)
    if genes0 is not None:
        notes["missing_genes"] = missing_all
    if ly is None:
        ly = _overview_layer(ds, args.layer)
    table = pd.concat(tables, ignore_index=True) if len(tables) > 1 else tables[0]
    cat_id = args.catalog_id if args.catalog_id is not None else roimod.catalog_id(ds)
    outputs += write_window_outputs(out, table, wins, args.color, cat_id, ds)
    all_bounds = roimod.bounds([roimod.rect(*b) for _, _, b in searched])
    route = None
    if not args.no_overview and ly is not None:
        pad = 0.05 * max(all_bounds[2] - all_bounds[0], all_bounds[3] - all_bounds[1])
        view = _search_bounds(ds, (all_bounds[0] - pad, all_bounds[1] - pad, all_bounds[2] + pad,
                                   all_bounds[3] + pad)) or all_bounds
        scale = args.scale or auto_scale(view)
        img, route = background(ds, ly, view, scale, None, source="auto", export_bbox=view,
                                mol_route=M.choose_source(ds, [ly], args.source))
        shown = list(wins) + [roimod.Roi(n, a, {"color": RING_COLOR}) for n, a, _ in searched if a is not None]
        what = (f"genes {','.join(genes0)}" if genes0 else f"factors {','.join(map(str, factors))}"
                + (f" within {','.join(map(str, within))}" if within else "")
                + (" on molecules" if mol else ""))
        title = (f"{where(ds)}: {len(wins)} window(s) of {gates['size'][0]:g} x {gates['size'][1]:g} µm, {what}"
                 + (f", inside {', '.join(n for n, _, _ in searched)}" if args.roi else ""))
        outputs.append(str(render_overview(img, view, scale, shown, f"{out}.overview.png", title)))
    shares = [c for c in table.columns if c.startswith("share_")]
    for r in table.to_dict("records"):
        echo(f"{r['roi_id']}  c=({r['cx']:.1f}, {r['cy']:.1f}) {r['width']:g} x {r['height']:g} µm  score "
             f"{r['score']:.4f}  section mean {r['section_mean']:.4f}"
             + (f"  inside {r['inside']:.3f}" if "inside" in r else "")
             + (f"  molecules {r['molecules']:,}  " + " ".join(f"{c[6:]}:{r[c]:.3f}" for c in shares) if mol else
                f"  kept {r['kept_share']:.2f}  tissue {r['tissue']:.2f}"
                + (f"  {r['counts']}" if genes0 else f"  field {r['field_top']}")))
    echo(f"{len(table)} window(s) on {where(ds)}"
         + (f" inside {', '.join(n for n, _, _ in searched)}" if args.roi else "")
         + (f" from genes {','.join(genes0)}" if genes0 else f" {ly.id}, factors {','.join(map(str, factors))}"
            + (" scored on molecules" if mol else "")))
    info = next(iter(infos.values())) if len(infos) == 1 else {"per_region": infos}
    info["elapsed_s"] = round(time.time() - t0, 2)
    inputs = {"dataset": ds.provenance_record(route=mroute), "layer": ly.id if ly else None,
              "bbox": list(all_bounds), "n_inputs": n_in, "source": source,
              "marker_genes": _list(args.marker_genes), "map": route,
              "rois": [str(p) for p in args.roi or []], "regions": [n for n, _, _ in searched if n]}
    par = dict(info, size=list(gates["size"]), top=gates["top"], score="molecules" if mol else
               ("genes" if genes0 else "hexagons"), erode=gates.get("erode"), min_inside=gates.get("min_inside"),
               grid=gates.get("grid", gates["step"]), step=gates["step"], report_factors=report,
               rule=f"the window is chosen by {'the -g genes' if genes0 else 'the -k factors'} alone"
                    + (", inside the region (--roi, --erode, --min-inside)" if args.roi else ""))
    gates_rep = P.report()
    prov = tools.write_provenance(out, kind="rois", inputs=inputs, outputs=outputs, params=par,
                                  notes=dict(notes, gates=gates_rep))
    _echo_outputs(outputs, prov)
    return {"dataset": ds.name, "sample": ds.sample, "layer": ly.id if ly else None, "factors": factors,
            "genes": genes0, "within_factors": within, "regions": inputs["regions"], "bounds": list(all_bounds),
            "rois": table.to_dict("records"), "params": par, "gates": gates_rep,
            "marker_pick": notes.get("marker_pick"), "outputs": outputs, "provenance": str(prov) if prov else None}


def _search_bounds(ds, bbox):
    """--bbox clipped to the Sample, the Sample bbox without one, or None when the Catalog states no Sample bbox
    (the loaded data's extent is used then)."""
    try:
        return ds_bounds(ds, bbox)
    except UserFixableError:
        try:
            ds.bbox()
        except UserFixableError:
            return tuple(bbox) if bbox else None
        raise


def _window_prefix(args, ds, multi):
    """ROI id prefix: --name, with the Sample in front for --sample all (ids stay unique across Samples)."""
    return f"{ds.sample}_{args.name}" if multi else args.name


def write_window_outputs(out, table, rois, color, cat_id, ds):
    """rois.tsv, rois.geojson and one CartoScope GeoJSON per window (properties score, section_mean, kept_share)."""
    for r in rois:
        r.props["color"] = color
        r.geom = roimod.tool_safe(r.geom, r.name)
    outs = [write_tsv(table, f"{out}.rois.tsv")]
    if rois:
        outs.append(roimod.write_roi_collection(f"{out}.rois.geojson", rois))
    for r, rec in zip(rois, table.to_dict("records")):
        target = ({"genes": rec["genes"], "target": "genes"} if rec["genes"] else {"factors": rec["factors"]})
        if rec["within_factors"]:
            target["within_factors"] = rec["within_factors"]
        target.update({k: rec[k] for k in ("region", "inside", "molecules") if k in rec})   # --roi, --score molecules
        outs.append(roimod.write_roi(f"{out}.{r.name}.geojson", r.geom, r.name, color, catalog_id=cat_id,
                                     dataset=ds, kind="window", score=rec["score"],
                                     section_mean=rec["section_mean"], kept_share=rec["kept_share"], **target))
    return [str(o) for o in outs]


# ---------------------------------------------------------------- show

def run_show(args):
    t0 = time.time()
    ds = open_from_args(args)
    ly = decode_layer(ds, args.layer)
    out = tools.ensure_parent(args.out)
    rois = [r for p in args.roi for r in roimod.load_rois(p)]
    styles = outline_styles(rois, args.highlight, args.highlight_colors)
    factors = parse_factors(args.factors, ly.n_labels) or None
    bbox = parse_bbox(args.bbox)
    if args.zoom:
        if not rois:
            raise UserFixableError("--zoom needs at least one --roi")
        bbox = roimod.bounds(rois, args.pad)
    bounds = ds_bounds(ds, bbox)
    scale = args.scale or auto_scale(bounds, max_px=2000 if args.zoom else 4000)
    hexes, tables = split_colors(args.colors)
    bad = [k for k in tables if layer_override({k: tables[k]}, ly.id) is None]
    if bad:
        raise UserFixableError(f"--colors given for layer(s) {bad}, but the overview shows '{ly.id}'")
    ctab = layer_override(tables, ly.id)
    if hexes:
        hl = [h.strip() for h in hexes.split(",") if h.strip()]
        if not factors or len(hl) != len(factors):
            raise UserFixableError(f"--colors HEX,HEX needs one colour per -k factor "
                                   f"({len(hl)} colours, {len(factors or [])} factors)")
        hl_t = colmod.make_table(list(factors), hl)
        ctab = hl_t if ctab is None else colmod.override(ctab, hl_t)[0]
    others = None if str(args.others).lower() in ("dim", "none", "") else args.others
    orient = orientmod.Orient.from_args(args)
    # punkst draws from the export of the drawn box (the whole Sample when nothing restricts it)
    mroute = M.choose_source(ds, [ly], args.source)
    img, route = background(ds, ly, bounds, scale, factors, color_table=ctab, others=others,
                            source=args.map_source, export_bbox=bbox and bounds, mol_route=mroute)
    mroute = mroute if route == "punkst" else None    # a raster map reads no molecules
    if tools.is_dry_run():
        return {"dry_run": True, "map": route, "commands": tools.commands_run()}
    title = f"{where(ds)} {ly.id}" + (f", factors {','.join(map(str, factors))}" if factors else "")
    if args.title is not None:
        title = args.title
    png = render_overview(img, bounds, scale, rois, f"{out}.overview.png", title,
                          legend=factor_legend(ds, ly.id, factors, ctab) if factors else None,
                          label=not args.no_labels, orient=orient, styles=styles)
    place = orient.place(bounds[0], bounds[1], scale, img.shape[1], img.shape[0]) if img is not None else None
    hl = {n: st["color"] for n, st in (styles or {}).items() if st["highlight"]}
    par = {"bounds": list(bounds), "scale": scale, "factors": factors, "title": title, "colors": args.colors,
           "others": args.others, "map": route, "route": mroute, "orient": orient.name, "highlight": hl or None,
           "outline_colors": {n: st["color"] for n, st in styles.items()} if styles else None,
           "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(
        out, kind="overview",
        inputs={"dataset": ds.provenance_record(route=mroute), "layer": ly.id,
                "rois": [str(p) for p in args.roi]},
        outputs=[png], params=par,
        notes={"orient": place.describe() if place is not None else None,
               "note": "the overview is a matplotlib figure (axes, title, margins): orient.um_to_px maps um to "
                       "pixels of the map image inside it, not of the saved PNG"})
    echo(f"{where(ds)} {ly.id}: {len(rois)} ROI(s) on a {route} map, x {bounds[0]:.0f}-{bounds[2]:.0f} "
         f"y {bounds[1]:.0f}-{bounds[3]:.0f} µm at {scale:g} µm/px")
    _echo_outputs([png], prov)
    return {"dataset": ds.name, "sample": ds.sample, "layer": ly.id, "rois": [r.name for r in rois],
            "params": par, "outputs": [str(png)], "provenance": str(prov) if prov else None}
