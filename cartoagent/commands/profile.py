"""`cartoagent profile <subcommand>`: label (and gene) gradients in tissue space.

The group holds one subcommand per kind of profile; each has its own `_register_<name>(sub)` and `run_<name>(args)`
below, so a new subcommand adds two functions and one line in `register` without touching the others.

profile axis: label mass along a polyline axis.

    cartoagent profile axis DATASET --axis-file AXIS.geojson | --axis X0,Y0,X1,Y1[,..]
        [--band UM | --depth-range DMIN,DMAX] [-r ROI] [--mask LAYER:K,K] -l L1,L2 [--bin UM] [--depth-bin UM]
        [--weight posterior|top] [-g GENES] [--write-zones S0,S1,..] -o OUT

Geometry, weights and aggregation: cartoagent/profile.py (module doc). Only aggregation happens here (sums,
ratios, weighted quantiles); tests on zones go through `cartoagent composition / markers / de region` with the
zone ROI files, i.e. punkst. Only the band's bounding box (plus EXTRACT_PAD µm, rounded outward) is extracted;
the exact band is applied per molecule.

Outputs (also in the result's `outputs`):
  <out>.profile.tsv          layer bin s_start s_mid s_end K name color mass fraction per1k n_molecules coverage
                             (+ bin_molecules bin_count labeled_mass weight sample dataset); one row per
                             bin x layer x K (zero rows included)
  <out>.profile.summary.tsv  layer K name color mass share mean_s s_q10 s_q50 s_q90 peak_mass_s peak_mass
                             peak_fraction_s peak_fraction
  <out>.profile2d.tsv        (--depth-bin) layer bin s_* dbin d_start d_mid d_end K name color mass fraction
                             per1k n_molecules coverage (+ bin_count labeled_mass weight sample dataset)
  <out>.profile.genes.tsv    (-g) bin s_start s_mid s_end gene count per1k bin_count
  <out>.profile.axis.geojson the axis (LineString Feature; s runs from its first vertex)
  <out>.profile.band.geojson the band polygon as a CartoScope ROI (for `cartoagent draw --roi`, `roi show`)
  <out>.zones.rois.geojson, <out>.<zoneNN>.geojson, <out>.zones.tsv   (--write-zones)
  <out>.profile.provenance.json
ROI files carry the Dataset's Catalog id as catalogId (so CartoScope accepts them) unless --catalog-id is given.

profile axis, distance and band take --source auto|pmtiles|fic (the molecule Route, docs/adr/0010: on a local Run
directory 'auto' reads its FICTURE2 output when the files are there; 'pmtiles' reproduces the public numbers), and
axis-options the same for its hexagons; the Route taken is in each provenance (inputs.dataset, inputs.route).
Draw the tables with `cartoagent plot profile`.

profile distance: gene trends with the distance to a structure (cartoagent/profile_distance.py, module doc).

    cartoagent profile distance DATASET (--structure-genes G,G | --structure-factors LAYER:K,K)
        [--sample S|all] [-r ROI ..] [--per-roi] --units bins:UM|cells (-g G,G | --all-genes)
        [--host-factors LAYER:K,K] [--covariate NAME=LAYER:K,K ..] [--exclude-genes G,G] [--bands 0,40,100,200]
        [--size-classes S,L] [--null none|shuffle:N] [--seed N] [tuned values: flags or --params] -o OUT

  Outputs per Sample (prefix OUT, or OUT.<sample> with --sample all; OUT[.<sample>].<roi> per ROI with --per-roi):
    <p>.distance.stats.tsv       one row per gene: total phi, <estimate>_beta _se _z _p for every estimate,
                                 <estimate>_null_sd _p_perm with --null, paired_*, n_units, dataset sample replicate unit
    <p>.distance.bands.tsv       gene band d_start d_end count exposure units per10k per_unit
    <p>.distance.shape.tsv       best shape per gene (flat, step, exponential, log-linear) with scales and R2
    <p>.distance.paired.tsv      per structure and gene: log2 inner / outer ring share, the structure's diameter
    <p>.distance.factors.tsv / .factors_trend.tsv   host factor shares by band and their slope (--host-factors)
    <p>.distance.units.tsv       every unit: centre, molecules, host share, distances, kept
    <p>.distance.structures.tsv  the structures (centre, area, diameter, signal molecules)
    <p>.distance.grid.npz / .map.png   the masks and distance fields (5 um grid) and a map of them
    <p>.distance.map.image.png (+ <png>.json)   (--map-image [--map-scale UM] [--orient SPEC]) the masks alone as a
                                 plain image with the sidecar of `cartoagent draw`, for `plot panel` (scale bar)
    <p>.distance.provenance.json
  Statistics: cartoagent.stats.poisson_trend_score only (quasi-Poisson score test on log distance).

profile band: depth and arc coordinates along a curved band (cornea, epidermis, cortex) around a centre.

    cartoagent profile band DATASET --center X,Y --theta T0,T1 (--band-mask LAYER:K,K | -r ROI)
        [--depth N|E0,E1,..] [--arc-bin UM] [--angle-bins N] [--quantiles Q0,Q1] [-l LAYERS] [-g GENES] -o OUT

  Outputs: <out>.band.depth.tsv (profile table with s = relative depth, 0 outer .. 1 inner), <out>.band.arc.tsv
  (s = arc position in um), <out>.band2d.tsv (s = arc, d = depth), <out>.band.depth.genes.tsv (-g),
  <out>.band.geometry.json (centre, angle edges, inner and outer radii), <out>.band.roi.geojson (the band as an ROI),
  <out>.band.provenance.json. The profile tables have the `profile axis` layout, so `cartoagent plot profile` draws
  them.

profile meta: per-gene meta-analysis of `profile distance` stats tables across Samples and donors.

    cartoagent profile meta STATS.tsv [STATS.tsv ..] --donor-field donor [--sample-sheet TSV] [--min-units N]
        [--rim UM] [--far UM] -o OUT

  Outputs: <out>.meta.genes.tsv (per estimate: fixed effect within donor, then DerSimonian-Laird across donors),
  <out>.meta.samples.tsv, <out>.meta.bands_donor.tsv, <out>.meta.rim.tsv, <out>.meta.shape.tsv,
  <out>.meta.provenance.json. All tables use one unit kind (bins or cells); a mix exits 4.

profile axis-options / axis-pick: candidate centre lines through a factor mask, then the chosen one as an axis.

    cartoagent profile axis-options DATASET --model M --factors K,K [-r ROI] [--links 200,400,600] [--min-points N]
        [--sections none|auto|FILE] -o PREFIX       -> PREFIX.options.tsv / .png / .npz / .json; exit 3 with the
                                                       chain options for the user to pick
    cartoagent profile axis-pick PREFIX --link 600 --chains 1,3 [--section S] [--reverse] -o AXIS.geojson
                                                    -> a LineString for `profile axis --axis-file` (+ AXIS.png)

profile edge: shares of labels by the signed distance from the edge of a structure (nuclei, a drawn region, a region
made of cell clusters), inside and outside. It is a plugin: commands/_profile/edge.py (module doc).
"""

import json
import logging
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FC
from cartoagent import layers as laymod, molecules as M, params, profile as PR, roi as roimod, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.plugins import register_subcommands
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

EXTRACT_PAD = 1.0   # µm added around the band for the extract; the exact band is applied per molecule


def register(subparsers):
    sub = add_group(subparsers, "profile",
                    help="label and gene profiles in tissue space: along an axis, by distance to a structure, "
                         "across an edge",
                    description="Profiles of label mass, label fraction and gene density in tissue space. "
                                "`axis`: along a polyline drawn through the tissue (arc length s, signed "
                                "distance d), with optional zones for punkst tests (aggregation only: test zones "
                                "with `cartoagent composition / markers / de region`). `distance`: gene trends "
                                "with the distance to a structure (quasi-Poisson score tests, shape fits, a "
                                "shuffled-structure null). `band`: depth and arc coordinates along a curved band. "
                                "`meta`: combine `distance` tables across Samples and donors. `axis-options` / "
                                "`axis-pick`: trace candidate axes through a factor mask and write the chosen one. "
                                "`edge`: shares of labels by the signed distance from the edge of a structure, inside "
                                "and outside, with named zones and their ratios (no test). "
                                "Draw profile tables with `cartoagent plot profile`.")
    _register_axis(sub)
    _register_distance(sub)
    _register_band(sub)
    _register_meta(sub)
    _register_axis_options(sub)
    _register_axis_pick(sub)
    register_subcommands(sub, "cartoagent.commands._profile")   # edge, ...


# ================================================================ profile axis

def _register_axis(sub):
    p = sub.add_parser(
        "axis", help="label mass / fraction along a tissue axis (gradient profile), optional zones",
        description="Project molecules onto a polyline axis (arc length s from its first vertex; signed distance d, "
                    "> 0 left of the travel direction in the y-up frame of CartoScope, so on the right in y-down "
                    "`cartoagent draw` images), keep a band around it and sum label mass per s bin (and optionally "
                    "per d bin), with per-bin coverage. Only the band's bounding box is extracted. Aggregation only; "
                    "test zones with punkst via `cartoagent composition / markers / de region` on the "
                    "--write-zones ROIs.",
        **FC.help_example("profile axis"))
    add_dataset_args(p, positional=True)
    add_output_args(p)
    ax = p.add_mutually_exclusive_group(required=True)
    ax.add_argument("--axis-file", metavar="GEOJSON", help="GeoJSON with one LineString (bare, Feature, "
                                                           "FeatureCollection or CartoScope wrapper), in um")
    ax.add_argument("--axis", metavar="X0,Y0,X1,Y1[,..]", help="axis vertices in um (s runs from the first)")
    p.add_argument("--layers", "-l", help="comma list of layers (default: the model), e.g. t12-f48,xeniumranger-cell")
    p.add_argument("--band", type=float, default=100.0,
                   help="keep molecules with |d| <= BAND um (default 100)")
    p.add_argument("--depth-range", metavar="DMIN,DMAX",
                   help="keep DMIN <= d <= DMAX um instead of the symmetric band, e.g. --depth-range -50,100 (d > 0: "
                        "left of the travel direction in the y-up frame)")
    p.add_argument("--mask", action="append", default=[], metavar="LAYER:K,K",
                   help="keep only molecules whose top label (K1) in LAYER is one of K (e.g. the programs of one "
                        "tissue layer). Repeatable (all must hold). Zone files cannot carry a mask: use the same "
                        "restriction when you analyse the zones")
    p.add_argument("--bin", type=float, default=25.0, help="bin width along the axis in um (default 25)")
    p.add_argument("--depth-bin", type=float, help="also bin by d (um) -> <out>.profile2d.tsv")
    p.add_argument("--weight", choices=("posterior", "top"), default=None,
                   help="posterior (default: count*P over K1..K3, as `cartoagent composition`) or top (count of K1)")
    p.add_argument("--hard", action="store_true", help="same as --weight top")
    p.add_argument("--genes", "-g", metavar="G1,G2",
                   help="comma list of genes: per-bin counts -> <out>.profile.genes.tsv (gene curves; does not "
                        "filter the label profile). An unknown gene exits 4")
    p.add_argument("--write-zones", metavar="S0,S1,..",
                   help="write the band between consecutive positions along the axis (um; 'end' = axis length) as "
                        "CartoScope ROIs (<out>.zones.rois.geojson and <out>.<zoneNN>.geojson), for cartoagent "
                        "composition / markers / de region")
    p.add_argument("--peak-min-count", type=float, default=100.0,
                   help="summary: the fraction peak only looks at bins with at least this many molecules "
                        "(default 100; a display guard against near-empty bins, not a tuned value)")
    p.add_argument("--catalog-id", default=None,
                   help="catalogId written into the band and zone ROI files (default: the Dataset's Catalog id)")
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in um (clips the ROIs, or replaces them)")
    p.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    S.add_source_arg(p)
    _allow_negative_lists(p)
    p.set_defaults(func=run_axis)


def _allow_negative_lists(p):
    """Let `--depth-range -50,100` (and --axis with negative coordinates) parse: argparse treats a value
    starting with '-' as an option unless it looks like a negative number, so comma lists of numbers
    are added to this parser's negative-number pattern (the parser has no option that looks like a
    number, so nothing else changes). `--depth-range=-50,100` works either way."""
    if hasattr(p, "_negative_number_matcher"):
        p._negative_number_matcher = re.compile(r"^-\d+$|^-\d*\.\d+$|^-\d*\.?\d+(?:[eE][-+]?\d+)?"
                                                r"(?:,-?\d*\.?\d+(?:[eE][-+]?\d+)?)+$")


def _axis(args):
    return PR.load_axis(args.axis_file) if args.axis_file else PR.parse_axis_coords(args.axis)


def _depth(args):
    if args.depth_range:
        return PR.parse_range(args.depth_range)
    if args.band is None or args.band <= 0:
        raise UserFixableError("--band must be > 0")
    return -float(args.band), float(args.band)


def _rois(args, holes="counted"):
    """ROIs of -r (each file's ROIs), clipped to --bbox; --bbox alone becomes the ROI. holes: as roi.load_rois."""
    rois = []
    for r in args.roi:
        rois += roimod.load_rois(r, holes=holes)
    if args.bbox:
        box = roimod.rect(*S.parse_bbox(args.bbox))
        rois = rois or [roimod.Roi("bbox", box)]
        rois = [roimod.Roi(r.name, r.geom.intersection(box), dict(r.props)) for r in rois]
        rois = [r for r in rois if not r.geom.is_empty]
        if not rois:
            raise UserFixableError(f"no ROI intersects --bbox {args.bbox}")
    return rois


def extract_region(band, rois=None, pad=EXTRACT_PAD):
    """The Roi extracted for a band: its bounding box padded by `pad` µm and rounded outward (a rectangle is always
    accepted by punkst and is a stable cache key), intersected with the ROI union."""
    bx = band.bounds
    region = roimod.rect(np.floor(bx[0] - pad), np.floor(bx[1] - pad), np.ceil(bx[2] + pad), np.ceil(bx[3] + pad))
    if rois:
        region = region.intersection(roimod.union(rois).geom)
        if region.is_empty or region.area <= 0:
            raise UserFixableError("the band around the axis does not overlap the ROI(s)")
    return roimod.Roi("profile", roimod.exterior_only(region))


def _catalog_id(args, ds):
    if args.catalog_id is not None:
        return args.catalog_id
    cid = roimod.catalog_id(ds)
    if not cid:
        log.warning("%s/%s: the Catalog states no id; the ROI files get an empty catalogId (CartoScope may refuse "
                    "them; pass --catalog-id)", ds.name, ds.sample)
    return cid


def run_axis(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    if args.hard and args.weight == "posterior":
        raise UserFixableError("--hard and --weight posterior contradict each other")
    hard = args.hard or args.weight == "top"
    axis = _axis(args)
    dmin, dmax = _depth(args)
    if args.bin <= 0 or (args.depth_bin is not None and args.depth_bin <= 0):
        raise UserFixableError("--bin and --depth-bin must be > 0")
    masks = PR.parse_masks(args.mask)
    breaks = PR.parse_breaks(args.write_zones, axis.length) if args.write_zones else None
    genes = [g.strip() for g in args.genes.split(",") if g.strip()] if args.genes else []

    from cartoagent.dataset import open_from_args
    ds = open_from_args(args)
    lays = laymod.resolve_many(ds, args.layers)
    mask_lays = [laymod.resolve(ds, m) for m, _ in masks]
    masks = [(ml.id, ks) for ml, (_, ks) in zip(mask_lays, masks)]
    load = lays + [m for m in mask_lays if m.id not in {ly.id for ly in lays}]
    genes = M._check_genes(ds, genes) or []

    rois = _rois(args)
    band = axis.band_polygon(dmin, dmax)
    ext = extract_region(band, rois)
    log.info("axis: %d vertices, length %.1f um; d in [%g, %g]; extract region %.0f um2", len(axis.coords),
             axis.length, dmin, dmax, ext.area)
    df = M.load_molecules(ds, rois=[ext], layers=load, refresh=args.refresh, source=args.source)
    inputs = {"dataset": S.dataset_record(ds, df.attrs.get("route")), "sample": ds.sample, "model": ds.model,
              "route": df.attrs.get("route"), "axis": axis.source, "rois": [str(r) for r in args.roi],
              "extract": {"bounds": [round(v, 3) for v in ext.bounds], "hash": roimod.roi_hash(ext)}}
    if tools.is_dry_run():
        log.info("dry-run: would write %s.profile.{tsv,summary.tsv,axis.geojson,band.geojson}", out)
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample, "axis_length_um": axis.length,
                "d_min": dmin, "d_max": dmax}
    cat_id = _catalog_id(args, ds)

    g, counts = PR.select(df, axis, dmin, dmax, rois=rois or None, masks=masks)
    log.info("molecules: %s", ", ".join(f"{k} {v:,}" for k, v in counts.items()))
    if g.empty:
        raise UserFixableError("no molecules in the band (check the axis coordinates in um, --band / --depth-range, "
                               "the ROIs and --mask)")
    outs = []
    edges = PR.bin_edges(axis.length, args.bin)
    prof = PR.profile_table(ds, g, lays, edges, hard=hard)
    outs.append(write_tsv(prof, f"{out}.profile.tsv"))
    summ = PR.summary_table(g, lays, prof, hard=hard, peak_min_count=args.peak_min_count)
    outs.append(write_tsv(summ, f"{out}.profile.summary.tsv"))
    if args.depth_bin:
        dedges = PR.depth_edges(dmin, dmax, args.depth_bin)
        outs.append(write_tsv(PR.profile2d_table(ds, g, lays, edges, dedges, hard=hard), f"{out}.profile2d.tsv"))
    if genes:
        outs.append(write_tsv(PR.genes_table(g, genes, edges), f"{out}.profile.genes.tsv"))

    axis_path = out.parent / f"{out.name}.profile.axis.geojson"
    band_path = out.parent / f"{out.name}.profile.band.geojson"
    axis_path.write_text(json.dumps(axis.to_geojson(name=f"{out.name} axis", d_min=dmin, d_max=dmax,
                                                    bin_um=args.bin), indent=2) + "\n")
    band_geom = band.intersection(roimod.union(rois).geom) if rois else band
    roimod.write_roi(band_path, roimod.exterior_only(band_geom), f"{out.name}_band", catalog_id=cat_id, dataset=ds)
    outs += [axis_path, band_path]

    zones_info = None
    if breaks:
        zr = PR.zone_rois(axis, breaks, dmin, dmax, rois=rois or None)
        if not zr:
            raise UserFixableError("no zone overlaps the ROI(s); check --write-zones against the ROIs")
        files = {}
        for z in zr:
            files[z.name] = roimod.write_roi(f"{out}.{z.name}.geojson", z.geom, z.name, z.color, catalog_id=cat_id,
                                             dataset=ds, s_start=z.props["s_start"], s_end=z.props["s_end"],
                                             d_min=dmin, d_max=dmax)
        coll = roimod.write_roi_collection(f"{out}.zones.rois.geojson", zr)
        zones_info = PR.zone_rows(zr, g, dmin, dmax, files)
        outs += [coll] + list(files.values()) + [write_tsv(pd.DataFrame(zones_info, columns=PR.ZONES_COLS),
                                                           f"{out}.zones.tsv")]
        if masks:
            log.warning("zone files hold the band geometry only: --mask (per molecule) is not part of them; "
                        "use the same layer restriction when you analyse the zones")

    total = float(g["count"].sum())
    echo(f"profile axis  {ds.name}  sample {ds.sample}  axis {axis.length:.1f} um, {len(axis.coords)} vertices; "
         f"d {dmin:g}..{dmax:g} um; bin {args.bin:g} um; {'top label' if hard else 'posterior-weighted'}")
    echo("  molecules: " + ", ".join(f"{k} {v:,}" for k, v in counts.items()))
    layer_rows = []
    for ly in lays:
        sl = summ[summ.layer == ly.id]
        cov = float(sl["mass"].sum()) / total if total > 0 else float("nan")
        top = sl.nlargest(4, "mass")
        echo(f"  {ly.id:<18} coverage {cov:.3f}; top: "
             + ", ".join(f"{r.K}:{r.name} {r.share:.1%} (s50 {r.s_q50:.0f})" for r in top.itertuples()))
        layer_rows.append({"layer": ly.id, "coverage": cov,
                           "top": [{"K": int(r.K), "name": str(r.name), "share": float(r.share),
                                    "mean_s": float(r.mean_s), "s_q50": float(r.s_q50)} for r in top.itertuples()]})
    params = {"layers": [ly.id for ly in lays], "axis_vertices": axis.coords.round(3).tolist(),
              "axis_length_um": axis.length, "d_min": dmin, "d_max": dmax, "bin_um": args.bin,
              "depth_bin_um": args.depth_bin, "peak_min_count": args.peak_min_count,
              "weight": "top" if hard else "posterior", "weights": "count" if hard else "count*P over K1..K3",
              "masks": [[m, sorted(k)] for m, k in masks], "genes": genes, "zones": breaks, "bbox": args.bbox,
              "catalog_id": cat_id, "extract_pad_um": EXTRACT_PAD, "elapsed_s": round(time.time() - t0, 2),
              "sign_convention": PR.SIGN_CONVENTION}
    prov = tools.write_provenance(f"{out}.profile", inputs=inputs, outputs=outs, params=params,
                                  notes={"counts": counts, "joins": df.attrs.get("joins"), "zones": zones_info,
                                         "extract_roi_hash": roimod.roi_hash(ext)})
    for o in outs:
        echo(str(o))
    if prov:
        echo(str(prov))
    return {"dataset": ds.name, "sample": ds.sample, "layers": [ly.id for ly in lays],
            "axis_length_um": axis.length, "d_min": dmin, "d_max": dmax, "bin_um": args.bin,
            "weight": "top" if hard else "posterior", "counts": counts, "summary": layer_rows,
            "zones": zones_info, "catalog_id": cat_id, "sign_convention": PR.SIGN_CONVENTION,
            "outputs": [str(o) for o in outs], "provenance": str(prov) if prov else None}


# ================================================================ shared helpers of the newer subcommands

class _SkipSample(UserFixableError):
    """A Sample with nothing to test (no structure, too few units): exit 4 alone, skipped with --sample all."""


def _sample_keys(args):
    """Sample keys for --sample all (every Sample of a Multi-sample dataset), else [the --sample given]."""
    if (args.sample or "").lower() != "all":
        return [args.sample]
    from cartoagent.dataset import open_from_args
    try:
        ds = open_from_args(args, sample=None)
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or e.choices is None:
            raise
        return list(e.choices)
    return list(ds.samples) or [None]


def _gene_list(spec):
    return list(dict.fromkeys(g.strip() for g in str(spec).split(",") if g.strip())) if spec else []


def _layer_ks(spec, what):
    """'LAYER:K,K' -> (layer, sorted [K..])."""
    layer, sep, ks = str(spec).rpartition(":")
    try:
        vals = sorted({int(k) for k in ks.split(",") if k.strip()})
    except ValueError:
        vals = []
    if not sep or not layer.strip() or not vals:
        raise UserFixableError(f"{what} needs LAYER:K,K with integer K, got '{spec}'")
    return layer.strip(), vals


def _check_ks(ly, ks, what):
    n = ly.n_labels or 0
    bad = [k for k in ks if k < 0 or (n and k >= n)]
    if bad:
        raise UserFixableError(f"{what}: label(s) {bad} outside 0..{n - 1} of layer {ly.id}")


def _prefix(out, *parts):
    """OUT.<part>.<part> (each part file-name safe)."""
    p = Path(out)
    return p.parent / ".".join([p.name] + [M.safe_name(x) for x in parts if x not in (None, "")])


# ================================================================ profile distance

def _register_distance(sub):
    from cartoagent import profile_distance as PD
    p = sub.add_parser(
        "distance", help="gene trends with the distance to a structure (quasi-Poisson score tests, shape fits, "
                         "a shuffled-structure null)",
        description="Find structures (a mask from the density of --structure-genes, or of molecules whose top label "
                    "is one of --structure-factors), compute the distance to them on a 5 um grid (plus the tissue "
                    "edge and optional covariate masks), cut the host tissue into units (square bins or cells) and "
                    "test every gene for a log-linear trend of its unit counts with log2((d + 20) / 20) "
                    "(cartoagent.stats.poisson_trend_score, quasi-Poisson scaled; beta < 0 = lower farther from the "
                    "structures). Also: density, minor-gene and covariate-adjusted variants, subsets (near, clean, "
                    "structure size, host factor strata), a per-structure ring contrast, band profiles, shape fits "
                    "and, with --null shuffle:N, the same tests against randomly shifted structures. Values tuned "
                    "on one study have no default: give them as flags or in a Parameter file (module "
                    "profile_distance; other keys there: " + ", ".join(
                        k for k, v in PD.PARAMS.items() if v[1] != PD.REQUIRED) + "). Combine Samples with "
                    "`cartoagent profile meta`.")
    add_dataset_args(p, positional=True)
    add_output_args(p)
    st = p.add_mutually_exclusive_group(required=True)
    st.add_argument("--structure-genes", metavar="G,G",
                    help="genes whose molecule density marks the structures (e.g. hormone genes for islets)")
    st.add_argument("--structure-factors", metavar="LAYER:K,K",
                    help="labels whose molecules (top label K1) mark the structures, e.g. t12-f48:3,7")
    p.add_argument("--units", required=True, metavar="bins:UM|cells",
                   help="analysis units: square bins of UM um (e.g. bins:20; counts of the host molecules) or "
                        "segmented cells (all molecules of the cell; needs cell ids)")
    gs = p.add_mutually_exclusive_group(required=True)
    gs.add_argument("--genes", "-g", metavar="G,G", help="genes to report (the tests use every gene's counts for "
                                                          "the exposures either way)")
    gs.add_argument("--all-genes", action="store_true", help="report every gene with molecules")
    p.add_argument("--host-factors", metavar="LAYER:K,K",
                   help="host tissue: only molecules whose top label is one of K count in a bin, and a unit needs "
                        "--host-min-fraction of its molecules there (e.g. the acinar factors around islets). These "
                        "labels are also the strata of the factor-stratified tests. Default: every molecule is host")
    p.add_argument("--covariate", action="append", default=[], metavar="NAME=LAYER:K,K",
                   help="a covariate structure (e.g. duct=t12-f48:5): its mask (thresholds --covariate-min-*) gives "
                        "a distance that the adjusted test partials out, 'clean' units stay away from, and that is "
                        "tested as an alternative structure. Repeatable")
    p.add_argument("--exclude-genes", metavar="G,G",
                   help="genes left out of the exposure of the 'excl' test (e.g. abundant secreted enzymes whose "
                        "excess would push every other gene's share the other way)")
    p.add_argument("--bands", metavar="0,D1,D2,..",
                   help="distance bands in um for the band profiles, starting at 0 (the last is open-ended). No "
                        "default (a value tuned on one study: " + PD.PARAMS["bands_um"][2].split("(", 1)[1].rstrip(")")
                        + "); or " + PD.MOD + ".bands_um in --params")
    p.add_argument("--size-classes", metavar="S,L",
                   help="also test units (within near_um) whose nearest structure is < S and >= L um across "
                        "(estimates sizeS, sizeL); off by default")
    p.add_argument("--null", default="none", metavar="none|shuffle:N",
                   help="shuffled-structure null: N random rotations and shifts of the structure mask (default none). "
                        "Adds <estimate>_null_sd and _p_perm for frac, dens, adj and excl")
    p.add_argument("--seed", type=int, default=0, help="random seed of the null (default 0)")
    p.add_argument("--per-roi", action="store_true",
                   help="analyse the units of each -r ROI separately (pseudo-replicates, e.g. the separate tissue "
                        "fields of one section); the masks and distances still come from all ROIs together")
    for key in ("structure_sigma_um", "structure_min_fraction", "structure_min_density", "structure_min_area_um2",
                "structure_min_count", "unit_min_count", "host_min_fraction", "covariate_min_fraction",
                "covariate_min_density"):
        flag, _, prov = PD.PARAMS[key]
        metavar = ("UM" if key.endswith("_um") else "UM2" if key.endswith("_um2") else
                   "PER_UM2" if key.endswith("density") else "F" if key.endswith("fraction") else "N")
        p.add_argument(flag, type=float, default=None, metavar=metavar,
                       help=f"{prov.split(': ', 1)[1]}. No default (a value tuned on one dataset); or "
                            f"{PD.MOD}.{key} in --params")
    p.add_argument("--refresh", action="store_true", help="re-extract the molecules even when cached")
    S.add_source_arg(p)
    params.add_params_arg(p)
    _distance_image_args(p)
    p.set_defaults(func=run_distance)


DIST_IMAGE_COLORS = {"outside the tissue": "#ffffff", "tissue": "#d9d9d9", "small component": "#8c1a1a",
                     "structure": "#f28c1a"}
DIST_COVARIATE_COLORS = ("#2ca02c", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#bcbd22")


def _distance_image_args(p):
    """--map-image and its frame options (off by default: the outputs are then exactly as before)."""
    from cartoagent import orient as orientmod
    g = p.add_argument_group("map image for `plot panel` (optional)")
    g.add_argument("--map-image", action="store_true",
                   help="also write <p>.distance.map.image.png: the masks alone as a plain image (no axes, title "
                        "or key), one grid cell per pixel, and its <png>.json sidecar (µm bounds, µm per pixel, "
                        "orientation) as `cartoagent draw` writes it, so that `plot panel` can place it, give it a "
                        "scale bar and line it up with draw maps. Colours as in <p>.distance.map.png: white outside "
                        "the tissue, tissue light grey, structures orange, small components (pieces under the "
                        "structure size thresholds) dark red, covariate masks outlined; no distance contours or "
                        "unit dots. Rows run from the smallest y down (as `cartoagent draw`); give --orient yup to "
                        "turn it y up as in <p>.distance.map.png")
    g.add_argument("--map-scale", type=float, default=None, metavar="UM_PER_PX",
                   help="with --map-image: µm per pixel of the image (default: the run's grid, 5 µm unless "
                        "profile_distance.grid_um in --params says otherwise). A finer value "
                        "repeats each grid cell's colour, so that the image prints sharp; it must divide the grid "
                        "into a whole number of pixels (e.g. 2.5, 1 or 0.5 for a 5 µm grid)")
    orientmod.add_args(g)


def _distance_image_spec(args):
    """The --map-image options, checked before any work: None without --map-image (exit 4 when one of its options
    is given alone), else {'scale': µm/px or None, 'orient': Orient}."""
    from cartoagent import orient as orientmod
    turned = (str(getattr(args, "orient", None) or "raw").strip().lower() != "raw"
              or getattr(args, "rotate_deg", None) is not None or getattr(args, "rotate_smooth", None) is not None)
    if not getattr(args, "map_image", False):
        given = [f for f, on in (("--map-scale", args.map_scale is not None),
                                 ("--orient / --rotate-deg / --rotate-smooth", turned)) if on]
        if given:
            raise UserFixableError(f"{' and '.join(given)} set the map image: add --map-image")
        return None
    if args.map_scale is not None and not args.map_scale > 0:
        raise UserFixableError(f"--map-scale must be > 0 µm per pixel, got {args.map_scale:g}")
    return {"scale": args.map_scale, "orient": orientmod.Orient.from_args(args)}


def _distance_map_image(fields, path, spec):
    """<p>.distance.map.image.png + <png>.json: the masks of `fields` as a raw image (row 0 = the smallest y, as
    `cartoagent draw`), each grid cell n x n pixels, oriented by spec['orient'], with the draw sidecar
    (orient.write_sidecar). Returns (png, sidecar, record dict)."""
    from PIL import Image
    from scipy import ndimage
    from cartoagent import colors as colmod, orient as orientmod
    f = fields.frame
    grid = float(f.grid)
    scale = grid if spec["scale"] is None else float(spec["scale"])
    n = int(round(grid / scale))
    if n < 1 or abs(n * scale - grid) > 1e-6 * grid:
        raise UserFixableError(f"--map-scale {scale:g} does not divide the {grid:g} µm grid into whole pixels: give "
                               f"{grid:g} divided by a whole number, e.g. {grid:g}, {grid / 2:g}, {grid / 5:g} or "
                               f"{grid / 10:g}")
    rgb = colmod.hex_to_rgb
    up = (lambda a: np.repeat(np.repeat(a, n, axis=0), n, axis=1))
    img = np.empty((f.ny * n, f.nx * n, 3), dtype=np.uint8)
    img[:] = rgb(DIST_IMAGE_COLORS["outside the tissue"])
    img[up(fields.tissue.T > 0)] = rgb(DIST_IMAGE_COLORS["tissue"])
    img[up(fields.small_lab.T > 0)] = rgb(DIST_IMAGE_COLORS["small component"])
    img[up(fields.structure_lab.T > 0)] = rgb(DIST_IMAGE_COLORS["structure"])
    colors = dict(DIST_IMAGE_COLORS)
    for i, (name, m) in enumerate(fields.cov_masks.items()):
        if m.any():
            col = DIST_COVARIATE_COLORS[i % len(DIST_COVARIATE_COLORS)]
            mm = up(m.T > 0)
            img[mm & ~ndimage.binary_erosion(mm, border_value=0)] = rgb(col)
            colors[f"covariate {name} (outline)"] = col
    path = Path(path)
    Image.fromarray(img, "RGB").save(path)
    place = spec["orient"].place(f.x0, f.y0, scale, f.nx * n, f.ny * n)
    if not place.identity:
        place.apply_png(path)
    extra = {"kind": "distance-map", "drawn_by": "cartoagent profile distance --map-image", "grid_um": grid,
             "colors": colors, "note": "masks only: no distance contours, unit dots or key"}
    side = orientmod.write_sidecar(path, place, extra)
    rec = {"image": str(path), "sidecar": side, "um_per_px": scale, "grid_um": grid, "pixels_per_cell": n,
           "size": list(place.size), "orient": place.describe()["name"], "colors": colors}
    return path, side, rec


def _parse_units(spec):
    s = str(spec).strip().lower()
    if s == "cells":
        return "cells", None
    kind, sep, um = s.partition(":")
    if kind == "bins" and sep:
        try:
            v = float(um)
        except ValueError:
            v = 0.0
        if v > 0:
            return "bins", v
    raise UserFixableError(f"--units needs bins:UM (UM > 0) or cells, got '{spec}'")


def _parse_null(spec):
    s = str(spec or "none").strip().lower()
    if s in ("none", ""):
        return 0
    kind, sep, n = s.partition(":")
    if kind == "shuffle" and sep:
        try:
            v = int(n)
        except ValueError:
            v = 0
        if v >= 1:
            return v
    raise UserFixableError(f"--null needs none or shuffle:N (N >= 1), got '{spec}'")


def _covariate(spec):
    name, sep, rest = str(spec).partition("=")
    if not sep or not name.strip() or not all(c.isalnum() or c in "_-" for c in name.strip()):
        raise UserFixableError(f"--covariate needs NAME=LAYER:K,K (NAME letters, digits, '-', '_'), got '{spec}'")
    layer, ks = _layer_ks(rest, "--covariate")
    return name.strip(), layer, ks


def _distance_values(PD, P, host, covs):
    """Every value of the run, resolved before any work: REQUIRED ones from a flag or --params (else exit 4), the
    others with their stated default."""
    v = {}
    need = ["structure_sigma_um", "structure_min_fraction", "structure_min_density", "structure_min_area_um2",
            "structure_min_count", "unit_min_count"]
    need += ["host_min_fraction"] if host else []
    need += ["covariate_min_fraction", "covariate_min_density"] if covs else []
    for key in need:
        v[key] = float(P.get(PD.MOD, key, flag=PD.PARAMS[key][0]))
    for key, (flag, default, prov) in PD.PARAMS.items():
        if default != PD.REQUIRED:
            v[key] = P.get(PD.MOD, key, default=default, provenance=prov)
    if not v["structure_sigma_um"] > 0 or not v["grid_um"] > 0:
        raise UserFixableError("structure_sigma_um and grid_um must be > 0")
    for key in ("structure_min_fraction", "host_min_fraction", "covariate_min_fraction", "strata_min_share",
                "null_min_in_tissue"):
        if key in v and not 0 <= float(v[key]) <= 1:
            raise UserFixableError(f"{PD.MOD}.{key} must lie in 0..1, got {v[key]}")
    rings = [float(r) for r in v["paired_rings_um"]]
    if len(rings) != 4 or not (rings[0] < rings[1] <= rings[2] < rings[3]):
        raise UserFixableError(f"{PD.MOD}.paired_rings_um needs A0 < A1 <= B0 < B1, got {v['paired_rings_um']}")
    v["paired_rings_um"] = rings
    return v


def run_distance(args):
    from cartoagent import profile_distance as PD
    from cartoagent.dataset import open_from_args
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    kind, bin_um = _parse_units(args.units)
    spec = {"kind": kind, "bin_um": bin_um, "n_null": _parse_null(args.null),
            "size": PD.parse_pair(args.size_classes, "--size-classes") if args.size_classes else None,
            "struct_genes": _gene_list(args.structure_genes),
            "struct_fac": _layer_ks(args.structure_factors, "--structure-factors") if args.structure_factors else None,
            "host": _layer_ks(args.host_factors, "--host-factors") if args.host_factors else None,
            "covs": [_covariate(c) for c in args.covariate],
            "genes": _gene_list(args.genes), "excl": _gene_list(args.exclude_genes)}
    names = [c[0] for c in spec["covs"]]
    if len(set(names)) != len(names) or "edge" in names or "structure" in names or "small" in names:
        raise UserFixableError(f"--covariate names must be distinct and not edge, structure or small: {names}")
    if args.per_roi and len(args.roi) == 0:
        raise UserFixableError("--per-roi needs -r ROI files (one ROI per pseudo-replicate)")
    if spec["size"] and not spec["size"][0] <= spec["size"][1]:
        raise UserFixableError("--size-classes S,L needs S <= L")
    spec["map_image"] = _distance_image_spec(args)
    P = params.from_args(args)
    vals = _distance_values(PD, P, spec["host"], spec["covs"])
    bands = P.get(PD.MOD, "bands_um", flag=("--bands", args.bands))
    spec["edges"] = PD.parse_bands(",".join(f"{float(b):g}" for b in bands) if isinstance(bands, (list, tuple))
                                   else bands)
    spec["gates"] = P.report()
    multi = (args.sample or "").lower() == "all"
    results, skipped = [], []
    for s in _sample_keys(args):
        ds = open_from_args(args, sample=s)
        prefix = _prefix(out, ds.sample) if multi else out
        try:
            results.append(_distance_sample(PD, ds, args, vals, spec, prefix))
        except _SkipSample as e:
            if not multi:
                raise
            log.warning("%s/%s skipped: %s", ds.name, ds.sample, e)
            skipped.append({"sample": ds.sample, "reason": str(e)})
    if not results and skipped:
        raise UserFixableError("every Sample was skipped: " + "; ".join(f"{r['sample']}: {r['reason']}"
                                                                       for r in skipped))
    return {"dataset": results[0]["dataset"] if results else None, "units": args.units,
            "structure": args.structure_genes or args.structure_factors, "samples": results, "skipped": skipped,
            "gates": P.report(), "elapsed_s": round(time.time() - t0, 1),
            "outputs": [o for r in results for o in r.get("outputs", [])]}


def _distance_sample(PD, ds, args, vals, spec, prefix):
    from cartoagent import stats
    t0 = time.time()
    struct_fac, host, covs = spec["struct_fac"], spec["host"], spec["covs"]
    raw = ([struct_fac] if struct_fac else []) + ([host] if host else []) + [(lay, ks) for _, lay, ks in covs]
    lays, lid = [], {}
    for lay_raw, ks in raw:
        ly = laymod.resolve(ds, lay_raw)
        _check_ks(ly, ks, lay_raw)
        lid[lay_raw] = ly.id
        if ly.id not in {x.id for x in lays}:
            lays.append(ly)
    struct_genes = M._check_genes(ds, spec["struct_genes"]) or []
    genes = M._check_genes(ds, spec["genes"]) or []
    excl = M._check_genes(ds, spec["excl"]) or []
    rois = [r for path in args.roi for r in roimod.load_rois(path)]
    df = M.load_molecules(ds, rois=rois or None, layers=lays, refresh=args.refresh,
                          source=getattr(args, "source", "auto"))
    inputs = {"dataset": S.dataset_record(ds, df.attrs.get("route")), "sample": ds.sample,
              "route": df.attrs.get("route"), "rois": [str(r) for r in args.roi],
              "layers": [ly.id for ly in lays]}
    if tools.is_dry_run():
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
    if df.empty:
        raise _SkipSample(f"{ds.name}/{ds.sample}: no molecules (check -r)")
    x, y = df["x"].to_numpy(float), df["y"].to_numpy(float)
    cnt = df["count"].to_numpy(float)
    gcat = df["gene"].astype(str).astype("category")
    gene_names = np.asarray(gcat.cat.categories, dtype=object).astype(str)
    gcode = gcat.cat.codes.to_numpy().astype(np.int64)
    gidx = {g: i for i, g in enumerate(gene_names)}

    def k1(layer_raw):
        return df[f"{lid[layer_raw]}_K1"].to_numpy()

    if struct_genes:
        sig = np.isin(gcode, [gidx[g] for g in struct_genes if g in gidx])
        parts_sel = {g: gcode == gidx[g] for g in struct_genes if g in gidx}
    else:
        kk = k1(struct_fac[0])
        sig = np.isin(kk, struct_fac[1])
        parts_sel = {f"K{k}": kk == k for k in struct_fac[1]}
    host_m, sc, strata = None, None, []
    if host:
        kk = k1(host[0])
        host_m = np.isin(kk, host[1])
        strata = list(host[1])
        sc = np.full(len(df), -1, dtype=np.int64)
        for i, k in enumerate(strata):
            sc[kk == k] = i
    cell = None
    cid = df["cell_id"]
    cc = cid.astype(str).astype("category")
    codes = cc.cat.codes.to_numpy().astype(np.int64)
    bad = np.isin(np.asarray(cc.cat.categories, dtype=object).astype(str), list(M.NO_CELL))
    if (~bad).any():
        cell = np.where(bad[codes], -1, codes) if len(codes) else codes
    frame = PD.Frame.around(x, y, float(vals["grid_um"]))
    H_all = frame.hist(x, y, cnt)
    H_sig = frame.hist(x[sig], y[sig], cnt[sig])
    parts = {name: frame.hist(x[m], y[m], cnt[m]) for name, m in parts_sel.items()}
    cov_h = {}
    for name, lay_raw, ks in covs:
        m = np.isin(k1(lay_raw), ks)
        cov_h[name] = frame.hist(x[m], y[m], cnt[m])
    fields = PD.structure_fields(
        frame, H_all, H_sig, vals["structure_sigma_um"], vals["structure_min_fraction"],
        vals["structure_min_density"], vals["structure_min_area_um2"], vals["structure_min_count"],
        tissue_sigma_um=float(vals["tissue_sigma_um"]), tissue_rel=float(vals["tissue_rel_threshold"]),
        covariates=cov_h, cov_min_fraction=vals.get("covariate_min_fraction"),
        cov_min_density=vals.get("covariate_min_density"), signal_parts=parts)
    qc = fields.qc
    log.info("%s/%s: %d structures (median %s um), %.0f%% of the signal inside, tissue %.3f mm2", ds.name, ds.sample,
             qc["n_structures"], qc["median_structure_diameter_um"], 100 * qc["signal_in_structures"],
             qc["tissue_area_mm2"])
    outs = []
    tag = f"{ds.name}/{ds.sample}"
    if qc["n_structures"] == 0:
        raise _SkipSample(f"{tag}: no structure passes the mask thresholds ({qc['signal_molecules']} signal "
                          "molecules); check the structure genes or factors, or lower --structure-min-density / "
                          "--structure-min-fraction / --structure-min-area / --structure-min-count")
    units = PD.make_units(spec["kind"], x, y, gcode, cnt, fields, len(gene_names), host=host_m, strata_code=sc,
                          strata=strata, cell=cell, bin_um=spec["bin_um"] or 20.0)
    keep = PD.keep_units(units, vals["unit_min_count"], vals["host_min_fraction"] if host else None)
    units.table["keep"] = keep
    if args.all_genes:
        report_idx = list(range(len(gene_names)))
    else:
        missing = [g for g in genes if g not in gidx]
        if missing:
            log.warning("%s: no molecules of %s here; not reported", tag, ", ".join(missing))
        report_idx = [gidx[g] for g in genes if g in gidx]
        if not report_idx:
            raise _SkipSample(f"{tag}: none of the -g genes has molecules")
    excl_idx = [gidx[g] for g in excl if g in gidx]
    rings = vals["paired_rings_um"]
    opts = PD.TrendOptions(
        xform_offset=float(vals["xform_offset_um"]), minor_exclude=int(vals["minor_exclude"]),
        exclude_idx=excl_idx or None, paired_rings=tuple(rings), paired_min_exposure=float(vals["paired_min_exposure"]),
        near_um=float(vals["near_um"]), clean_cov_um=float(vals["clean_cov_um"]),
        clean_edge_um=float(vals["clean_edge_um"]), size_classes=spec["size"],
        min_test_units=int(vals["min_test_units"]), min_units=int(vals["min_units"]),
        strata_min_share=float(vals["strata_min_share"]), strata_min_exposure=float(vals["strata_min_exposure"]),
        covariates=tuple(c[0] for c in covs), null_n=spec["n_null"], null_tries=int(vals["null_tries"]),
        null_min_in_tissue=float(vals["null_min_in_tissue"]), seed=int(args.seed))
    # sample-level outputs: structures, units, grid, map
    outs.append(write_tsv(fields.structures, f"{prefix}.distance.structures.tsv"))
    outs.append(write_tsv(units.table.drop(columns=["base_keep"]), f"{prefix}.distance.units.tsv"))
    grid_path = Path(f"{prefix}.distance.grid.npz")
    np.savez_compressed(grid_path, **fields.arrays(), **{k: v for k, v in fields.frame.to_dict().items()})
    outs.append(grid_path)
    outs.append(_distance_map(fields, units.table, Path(f"{prefix}.distance.map.png"),
                              f"{tag}: {qc['n_structures']} structures, {int(keep.sum())} kept {spec['kind']}"))
    map_image = None
    if spec.get("map_image") is not None:
        png, side, map_image = _distance_map_image(fields, f"{prefix}.distance.map.image.png", spec["map_image"])
        outs += [png, side]
    reps = [(None, keep)]
    if args.per_roi:
        ux, uy = units.table["x"].to_numpy(), units.table["y"].to_numpy()
        reps = [(r.name, keep & roimod.contains_xy(r.geom, ux, uy)) for r in rois]
    rep_rows = []
    for rep, m in reps:
        rp = _prefix(prefix, rep) if rep is not None else prefix
        n_units = int(m.sum())
        if n_units < opts.min_units:
            msg = f"{tag}{'/' + rep if rep else ''}: {n_units} kept units (< {opts.min_units}); not tested"
            if rep is None:
                raise _SkipSample(msg + "; check --min-unit-count, --host-min-fraction and the host factors")
            log.warning(msg)
            rep_rows.append({"replicate": rep, "n_units": n_units, "skipped": msg})
            continue
        Uk = PD.subset_units(units, m)
        S_, prow, null = PD.trend_tests(Uk, report_idx, gene_names, opts, fields)
        for c in [c for c in S_.columns if c.endswith("_p")]:
            p_ = S_[c].to_numpy(float)
            q = np.full(len(p_), np.nan)
            ok = np.isfinite(p_)
            if ok.any():
                q[ok] = stats.bh(p_[ok])
            S_.insert(S_.columns.get_loc(c) + 1, c[:-2] + "_q", q)
        for i, (col, val) in enumerate((("dataset", ds.name), ("sample", ds.sample), ("replicate", rep or ""),
                                        ("unit", args.units))):
            S_.insert(1 + i, col, val)
        d = Uk.table["d_structure"].to_numpy(float)
        rnames = gene_names[report_idx]
        Xr = Uk.X[:, report_idx].tocsr()
        bands = PD.band_profile(Xr, Uk.t, d, rnames, spec["edges"])
        order = np.argsort(-np.nan_to_num(np.abs(S_["frac_z"].to_numpy(float)), nan=0.0), kind="stable")
        top = order[:int(vals["shape_top"])]
        cn, tt, mid = PD.fine_profile(Xr[:, top].tocsr(), Uk.t, d, float(vals["shape_min_exposure"]))
        shape = (PD.shape_fits(cn, tt, mid, rnames[top], offset=opts.xform_offset)
                 if len(mid) >= int(vals["shape_min_bands"]) else pd.DataFrame(columns=PD.SHAPE_COLS))
        rep_outs = [write_tsv(S_, f"{rp}.distance.stats.tsv"), write_tsv(bands, f"{rp}.distance.bands.tsv"),
                    write_tsv(shape, f"{rp}.distance.shape.tsv")]
        if prow:
            rep_outs.append(write_tsv(pd.DataFrame(prow), f"{rp}.distance.paired.tsv"))
        if strata:
            fb, ft = PD.factor_tables(Uk, d, spec["edges"], rings[1], rings[3], offset=opts.xform_offset)
            rep_outs += [write_tsv(fb, f"{rp}.distance.factors.tsv"), write_tsv(ft, f"{rp}.distance.factors_trend.tsv")]
        z = S_["frac_z"].to_numpy(float)
        q = S_["frac_q"].to_numpy(float)
        sig_n = int(np.nansum(q < 0.05))
        lo = S_.loc[np.argsort(np.nan_to_num(z, nan=0.0))[:5]]
        hi = S_.loc[np.argsort(-np.nan_to_num(z, nan=0.0))[:5]]
        row = {"replicate": rep, "n_units": n_units, "genes_tested": int(np.isfinite(z).sum()),
               "frac_q_lt_0.05": sig_n, "n_perm": int(S_["n_perm"].iloc[0]) if "n_perm" in S_ else 0,
               "lower_farther": [{"gene": r.gene, "beta": float(r.frac_beta), "z": float(r.frac_z)}
                                 for r in lo.itertuples() if np.isfinite(r.frac_z) and r.frac_z < 0],
               "higher_farther": [{"gene": r.gene, "beta": float(r.frac_beta), "z": float(r.frac_z)}
                                  for r in hi.itertuples() if np.isfinite(r.frac_z) and r.frac_z > 0],
               "shapes": shape["best"].value_counts().to_dict() if len(shape) else {}}
        prov = tools.write_provenance(
            f"{rp}.distance", inputs=inputs, outputs=outs + rep_outs,
            params={"units": args.units, "structure_genes": spec["struct_genes"], "structure_factors": struct_fac,
                    "host_factors": host, "covariates": covs, "exclude_genes": spec["excl"], "bands": spec["edges"],
                    "size_classes": spec["size"], "null": args.null, "seed": args.seed, "replicate": rep,
                    "values": vals, "gates": spec.get("gates"),
                    "frame": fields.frame.to_dict(),
                    **({"map_image": map_image} if map_image is not None else {})},
            notes={"qc": qc, "n_units_total": int(len(units.table)), "n_units_kept": n_units,
                   "joins": df.attrs.get("joins"), "statistics": "cartoagent.stats.poisson_trend_score; q = "
                   "stats.bh over the genes with a finite p; p_perm = empirical over the null draws"})
        rep_outs += [prov] if prov else []
        outs += rep_outs
        rep_rows.append(row)
        echo(f"profile distance  {tag}{' [' + rep + ']' if rep else ''}  {n_units} {spec['kind']}, "
             f"{row['genes_tested']} genes tested, {sig_n} with frac q < 0.05")
        for nm in ("lower_farther", "higher_farther"):
            if row[nm]:
                echo(f"  {nm.replace('_', ' ')}: " + ", ".join(f"{r['gene']} z {r['z']:.1f}" for r in row[nm]))
    for o in outs:
        echo(str(o))
    return {"dataset": ds.name, "sample": ds.sample, "qc": qc, "n_units": int(len(units.table)),
            "n_units_kept": int(keep.sum()), "replicates": rep_rows, "elapsed_s": round(time.time() - t0, 1),
            "outputs": [str(o) for o in outs]}


def _distance_map(fields, units, path, title):
    """Tissue (light grey), structures (orange), small components (dark red), covariate masks (outlined), kept unit
    centres (dots), distance contours at 50 / 100 / 200 um; y up as in CartoScope."""
    from cartoagent import plotting as pl
    plt = pl.plt
    pl.style()
    f = fields.frame
    ext = [f.x0, f.x0 + f.nx * f.grid, f.y0, f.y0 + f.ny * f.grid]
    rgb = np.ones((f.ny, f.nx, 3))
    rgb[fields.tissue.T > 0] = (0.85, 0.85, 0.85)
    rgb[fields.small_lab.T > 0] = (0.55, 0.1, 0.1)
    rgb[fields.structure_lab.T > 0] = (0.95, 0.55, 0.1)
    w = (ext[1] - ext[0]) / max(ext[3] - ext[2], 1e-9)
    fig, ax = plt.subplots(figsize=(min(10, max(4, 6 * w)), 6))
    ax.imshow(rgb, origin="lower", extent=ext, interpolation="nearest")
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], marker="s", ls="", color=c, label=lab) for c, lab in
               (((0.95, 0.55, 0.1), "structure"), ((0.55, 0.1, 0.1), "small component"), ((0.85, 0.85, 0.85), "tissue"))]
    cov_colors = ("#2ca02c", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#bcbd22")
    for i, (name, m) in enumerate(fields.cov_masks.items()):
        if m.any():
            col = cov_colors[i % len(cov_colors)]
            ax.contour(m.T.astype(float), levels=[0.5], extent=ext, colors=[col], linewidths=0.8)
            handles.append(Line2D([], [], color=col, lw=0.8, label=f"covariate {name}"))
    d = np.where(fields.d_structure >= 1e5, np.nan, fields.d_structure)
    if np.isfinite(d).any():
        ax.contour(d.T, levels=[50, 100, 200], extent=ext, colors="#3366aa", linewidths=0.4, linestyles="--")
        handles.append(Line2D([], [], color="#3366aa", lw=0.4, ls="--", label="50, 100, 200 µm"))
    handles.append(Line2D([], [], marker="o", ls="", ms=1.5, color="#222222", label="kept unit"))
    ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False, fontsize=6)
    k = units["keep"].to_numpy() if "keep" in units else np.ones(len(units), bool)
    ax.scatter(units["x"].to_numpy()[k], units["y"].to_numpy()[k], s=0.3, c="#222222", lw=0, rasterized=True)
    ax.set_aspect("equal")
    ax.set_title(title, fontsize=7)
    ax.set_xlabel("x (µm)")
    ax.set_ylabel("y (µm)")
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return path


# ================================================================ profile band

def _register_band(sub):
    p = sub.add_parser(
        "band", help="depth and arc coordinates along a curved band (layered tissue) around a centre",
        description="A curved band of tissue (cornea, epidermis, cortex) seen from a centre point: its inner and outer "
                    "boundary per angle bin come from the band molecules (--band-mask labels and/or -r ROI; the "
                    "--quantiles of their radius, smoothed over 5 bins), then every band molecule gets an arc "
                    "position along the band's mid-line (um, from --theta T0) and a relative depth (0 = outer "
                    "surface, 1 = inner surface). Label mass and gene counts are summed by depth, by arc position "
                    "and by both, in the `profile axis` table layout (aggregation only; test layers with `cartoagent "
                    "composition / markers / de region` on ROIs).")
    add_dataset_args(p, positional=True)
    add_output_args(p)
    p.add_argument("--center", required=True, metavar="X,Y", help="centre of the band's curvature, um")
    p.add_argument("--theta", required=True, metavar="T0,T1",
                   help="angle range in degrees, counter-clockwise from +x in the y-up frame (CartoScope view); "
                        "T1 < T0 wraps through 180, e.g. 120,-120")
    p.add_argument("--band-mask", action="append", default=[], metavar="LAYER:K,K",
                   help="band molecules: top label (K1) in LAYER is one of K. Repeatable (all must hold)")
    p.add_argument("--depth", default="20", metavar="N|E0,E1,..",
                   help="depth bins: N equal bins of the relative depth (default 20) or edges in 0..1 (e.g. "
                        "0,0.3,0.8,1 for three layers)")
    p.add_argument("--arc-bin", type=float, default=50.0, help="bin width along the arc, um (default 50)")
    p.add_argument("--angle-bins", type=int, default=180,
                   help="angle bins of the boundary estimate (default 180; at least 5 band molecules each)")
    p.add_argument("--quantiles", default="0.01,0.99", metavar="Q0,Q1",
                   help="radius quantiles taken as the inner and outer boundary per angle bin (default 0.01,0.99; "
                        "0,1 = the extreme molecules)")
    p.add_argument("--layers", "-l", help="comma list of layers to profile (default: the model)")
    p.add_argument("--genes", "-g", metavar="G1,G2", help="genes: counts per depth bin -> <out>.band.depth.genes.tsv")
    p.add_argument("--weight", choices=("posterior", "top"), default="posterior",
                   help="posterior (count*P over K1..K3, default) or top (count of K1)")
    p.add_argument("--catalog-id", default=None, help="catalogId of the band ROI file (default: the Dataset's)")
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in um (clips the ROIs, or replaces them)")
    p.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    S.add_source_arg(p)
    _allow_negative_lists(p)
    p.set_defaults(func=run_band)


def run_band(args):
    from cartoagent import profile_distance as PD
    from cartoagent.dataset import open_from_args
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    cx, cy = PD.parse_pair(args.center, "--center")
    th0, th1 = PD.parse_pair(args.theta, "--theta")
    q = PD.parse_pair(args.quantiles, "--quantiles")
    if not 0 <= q[0] < q[1] <= 1:
        raise UserFixableError(f"--quantiles needs 0 <= Q0 < Q1 <= 1, got '{args.quantiles}'")
    if args.angle_bins < 5 or args.arc_bin <= 0:
        raise UserFixableError("--angle-bins must be >= 5 and --arc-bin > 0")
    dedges = PD.parse_depth(args.depth)
    masks = PR.parse_masks(args.band_mask)
    if not masks and not args.roi and not args.bbox:
        raise UserFixableError("give the band with --band-mask LAYER:K,K and/or -r ROI (else every molecule of the "
                               "Sample is the band)")
    genes = _gene_list(args.genes)
    ds = open_from_args(args)
    lays = laymod.resolve_many(ds, args.layers)
    mask_lays = [laymod.resolve(ds, m) for m, _ in masks]
    masks = [(ml.id, ks) for ml, (_, ks) in zip(mask_lays, masks)]
    load = lays + [m for m in mask_lays if m.id not in {ly.id for ly in lays}]
    genes = M._check_genes(ds, genes) or []
    rois = _rois(args)
    df = M.load_molecules(ds, rois=rois or None, layers=load, refresh=args.refresh, source=args.source)
    inputs = {"dataset": S.dataset_record(ds, df.attrs.get("route")), "sample": ds.sample, "model": ds.model,
              "route": df.attrs.get("route"), "rois": [str(r) for r in args.roi]}
    if tools.is_dry_run():
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
    sel = np.ones(len(df), bool)
    counts = {"extracted": int(len(df))}
    for layer, ks in masks:
        sel &= np.isin(df[f"{layer}_K1"].to_numpy(), list(ks))
        counts[f"mask {layer}:{','.join(map(str, sorted(ks)))}"] = int(sel.sum())
    g = df.loc[sel].reset_index(drop=True)
    if len(g) < 5:
        raise UserFixableError("fewer than 5 band molecules: check --band-mask and -r")
    edges, rin, rout = PD.polar_band(cx, cy, g["x"].to_numpy(), g["y"].to_numpy(), th0, th1, nbins=args.angle_bins,
                                     q=q)
    _, arcv, depth, thick = PD.band_coords(cx, cy, edges, rin, rout, g["x"].to_numpy(), g["y"].to_numpy())
    counts["in_angle_range"] = int(np.isfinite(arcv).sum())
    inside = np.isfinite(arcv) & (depth >= dedges[0]) & (depth <= dedges[-1])
    counts["in_depth_range"] = int(inside.sum())
    g = g.loc[inside].reset_index(drop=True)
    if g.empty:
        raise UserFixableError("no band molecule within the angle and depth ranges: check --center and --theta")
    g["depth"], g["arc"] = depth[inside], arcv[inside]
    arc_len = float((np.radians(np.diff(edges)) * (rin + rout) / 2).sum())
    aedges = PR.bin_edges(arc_len, args.arc_bin)
    hard = args.weight == "top"
    gd = g.assign(s=g["depth"], d=g["arc"])
    ga = g.assign(s=g["arc"], d=g["depth"])
    outs = [write_tsv(PR.profile_table(ds, gd, lays, dedges, hard=hard), f"{out}.band.depth.tsv"),
            write_tsv(PR.profile_table(ds, ga, lays, aedges, hard=hard), f"{out}.band.arc.tsv"),
            write_tsv(PR.profile2d_table(ds, ga, lays, aedges, dedges, hard=hard), f"{out}.band2d.tsv")]
    if genes:
        outs.append(write_tsv(PR.genes_table(gd, genes, dedges), f"{out}.band.depth.genes.tsv"))
    geo = {"center": [cx, cy], "theta": [th0, th1], "angle_edges_deg": edges.round(4).tolist(),
           "r_in_um": rin.round(3).tolist(), "r_out_um": rout.round(3).tolist(), "arc_length_um": round(arc_len, 3),
           "depth_edges": [float(v) for v in dedges], "arc_bin_um": args.arc_bin, "quantiles": list(q),
           "median_thickness_um": float(np.nanmedian(rout - rin)), "frame": "um, y up (CartoScope view)",
           "depth": "0 = outer surface (largest radius), 1 = inner surface"}
    gpath = Path(f"{out}.band.geometry.json")
    gpath.write_text(json.dumps(geo, indent=1) + "\n")
    outs.append(gpath)
    poly = PD.band_polygon(cx, cy, edges, rin, rout)
    if rois:
        poly = poly.intersection(roimod.union(rois).geom)
    cat_id = _catalog_id(args, ds)
    if not poly.is_empty:
        outs.append(roimod.write_roi(Path(f"{out}.band.roi.geojson"), roimod.exterior_only(poly), f"{out.name}_band",
                                     catalog_id=cat_id, dataset=ds))
    prov = tools.write_provenance(
        f"{out}.band", inputs=inputs, outputs=outs,
        params={"center": [cx, cy], "theta": [th0, th1], "depth_edges": [float(v) for v in dedges],
                "arc_bin_um": args.arc_bin, "angle_bins": args.angle_bins, "quantiles": list(q),
                "masks": [[m, sorted(k)] for m, k in masks], "layers": [ly.id for ly in lays], "genes": genes,
                "weight": args.weight, "elapsed_s": round(time.time() - t0, 2)},
        notes={"counts": counts, "joins": df.attrs.get("joins")})
    echo(f"profile band  {ds.name}  sample {ds.sample}  centre {cx:g},{cy:g}  theta {th0:g}..{th1:g}: arc "
         f"{arc_len:.0f} um, median thickness {geo['median_thickness_um']:.0f} um, {counts['in_depth_range']:,} "
         f"molecules")
    for o in outs + ([prov] if prov else []):
        echo(str(o))
    return {"dataset": ds.name, "sample": ds.sample, "arc_length_um": arc_len,
            "median_thickness_um": geo["median_thickness_um"], "counts": counts,
            "layers": [ly.id for ly in lays], "outputs": [str(o) for o in outs],
            "provenance": str(prov) if prov else None}


# ================================================================ profile meta

def _register_meta(sub):
    p = sub.add_parser(
        "meta", help="combine `profile distance` stats tables across Samples and donors (DerSimonian-Laird)",
        description="Per gene and estimate of the `profile distance` stats tables: the Samples (or pseudo-replicates) "
                    "of one donor are combined by an inverse-variance fixed effect, then the donors by "
                    "DerSimonian-Laird random effects (tau2, I2), with BH q over genes (cartoagent.stats). "
                    "Estimates with a shuffled-structure null are also combined calibrated (<estimate>_cal: each "
                    "Sample's se times max(1, null sd)): frac, dens, adj and excl use their own null sd; minor, "
                    "near, clean, sizeS, sizeL and the strata F<k> use the frac null sd and clean_dens the dens "
                    "null sd; small, edge, d_<cov> and paired are not calibrated. All tables must use one unit "
                    "kind (bins or cells), else exit 4. The band tables next to the stats files are pooled per "
                    "donor and give the rim / far contrast per donor; shape fits are tallied.")
    p.add_argument("stats", nargs="+", metavar="STATS.tsv", help="<prefix>.distance.stats.tsv files")
    add_output_args(p)
    p.add_argument("--donor-field", default="donor",
                   help="the donor of each table: a column of --sample-sheet, or of the stats table itself; "
                        "'sample' makes each Sample its own donor (its pseudo-replicates pool), 'replicate' each "
                        "table (default: donor)")
    p.add_argument("--sample-sheet", metavar="TSV",
                   help="TSV with a 'sample' column (a Sample key, dataset/sample, or dataset/sample/replicate) "
                        "and the --donor-field column")
    p.add_argument("--min-units", type=int, default=None,
                   help="leave out tables with fewer kept units (the islet study used 300); default: keep all")
    p.add_argument("--rim", type=float, default=None, metavar="UM",
                   help="rim = distance bands ending at or before this, um. No default (a value tuned on one study: "
                        "the islet study used 40); or profile_distance.rim_um in --params")
    p.add_argument("--far", type=float, default=None, metavar="UM",
                   help="far = distance bands starting at or after this, um. No default (a value tuned on one study: "
                        "the islet study used 200); or profile_distance.far_um in --params")
    params.add_params_arg(p)
    p.set_defaults(func=run_meta)


def _first(df, col):
    if col not in df.columns or not len(df):
        return ""
    v = df[col].iloc[0]
    return "" if pd.isna(v) else str(v)


def _donor_of(field, df, label, dset, sample, rep, sheet):
    if field == "sample":
        return f"{dset}/{sample}" if dset else sample
    if field in ("replicate", "label"):
        return label
    if sheet is not None:
        key = "sample" if "sample" in sheet.columns else sheet.columns[0]
        if field not in sheet.columns:
            raise UserFixableError(f"--sample-sheet has no column '{field}' (columns: {', '.join(sheet.columns)})")
        look = dict(zip(sheet[key].astype(str), sheet[field].astype(str)))
        for cand in (label, f"{dset}/{sample}", sample, rep):
            if cand and cand in look:
                return look[cand]
        raise UserFixableError(f"{label}: not in --sample-sheet (column '{key}')")
    if field in df.columns:
        return _first(df, field)
    raise UserFixableError(f"no donor for {label}: '{field}' is not a column of the stats table; give "
                           "--sample-sheet TSV, or --donor-field sample (each Sample its own donor)")


def run_meta(args):
    from cartoagent import profile_distance as PD
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    sheet = None
    if args.sample_sheet:
        if not Path(args.sample_sheet).exists():
            raise UserFixableError(f"--sample-sheet not found: {args.sample_sheet}")
        sheet = read_tsv(args.sample_sheet, dtype=str)
    frames, donors, info, bands, shapes = {}, {}, [], [], []
    for path in args.stats:
        if not Path(path).exists():
            raise UserFixableError(f"stats table not found: {path}")
        df = read_tsv(path)
        if "gene" not in df.columns or not PD.estimates_in(df):
            raise UserFixableError(f"{path}: not a `profile distance` stats table (needs gene and <estimate>_beta "
                                   "_se _z columns)")
        dset, sample, rep = _first(df, "dataset"), _first(df, "sample"), _first(df, "replicate")
        label = "/".join(v for v in (dset, sample, rep) if v) or Path(path).name
        if label in frames:
            raise UserFixableError(f"two stats tables for {label}: {path}")
        n_units = int(df["n_units"].iloc[0]) if "n_units" in df.columns and len(df) else 0
        donor = _donor_of(args.donor_field, df, label, dset, sample, rep, sheet)
        row = {"label": label, "donor": donor, "file": str(path), "n_units": n_units, "unit": _first(df, "unit"),
               "used": True}
        if args.min_units is not None and n_units < args.min_units:
            row["used"] = False
            info.append(row)
            log.warning("%s: %d units (< --min-units %d); left out", label, n_units, args.min_units)
            continue
        info.append(row)
        frames[label] = df.set_index("gene")
        donors[label] = donor
        for kind, lst in (("bands", bands), ("shape", shapes)):
            side = Path(str(path).replace(".distance.stats.tsv", f".distance.{kind}.tsv"))
            if side != Path(path) and side.exists():
                t = read_tsv(side)
                if len(t):
                    t["label"] = label
                    lst.append(t)
    if not frames:
        raise UserFixableError("no stats table left to combine (check --min-units)")
    units = sorted({r["unit"] for r in info if r["used"]})
    kinds = sorted({u.split(":")[0] for u in units if u})
    if len(kinds) > 1:
        bad = "; ".join(f"{r['label']}: {r['unit']}" for r in info if r["used"])
        raise UserFixableError(f"the tables mix unit kinds ({', '.join(kinds)}): bin and cell estimates of the same "
                               f"name measure different things and are not combined. Run `profile meta` once per "
                               f"unit kind ({bad})")
    if len(units) > 1:
        log.warning("the tables use different bin sizes (%s): their estimates are combined as given",
                    ", ".join(units))
    P = params.from_args(args)
    rim_um = far_um = None
    if bands:                                   # the rim / far contrast needs both; read them before any write
        rim_um = float(P.get(PD.MOD, "rim_um", flag="--rim"))
        far_um = float(P.get(PD.MOD, "far_um", flag="--far"))
        if not 0 < rim_um <= far_um:
            raise UserFixableError(f"--rim / --far: need 0 < rim <= far, got rim {rim_um:g}, far {far_um:g}")
    outs = []
    M_ = PD.meta_table(frames, donors)
    outs.append(write_tsv(M_, f"{out}.meta.genes.tsv"))
    outs.append(write_tsv(pd.DataFrame(info), f"{out}.meta.samples.tsv"))
    rim_n = 0
    if bands:
        D = PD.pool_bands(pd.concat(bands, ignore_index=True), donors)
        outs.append(write_tsv(D, f"{out}.meta.bands_donor.tsv"))
        R = PD.rim_contrast(D, rim_um, far_um)
        rim_n = len(R)
        outs.append(write_tsv(R, f"{out}.meta.rim.tsv"))
    if shapes:
        outs.append(write_tsv(PD.shape_summary(pd.concat(shapes, ignore_index=True)), f"{out}.meta.shape.tsv"))
    n_donors = len(set(donors.values()))
    prov = tools.write_provenance(
        f"{out}.meta", inputs={"stats": [str(p) for p in args.stats], "sample_sheet": args.sample_sheet},
        outputs=outs, params={"donor_field": args.donor_field, "min_units": args.min_units, "rim_um": rim_um,
                              "far_um": far_um, "gates": P.report(), "elapsed_s": round(time.time() - t0, 2)},
        notes={"donors": donors, "statistics": "stats.fixed_effect within donor, stats.dersimonian_laird and "
                                                "stats.heterogeneity across donors, stats.bh over genes"})
    est = [c[:-2] for c in M_.columns if c.endswith("_z") and not c.startswith("frac_z_per")]
    summary = {}
    for e in est:
        qc_ = f"{e}_q"
        if qc_ in M_.columns:
            summary[e] = int((M_[qc_] < 0.05).sum())
    echo(f"profile meta  {len(frames)} tables, {n_donors} donors, {len(M_)} genes; estimates with q < 0.05: "
         + ", ".join(f"{k} {v}" for k, v in summary.items()))
    for o in outs + ([prov] if prov else []):
        echo(str(o))
    return {"n_tables": len(frames), "n_donors": n_donors, "donors": donors, "n_genes": int(len(M_)),
            "estimates": est, "q_lt_0.05": summary, "rim_genes": rim_n, "gates": P.report(), "outputs": [str(o) for o in outs],
            "provenance": str(prov) if prov else None}


# ================================================================ profile axis-options / axis-pick

def _register_axis_options(sub):
    from cartoagent import axis_options as AO
    p = sub.add_parser(
        "axis-options", help="candidate axes (centre lines) through a factor mask, for the user to pick",
        description="Trace every candidate centre line through the hexagons of a factor mask (e.g. the cartilage "
                    "factors along a spine): pieces of the mask joined at each --links distance, one chain (the "
                    "longest path) per piece with >= --min-points hexagons, numbered longest first. Writes the "
                    "options table and figure and exits 3 with the options: look at PREFIX.options.png, pick a link "
                    "and chain(s), then run `cartoagent profile axis-pick PREFIX --link L --chains I[,J]`. Nothing "
                    "is merged or dropped silently; pieces under --min-points are logged.")
    add_dataset_args(p, positional=True)
    add_output_args(p)
    p.add_argument("--factors", required=True, metavar="K,K", help="factors of --model whose hexagons form the mask")
    p.add_argument("--min-posterior", type=float, default=None,
                   help="a hexagon is in the mask when its posteriors over --factors sum to >= this (default: its "
                        "top factor is one of --factors)")
    p.add_argument("--links", metavar="UM,UM",
                   help="link distances in um, e.g. 200,400,600 (a choice per tissue: no default; or "
                        f"{AO.MOD}.links_um in --params)")
    p.add_argument("--min-points", type=int, default=None,
                   help="pieces with fewer hexagons get no chain (no default; or "
                        f"{AO.MOD}.min_points in --params; the earlier analysis used 30 on a mouse spine)")
    p.add_argument("--sections", default="none", metavar="none|auto|FILE",
                   help="Tissue sections: none (one), auto (detected on all the model's hexagons: needs "
                        "--sections-gap-um and --sections-min-mm2) or an npz (a raster with sections and "
                        "um_per_bin, or x, y, section rows). Chains stay inside each section")
    p.add_argument("--sections-gap-um", type=float, default=None,
                   help="--sections auto: glass wider than this separates sections, um (or "
                        "sections.hexagon_gap_um in --params)")
    p.add_argument("--sections-min-mm2", type=float, default=None,
                   help="--sections auto: smaller pieces join the nearest section, mm2 (or sections.hexagon_min_mm2)")
    p.add_argument("--sections-small-slide-share", type=float, default=None,
                   help="--sections auto: floor when no piece reaches --sections-min-mm2 (or "
                        "sections.hexagon_small_slide_share)")
    p.add_argument("--max-chains", type=int, default=AO.MAX_CHAINS,
                   help=f"chains drawn and offered per panel (default {AO.MAX_CHAINS}; the table lists all)")
    p.add_argument("--refresh", action="store_true", help="re-extract the hexagons even when cached")
    S.add_source_arg(p, "Route of the hexagons: auto (a Run directory's <s>.<model>.results.tsv.gz when it is "
                        "there, else the Catalog's hexagon PMTiles), pmtiles (the Catalog route) or fic (exit 4 when "
                        "unavailable) [auto]")
    params.add_params_arg(p)
    p.set_defaults(func=run_axis_options)


def _floats(spec, what):
    try:
        v = [float(t) for t in str(spec).split(",") if t.strip()]
    except ValueError:
        v = []
    if not v or any(not x > 0 for x in v):
        raise UserFixableError(f"{what} needs positive numbers N,N, got '{spec}'")
    return v


def run_axis_options(args):
    from cartoagent import axis_options as AO, hexgrid
    from cartoagent.dataset import open_from_args
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    P = params.from_args(args)
    links = P.get(AO.MOD, "links_um", flag=("--links", _floats(args.links, "--links") if args.links else None))
    links = _floats(",".join(str(v) for v in (links if isinstance(links, (list, tuple)) else [links])), "links_um")
    min_points = int(P.get(AO.MOD, "min_points", flag="--min-points"))
    try:
        factors = sorted({int(k) for k in str(args.factors).split(",") if k.strip()})
    except ValueError:
        factors = []
    if not factors:
        raise UserFixableError(f"--factors needs integers K,K, got '{args.factors}'")
    ds = open_from_args(args)
    mid = ds.entry(args.model)["id"]
    K = ds.n_factors(mid)
    bad = [k for k in factors if not 0 <= k < K]
    if bad:
        raise UserFixableError(f"--factors {bad} outside 0..{K - 1} of {mid}")
    rois = [r for path in args.roi for r in roimod.load_rois(path)]
    hexes = M.load_hexes(ds, rois=rois or None, model=mid, refresh=args.refresh, source=args.source)
    if tools.is_dry_run():
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample, "model": mid}
    if hexes is None or not len(hexes):
        raise UserFixableError(f"{ds.name}/{ds.sample}: no hexagons of {mid} here")
    bg = hexes[["x", "y"]].to_numpy(float)
    if args.min_posterior is not None:
        mask = hexes[[k for k in factors]].to_numpy(float).sum(axis=1) >= args.min_posterior
        rule = f"sum of posteriors over {factors} >= {args.min_posterior:g}"
    else:
        mask = np.isin(hexes["topK"].to_numpy(), factors)
        rule = f"top factor in {factors}"
    xy = bg[mask]
    sec_spec = str(args.sections or "none")
    lattice = None
    gap = min_mm2 = share = None
    if sec_spec != "none":
        lattice = hexgrid.sample_pitch(bg)
        if sec_spec == "auto":
            gap = P.get("sections", "hexagon_gap_um", flag="--sections-gap-um")
            min_mm2 = P.get("sections", "hexagon_min_mm2", flag="--sections-min-mm2")
            share = P.get("sections", "hexagon_small_slide_share", flag="--sections-small-slide-share",
                          default=params.UNMEASURED)
            share = None if params.is_unmeasured(share) else share
        elif not Path(sec_spec).exists():
            raise UserFixableError(f"--sections: none, auto or an npz file; {sec_spec} not found")
    sec = AO.section_ids(xy, bg, sec_spec, lattice_um=lattice, gap_um=gap, min_mm2=min_mm2, small_slide_share=share)
    gates = []
    rows, by = AO.options(xy, sec, links, min_points, log=gates.append)
    for line in gates:
        log.info(line)
    outs = [write_tsv(pd.DataFrame(rows, columns=AO.FIELDS), f"{out}.options.tsv")]
    outs.append(AO.options_figure(xy, bg, sec, links, by, Path(f"{out}.options.png"), max_chains=args.max_chains))
    npz = Path(f"{out}.options.npz")
    np.savez_compressed(npz, xy=xy, section=np.asarray(sec, int), bg=bg)
    meta = {"dataset": ds.name, "sample": ds.sample, "model": mid, "factors": factors, "mask_rule": rule,
            "rois": [str(r) for r in args.roi], "links_um": links, "min_points": min_points,
            "um_per_unit": 1.0, "step_um": AO.STEP_UM, "sections": sec_spec, "lattice_um": lattice,
            "n_mask_points": int(len(xy)), "n_background_points": int(len(bg))}
    jpath = Path(f"{out}.options.json")
    jpath.write_text(json.dumps(meta, indent=1) + "\n")
    outs += [npz, jpath]
    prov = tools.write_provenance(f"{out}.options", inputs={"dataset": S.dataset_record(ds, hexes.attrs.get("route")),
                                                            "sample": ds.sample, "model": mid,
                                                            "route": hexes.attrs.get("route"),
                                                            "hexagons": hexes.attrs.get("source")},
                                  outputs=outs, params={**meta, "elapsed_s": round(time.time() - t0, 2)},
                                  notes={"gates": gates, "values": P.report()})
    multi = len(set(np.asarray(sec).tolist())) > 1
    result = {"dataset": ds.name, "sample": ds.sample, "model": mid, "factors": factors, "n_mask_points": len(xy),
              "links_um": links, "min_points": min_points, "options": rows, "gates": P.report(),
              "gate_log": gates, "outputs": [str(o) for o in outs], "provenance": str(prov) if prov else None}
    for o in outs:
        echo(str(o))
    if not rows:
        e = UserFixableError(f"no chain: no piece of the mask ({len(xy)} hexagons, {rule}) has >= {min_points} "
                             f"hexagons at links {links} um; lower --min-points or raise --links")
        e.result = result
        raise e
    choices = []
    for r in rows:
        if r["chain"] <= args.max_chains:
            choices.append(f"--link {r['link_um']:g} --chains {r['chain']}"
                           + (f" --section {r['section']}" if multi else ""))
    echo(f"profile axis-options  {ds.name}/{ds.sample}  {mid} {rule}: {len(xy)} hexagons, {len(rows)} chains over "
         f"{len(links)} link distances")
    e = AmbiguousError(f"{len(rows)} candidate chains written to {out}.options.tsv and {out}.options.png. Look at the "
                       f"figure, pick a link distance and the chain(s) that follow the structure, then run "
                       f"`cartoagent profile axis-pick {out} --link L --chains I[,J..]"
                       + (" --section S" if multi else "") + " -o AXIS.geojson`", choices=choices)
    e.result = result
    raise e


def _register_axis_pick(sub):
    p = sub.add_parser(
        "axis-pick", help="write the chosen chain(s) of `profile axis-options` as an axis LineString",
        description="Recompute the chains of an `axis-options` run (PREFIX.options.npz / .json) at --link, take the "
                    "chains numbered --chains (in that order; each later chain turned to start at its end nearer the "
                    "previous one, the gap bridged by a straight segment) and write one GeoJSON LineString in um, "
                    "readable by `cartoagent profile axis --axis-file`, plus a figure next to it.")
    p.add_argument("prefix", metavar="PREFIX", help="the -o PREFIX of `profile axis-options`")
    p.add_argument("--link", type=float, required=True, help="link distance in um (one of the options)")
    p.add_argument("--chains", required=True, metavar="I,J", help="chain numbers at that link, in axis order")
    p.add_argument("--section", type=int, default=None, help="the section of the chains (needed with several)")
    p.add_argument("--reverse", action="store_true", help="run the axis the other way (s = 0 at the other end)")
    add_output_args(p)
    p.set_defaults(func=run_axis_pick)


def run_axis_pick(args):
    from cartoagent import axis_options as AO
    npz, jpath = Path(f"{args.prefix}.options.npz"), Path(f"{args.prefix}.options.json")
    if not npz.exists() or not jpath.exists():
        raise UserFixableError(f"{args.prefix}.options.npz / .json not found: run `cartoagent profile axis-options` "
                               "with -o PREFIX first")
    meta = json.loads(jpath.read_text())
    z = np.load(npz)
    xy, sec, bg = z["xy"], z["section"], z["bg"]
    try:
        want = [int(v) for v in str(args.chains).split(",") if v.strip()]
    except ValueError:
        want = []
    if not want:
        raise UserFixableError(f"--chains needs chain numbers I,J, got '{args.chains}'")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    s_, sel = AO.pick(xy, sec, args.link, want, section=args.section, min_points=meta["min_points"],
                      um_per_unit=meta.get("um_per_unit", 1.0), step_um=meta.get("step_um", AO.STEP_UM))
    coords, gaps = AO.axis_linestring(sel, um_per_unit=meta.get("um_per_unit", 1.0), reverse=args.reverse)
    length = float(AO.arc(coords)[-1])
    feat = {"type": "Feature",
            "properties": {"name": out.stem, "length_um": round(length, 3), "link_um": args.link, "chains": want,
                           "section": int(s_), "bridged_gaps_um": [round(g, 1) for g in gaps],
                           "dataset": meta.get("dataset"), "sample": meta.get("sample"), "model": meta.get("model"),
                           "factors": meta.get("factors"), "source": f"cartoagent profile axis-pick {args.prefix}"},
            "geometry": {"type": "LineString", "coordinates": [[round(float(a), 4), round(float(b), 4)]
                                                                 for a, b in coords]}}
    out.write_text(json.dumps(feat, indent=1) + "\n")
    png = out.with_suffix(".png")
    m = np.asarray(sec) == s_
    AO.pick_figure(xy[m], bg, sel, want, f"axis: link {args.link:g} µm, chains {','.join(map(str, want))} "
                   f"({length / 1000:.2f} mm{', section ' + str(s_) if len(set(sec.tolist())) > 1 else ''})", png,
                   axis_coords=coords)
    stem = out.with_suffix("") if out.suffix else out
    prov = tools.write_provenance(f"{stem}.axis", inputs={"prefix": str(args.prefix), **meta}, outputs=[out, png],
                                  params={"link_um": args.link, "chains": want, "section": int(s_),
                                          "reverse": args.reverse},
                                  notes={"bridged_gaps_um": gaps, "n_vertices": len(coords)})
    echo(f"profile axis-pick  link {args.link:g} um, chains {want}: {length:.0f} um, {len(coords)} vertices"
         + (f"; bridged gaps {', '.join(f'{g:.0f}' for g in gaps)} um" if gaps else ""))
    for o in (out, png) + ((prov,) if prov else ()):
        echo(str(o))
    return {"axis": str(out), "length_um": length, "n_vertices": len(coords), "link_um": args.link, "chains": want,
            "section": int(s_), "bridged_gaps_um": gaps, "outputs": [str(out), str(png)],
            "provenance": str(prov) if prov else None}
