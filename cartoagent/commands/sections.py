"""`cartoagent sections detect|pin|catalog`: find the Tissue sections of a Sample, pin a reviewed grouping, and map
detection ids to reference ids.

    cartoagent sections detect DATASET [-s S] --source auto|hex[:M]|raster[:N]|cells[:CM]|npz:F[:K] \\
        [--um-per-bin 25] [--min-count N | --min-count-auto] [--merge-* ...] [--params FILE] -o PREFIX
    cartoagent sections pin --fixture PREFIX.sections.npz --groups GROUPS.txt [--merge-* ...] [--params FILE]
    cartoagent sections catalog --sections PREFIX.sections.tsv --mapping MAPPING.tsv [--rois ...] -o CATALOG.tsv

detect: an input from the Catalog (cartoagent.sections_io: hexagon centres, a resampled raster PMTiles, rasterised
cell centroids, or a user .npz) runs through cartoagent.sections: tissue mask, 4-connected components, the guarded
merge of the pieces of one section, row-major detection ids (S01, S02 ...). Hexagons take the point-lattice path,
which also splits touching serial sections on the lattice and lists review flags. Every detection value comes from a
flag or a Parameter file (module `sections`); a missing one exits 4 and names it.

Outputs of detect (<out> = -o):
  <out>.components.tsv        pre-merge components, ids as printed on the review figure (C01 ...), Catalog µm
  <out>.sections.tsv          sections S01 ..: geometry in Catalog µm, member components or point counts
  <out>.sections.npz          rasters + the pin fixture (gaps, areas, um_per_bin, n, origin_um)
  <out>.review.png            each section filled in one colour, every pre-merge component outlined and numbered
  <out>.mask.png              raster paths: the source raster with the mask outline, and the count histogram
  <out>.sections_review.tsv   point path: review flags (possible_fragment, possible_touching_pair, split_check_not_run)
  <out>.sections.txt, <out>.hexagons.tsv   point path: the section of every hexagon
  <out>.sections.rois.geojson all sections as ROIs; <out>.<S01>.geojson one CartoScope ROI per section
  <out>.sections.provenance.json
When the point path raises review flags the command exits 3 (status 'review-needed') after writing everything;
--accept-flags records that the user has seen them.

pin: replays the merge on the fixture and scores it against the reviewed grouping over every pair of components;
exit 4 when any pair disagrees. catalog: detection ids -> reference ids (cartoagent.sections.build_catalog), with
optional per-reference ROIs.
"""

import argparse
import logging
import time
from dataclasses import fields, replace
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import molecules as M, params, roi as roimod, sections as sc, sections_io as sio, tools
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo, stripped
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

MOD = sc.MOD
FIELDS = {f.name: f.type for f in fields(sc.DetectParams)}
REVIEW_CHOICES = ["accept", "pin a grouping", "stop"]
BIN_DEFAULT = 25.0
BIN_PROVENANCE = ("CONVENTION: the bin the cartoagent-lite detection values were fitted at (pixel values such as "
                  "open_px are in bins of it)")


def _flag(name):
    return "--" + name.replace("_", "-")


def _bool(s):
    v = str(s).strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    raise argparse.ArgumentTypeError(f"expected true or false, got {s!r}")


def _help(key):
    return f"{sc.PARAM_DOCS[key]}. No default: or sections.{key} in --params"


def _add_detect_flags(p, merge_only=False):
    g = p.add_argument_group("detection values (flag, else the Parameter file's sections.detect_<name>)")
    for name, typ in FIELDS.items():
        if merge_only and not name.startswith("merge_"):
            continue
        if name == "min_count" and not merge_only:
            continue                                  # in the --min-count / --min-count-auto group
        conv = _bool if typ is bool else typ
        g.add_argument(_flag(name), dest=name, type=conv, default=None, metavar="V", help=_help("detect_" + name))


def register(subparsers):
    sub = add_group(subparsers, "sections",
                    help="Tissue sections of a Sample: detect, pin a reviewed grouping, map to reference ids",
                    description="Find the Tissue sections on a slide or chip (detect), pin the grouping the user "
                                "reviewed as a pairwise test (pin), and map detection ids to persistent reference "
                                "ids (catalog).")

    d = sub.add_parser(
        "detect", help="find the Tissue sections of a Sample and write one ROI per section",
        description="Mask, split, merge and number the Tissue sections of a Sample from its hexagons, a raster, its "
                    "cell centroids or an .npz raster, then write the tables, the pin fixture, the review figure "
                    "and one CartoScope ROI per section (Catalog µm). Look at <out>.review.png before using the "
                    "sections. Exits 3 when the point path raises review flags (unless --accept-flags).",
        epilog="Every detection value is a dataset value: give it as a flag or in a Parameter file (module "
               "'sections', keys detect_<name>, split_*, flag_*, lattice_share, count_valley_*); a missing one "
               "exits 4. cartoagent-lite fitted its values on hand-reviewed Stereo-seq chips; treat inherited values as "
               "starting values and pin the reviewed grouping.")
    add_dataset_args(d, roi=False, positional=True, required=False)
    add_output_args(d)
    params.add_params_arg(d)
    d.add_argument("--source", default="auto", type=stripped, metavar="SPEC",
                   help="auto (default: hexagons, else a raster, else cells), hex[:MODEL] (hexagon centres: the "
                        "point-lattice path with touching-pair split and review flags), raster[:NAME] (a raster "
                        "PMTiles resampled to --um-per-bin; auto prefers sge, then dapi), cells[:CELL_MODEL] (cell "
                        "centroids counted per bin) or npz:FILE[:KEY] (a [y, x] raster; FILE may carry um_per_bin "
                        "and origin_um)")
    d.add_argument("--cores", metavar="KEY",
                   help="npz source only: a nuclei / cell-centroid count array of the same file; the source array "
                        "is then read as extent (covered fraction per bin) and the two-signal path runs")
    d.add_argument("--um-per-bin", dest="um_per_bin", type=float, default=None, metavar="UM",
                   help="bin of the raster in µm (raster and cells sources), or the point raster bin of the hex "
                        f"source (sections.point_bin_um); default {BIN_DEFAULT:g} ({BIN_PROVENANCE}); an npz "
                        "source takes the file's um_per_bin or this flag, never the default")
    mc = d.add_mutually_exclusive_group()
    mc.add_argument("--min-count", dest="min_count", type=float, default=None, metavar="N",
                    help=_help("detect_min_count") + ". Raster source: in pixel intensity (0-255). Not used by the "
                         "hex source (every hexagon is tissue)")
    mc.add_argument("--min-count-auto", action="store_true",
                    help="density path: set the floor in the valley below the highest-count group of the count "
                         "histogram (needs sections.count_valley_bins / _sigma / _min_peak / _depth); refuses a "
                         "histogram with one group")
    _add_detect_flags(d)
    g = d.add_argument_group("point path and floor values (flag, else the Parameter file's sections.<name>)")
    for key in sc.POINT_KEYS:
        if key != "point_bin_um":
            g.add_argument(_flag(key), dest=key, type=float, default=None, metavar="V", help=_help(key))
    for k in sc.VALLEY_KEYS:
        key = "count_valley_" + k
        g.add_argument(_flag(key), dest=key, type=int if k == "bins" else float, default=None, metavar="V",
                       help=_help(key))
    d.add_argument("--prefix", default="S", help="detection id prefix (default S: S01, S02 ...)")
    d.add_argument("--title", default="", help="title of the review figure")
    d.add_argument("--accept-flags", action="store_true",
                   help="the user has reviewed the flags of <out>.sections_review.tsv: report them and exit 0")
    d.add_argument("--catalog-id", default=None,
                   help="CartoScope catalogId written into the ROI files (default: the Catalog id)")
    d.set_defaults(func=run_detect)

    p = sub.add_parser(
        "pin", help="replay the merge on a fixture and score it against the reviewed grouping",
        description="Replay the merge step of detect on <out>.sections.npz and compare it with the user's grouping "
                    "over every pair of components. Exit 0 when every pair agrees, exit 4 otherwise. Pass the same "
                    "--merge-* values (or Parameter file) as detect.")
    p.add_argument("--fixture", required=True, help="<out>.sections.npz written by `sections detect`")
    p.add_argument("--groups", required=True,
                   help="the reviewed grouping: one multi-component section per line, comma-separated component "
                        "numbers as printed on the review figure (# starts a comment); other components stand "
                        "alone")
    params.add_params_arg(p)
    _add_detect_flags(p, merge_only=True)
    p.set_defaults(func=run_pin)

    c = sub.add_parser(
        "catalog", help="map detection ids to reference ids",
        description="Build the section catalog from <out>.sections.tsv and a mapping table (detection, ref_id, "
                    "status in mapped / over-split / debris / unlabeled, optional confidence, notes). Writes the "
                    "catalog and <stem>.excluded.tsv; with --rois also one ROI per reference id.")
    c.add_argument("--sections", required=True, help="<out>.sections.tsv written by `sections detect`")
    c.add_argument("--mapping", required=True, help="mapping TSV: detection ref_id status [confidence] [notes]")
    c.add_argument("--rois", metavar="GEOJSON",
                   help="<out>.sections.rois.geojson of the same detect run: write <stem>.ref_<id>.geojson per "
                        "reference id (over-split pieces unioned) and <stem>.rois.geojson")
    c.add_argument("--out", "-o", required=True, help="catalog TSV (e.g. results/sections/catalog.tsv)")
    c.set_defaults(func=run_catalog)


# ---------------------------------------------------------------- values

def _coerce(name, value):
    typ = FIELDS[name]
    try:
        if typ is bool:
            if isinstance(value, bool):
                return value
            return _bool(value)
        if typ is int:
            if isinstance(value, bool) or float(value) != int(float(value)):
                raise ValueError
            return int(float(value))
        return float(value)
    except (TypeError, ValueError, argparse.ArgumentTypeError):
        raise UserFixableError(f"sections.detect_{name} = {value!r} is not a valid {typ.__name__}") from None


def _detect_params(P, args, path, skip=(), names=None, auto=False):
    """DetectParams from flags and Parameter files: every value given is read (and reported as a gate); a value
    the path needs and nothing gives exits 4 (params.ParamsRequired) naming sections.detect_<name> and its flag."""
    given = {}
    for name in names or FIELDS:
        if name in skip:
            continue
        key = "detect_" + name
        if getattr(args, name, None) is not None or P.has(MOD, key):
            given[name] = _coerce(name, P.get(MOD, key, flag=_flag(name), dest=name))
    p = sc.DetectParams.from_values(None, **given)
    for _ in FIELDS:
        try:
            sc.check_params(replace(p, min_count=1) if auto else p, path)
            return p
        except sc.MissingParam as e:
            name = e.key[len("detect_"):]
            if name in skip:
                raise
            P.get(MOD, e.key, flag=_flag(name), dest=name)       # nothing gives it: ParamsRequired (exit 4)
            raise                                                # unreachable unless a value appeared meanwhile
    return p


def _bin(P, args, kind):
    """The bin: hex -> sections.point_bin_um, raster / cells -> sections.um_per_bin (CONVENTION default), npz ->
    the flag or the Parameter file only (the file itself may carry it)."""
    if kind == "hex":
        return float(P.get(MOD, "point_bin_um", flag="--um-per-bin", dest="um_per_bin", default=BIN_DEFAULT,
                           provenance=BIN_PROVENANCE))
    if kind == "npz":
        if args.um_per_bin is not None or P.has(MOD, "um_per_bin"):
            return float(P.get(MOD, "um_per_bin", flag="--um-per-bin", dest="um_per_bin"))
        return None
    return float(P.get(MOD, "um_per_bin", flag="--um-per-bin", dest="um_per_bin", default=BIN_DEFAULT,
                       provenance=BIN_PROVENANCE))


# ---------------------------------------------------------------- detect

def _colors(n):
    from matplotlib import colors as mcolors

    from cartoagent import plotting
    base = list(plotting.plt.get_cmap("tab20").colors) + list(plotting.plt.get_cmap("tab20b").colors)
    return [mcolors.to_hex(base[i % len(base)]) for i in range(n)]       # the review figure's colours


def _mask_figure(inp, res, out, title):
    """Source raster (log scale) with the mask outline, and the histogram of log10 counts of non-empty bins with the
    floor used. review.png shows only what the mask kept; this shows what it left out."""
    from cartoagent import plotting
    plt = plotting.plt
    d = np.asarray(inp.density, float)
    sec = res["sections"]
    plotting.style()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(14, 6.5), dpi=110, gridspec_kw={"width_ratios": [1.6, 1]})
    a1.imshow(np.log1p(np.clip(d, 0, None)), origin="lower", cmap="magma", interpolation="nearest")
    a1.contour((sec > 0).astype(float), levels=[0.5], colors="#00FFAA", linewidths=0.7)
    a1.set_title(f"{title + ' — ' if title else ''}source (log) and mask outline", fontsize=11)
    a1.set_xticks([])
    a1.set_yticks([])
    nz = d[d > 0]
    if nz.size:
        a2.hist(np.log10(nz), bins=100, color="#555555")
    floor = res["params"].min_count
    if floor:
        a2.axvline(np.log10(float(floor)), color="#D62728", lw=1.2,
                   label=f"floor {float(floor):g}" + (" (auto)" if res.get("min_count_auto") is not None else ""))
        a2.legend(frameon=False)
    a2.set_xlabel("log10 value of non-empty bins")
    a2.set_ylabel("bins")
    a2.set_title("non-empty bins: a group below the tissue is background", fontsize=11)
    return plotting.save_figure(fig, f"{out}.mask", dpi=110, formats=("png",))[0]


def _write_raster(inp, res, out, title, prefix):
    """Tables (Catalog µm), the fixture with origin_um, the review figure and the mask figure of a raster path."""
    um, origin = inp.um_per_bin, inp.origin_um
    comp_rows = sio.shift_rows(res["component_rows"], origin)
    sec_rows = sio.shift_rows(res["section_rows"], origin)
    cols = ["section_id", "row_band", "col_in_row", *sc.GEOM]
    paths = {"components": sc.write_rows(f"{out}.components.tsv", comp_rows, cols + ["section"]),
             "sections": sc.write_rows(f"{out}.sections.tsv", sec_rows, cols + ["components"]),
             "fixture": f"{out}.sections.npz"}
    np.savez_compressed(paths["fixture"], components=res["components"], sections=res["sections"], gaps=res["gaps"],
                        areas=res["areas"], um_per_bin=np.float64(um), n=np.int32(len(comp_rows)),
                        threshold=np.float64(res["threshold"]), origin_um=np.asarray(origin, np.float64))
    paths["review"] = sc.review_figure(res["components"], res["sections"], um, f"{out}.review.png", title,
                                       [r["section_id"] for r in sec_rows])
    if inp.density is not None:
        paths["mask"] = _mask_figure(inp, res, out, title)
    return paths, sec_rows, comp_rows


def _write_points(inp, res, out, title, prefix):
    """write_points (sections.txt / .tsv / _review.tsv / .npz / review.png; the points are already in Catalog µm)
    plus components.tsv (Catalog µm, with the final sections each component's points went to) and hexagons.tsv."""
    wp = sc.write_points(inp.xy, res, out, prefix=prefix, title=title)
    rows = wp.pop("rows")
    review = wp.pop("review_rows")
    r = res["result"]
    um = res["um_per_bin"]
    comp_rows = sio.shift_rows(r["component_rows"], res["origin_um"])
    rel = inp.xy - np.asarray(res["origin_um"])
    comp = r["components"]
    gy = np.clip((rel[:, 1] // um).astype(np.int64), 0, comp.shape[0] - 1)
    gx = np.clip((rel[:, 0] // um).astype(np.int64), 0, comp.shape[1] - 1)
    c_of = comp[gy, gx]
    ids = np.array([row["section_id"] for row in rows])
    for i, row in enumerate(comp_rows, start=1):
        got = np.unique(res["section"][c_of == i])
        row["sections"] = ",".join(ids[got]) if len(got) else ""
    cols = ["section_id", "row_band", "col_in_row", *sc.GEOM, "sections"]
    wp["components"] = sc.write_rows(f"{out}.components.tsv", comp_rows, cols)
    hx = pd.DataFrame({"x": inp.xy[:, 0], "y": inp.xy[:, 1], "section_id": ids[res["section"]]})
    wp["hexagons"] = str(write_tsv(hx, f"{out}.hexagons.tsv", float_format="%.4f"))
    return wp, rows, comp_rows, review


def _section_summary(row, roi_path):
    keep = ("section_id", "n_points", "area_um2", "centroid_x_um", "centroid_y_um", "bbox_x_min_um", "bbox_x_max_um",
            "bbox_y_min_um", "bbox_y_max_um", "components")
    out = {k: (round(row[k], 2) if isinstance(row[k], float) else row[k]) for k in keep if k in row}
    out["roi"] = roi_path
    return out


def _write_rois(ds, args, out, rows, geoms):
    """One CartoScope ROI per section (<out>.<id>.geojson) and all of them in <out>.sections.rois.geojson."""
    from cartoagent import roi_build as RB
    cat_id, zoom = RB.catalog_meta(ds, args.catalog_id)
    colors = _colors(len(rows))
    rois, files = [], {}
    for i, row in enumerate(rows, start=1):
        g = geoms.get(i)
        sid = row["section_id"]
        if g is None or g.is_empty:
            log.warning("section %s has no outline; no ROI written", sid)
            continue
        geom = roimod.tool_safe(g, sid)
        props = {"section_id": sid, "area_um2": round(float(row["area_um2"]), 1)}
        if "n_points" in row:
            props["n_points"] = int(row["n_points"])
        files[sid] = str(roimod.write_roi(f"{out}.{sid}.geojson", geom, sid, colors[i - 1], cat_id, zoom, **props))
        rois.append(roimod.Roi(sid, geom, {"color": colors[i - 1], "catalogId": cat_id, "zoomLevel": zoom, **props}))
    coll = str(roimod.write_roi_collection(f"{out}.sections.rois.geojson", rois)) if rois else None
    return coll, files, cat_id


def run_detect(args):
    t0 = time.time()
    out = str(tools.ensure_parent(args.out))
    P = params.from_args(args)
    kind, arg = sio.parse_source(args.source)
    have_ds = bool(getattr(args, "dataset", None) or getattr(args, "dataset_pos", None))
    from cartoagent.dataset import open_from_args
    ds = open_from_args(args) if have_ds else None
    kind, arg = sio.resolve(ds, kind, arg, model=args.model, cell_model=args.cell_model)
    point = kind == "hex"
    if args.cores and kind != "npz":
        raise UserFixableError("--cores names a second array of an npz source; use --source npz:FILE:EXTENT_KEY")
    path = "points" if point else ("extent" if args.cores else "density")
    if point and (args.min_count is not None or args.min_count_auto):
        raise UserFixableError("the hex source counts every hexagon as tissue (min_count 1): drop --min-count / "
                               "--min-count-auto")
    if path == "extent" and args.min_count_auto:
        raise UserFixableError("--min-count-auto reads a density raster; the two-signal path takes its outline from "
                               "the extent raster")
    # Every value is read before any data (a missing one exits 4 without a download).
    um = _bin(P, args, kind)
    auto = bool(args.min_count_auto)
    skip = ("min_count",) if (point or auto) else ()
    p = _detect_params(P, args, path, skip=skip, auto=auto)
    point_kw = {k: float(P.get(MOD, k, flag=_flag(k), dest=k)) for k in sc.POINT_KEYS if k != "point_bin_um"} \
        if point else {}
    valley = {k: P.get(MOD, "count_valley_" + k, flag=_flag("count_valley_" + k), dest="count_valley_" + k)
              for k in sc.VALLEY_KEYS} if auto else None

    inp = sio.load(ds, kind, arg, um_per_bin=um, cores=args.cores, raster_png=f"{out}.raster.png")
    if inp is None:
        echo(f"dry-run: would read {kind}{':' + str(arg) if arg else ''} and detect Tissue sections")
        return {"dry_run": True, "source": f"{kind}:{arg}", "commands": tools.commands_run(), "gates": P.report()}

    flags, review_rows = [], []
    if point:
        res = sc.point_sections(inp.xy, inp.pitch_um, p, point_bin_um=um, **point_kw)
        paths, rows, comp_rows, review_rows = _write_points(inp, res, out, args.title, args.prefix)
        geoms = sio.point_section_geoms(inp.xy, res["section"], inp.pitch_um)
        n_comp, threshold, floor = res["n_components"], res["threshold"], None
        flags = review_rows
        signal = 1.0                                       # every hexagon is assigned to a section
        um_used, origin = res["um_per_bin"], tuple(float(v) for v in res["origin_um"])
    else:
        if path == "extent":
            res = sc.detect(inp.um_per_bin, p, extent=inp.extent, cores=inp.cores, prefix=args.prefix)
        else:
            res = sc.detect(inp.um_per_bin, p, density=inp.density, prefix=args.prefix, min_count_auto=auto,
                            valley=valley)
        paths, rows, comp_rows = _write_raster(inp, res, out, args.title, args.prefix)
        geoms = sio.raster_section_geoms(res["sections"], inp.um_per_bin, inp.origin_um)
        n_comp, threshold, floor = len(comp_rows), res["threshold"], res["min_count_auto"]
        signal = None
        if inp.density is not None:
            tot = float(np.clip(inp.density, 0, None).sum())
            signal = float(np.clip(inp.density, 0, None)[res["sections"] > 0].sum() / tot) if tot else None
        um_used, origin = inp.um_per_bin, tuple(float(v) for v in inp.origin_um)
    if inp.inputs.get("resampled_png"):
        paths["raster"] = inp.inputs["resampled_png"]
    coll, roi_files, cat_id = _write_rois(ds, args, out, rows, geoms)
    if coll:
        paths["rois"] = coll
    outputs = [str(v) for v in paths.values()] + list(roi_files.values())
    status = "review-needed" if flags and not args.accept_flags else ("flags-accepted" if flags else "detected")
    gates = P.report()
    run_params = {"path": path, "um_per_bin": um_used, "origin_um": list(origin), "prefix": args.prefix,
                  "merge_threshold_um": threshold, "min_count_auto": floor, "gates": gates,
                  "elapsed_s": round(time.time() - t0, 2)}
    inputs = dict(inp.inputs, source=inp.source)
    if ds is not None:
        rec = ds.provenance_record(route=inputs.get("route")) if hasattr(ds, "provenance_record") else ds.name
        inputs.update(dataset=rec, sample=ds.sample)
    prov = tools.write_provenance(out, kind="sections", inputs=inputs, outputs=outputs, params=run_params,
                                  notes={"status": status, "n_flags": len(flags), "catalog_id": cat_id})

    echo(f"{inp.source}: {n_comp} components -> {len(rows)} sections (merge threshold {threshold:.0f} µm"
         + (f"; floor {floor:g} from the count valley" if floor is not None else "") + ")")
    for row in rows:
        echo(f"  {row['section_id']:<6} area {row['area_um2'] / 1e6:8.3f} mm²  centre "
             f"({row['centroid_x_um']:.0f}, {row['centroid_y_um']:.0f}) µm")
    if signal is not None and not point:
        echo(f"  {signal:.1%} of the raster's signal lies inside a section")
    for f in flags:
        if f["neighbour"] < 0:
            echo(f"  REVIEW {f['section_id']} ({f['n_points']} points) {f['flag']}: at most 2 sections; check by eye "
                 "for a fused serial pair")
        else:
            echo(f"  REVIEW {f['section_id']} ({f['n_points']} points) {f['flag']} of {f['neighbour_id']} "
                 f"({f['neighbour_n_points']} points, {f['gap_um']} µm away)")
    echo(f"review figure: {paths['review']} (look at it before using the sections)")
    if coll:
        echo(f"ROIs: {coll} and {len(roi_files)} file(s) {out}.<id>.geojson")
    result = {"status": status, "dataset": ds.name if ds is not None else None,
              "sample": ds.sample if ds is not None else None, "source": inp.source, "path": path,
              "um_per_bin": um_used, "origin_um": list(origin), "n_components": n_comp, "n_sections": len(rows),
              "merge_threshold_um": threshold, "min_count_auto": floor, "signal_in_sections": signal,
              "sections": [_section_summary(r, roi_files.get(r["section_id"])) for r in rows],
              "flags": flags, "review_png": paths["review"], "rois_geojson": coll, "rois": roi_files,
              "outputs": paths, "gates": gates, "provenance": str(prov) if prov else None}
    if status == "review-needed":
        err = AmbiguousError(f"{len(flags)} review flag(s) on {len(rows)} section(s) (see {paths['review_flags']} and "
                             f"{paths['review']}): accept the sections as they are (rerun with --accept-flags), pin "
                             "a grouping the user gives, or stop", choices=REVIEW_CHOICES)
        err.result = tools.json_safe(result)
        raise err
    return result


# ---------------------------------------------------------------- pin

def run_pin(args):
    for f in (args.fixture, args.groups):
        if not Path(f).is_file():
            raise UserFixableError(f"file not found: {f}")
    P = params.from_args(args)
    merge = [n for n in FIELDS if n.startswith("merge_")]
    p = _detect_params(P, args, "merge", names=merge)
    try:
        groups = sc.read_groups(args.groups)
    except ValueError as e:
        raise UserFixableError(f"{args.groups}: one group per line of comma-separated component numbers "
                               f"({e})") from None
    try:
        res = sc.pin(args.fixture, groups, p)
    except (KeyError, OSError) as e:
        raise UserFixableError(f"{args.fixture} is not a sections fixture ({e})") from None
    res["gates"] = P.report()
    echo(f"{res['n_components']} components -> {res['n_sections']} sections (reviewed {res['n_reviewed']}); "
         f"pairwise {res['agree']}/{res['pairs']}")
    for d in res["disagree"]:
        echo(f"  disagree: components {d['i']} and {d['j']} -- reviewed {d['reviewed']}, merged {d['merged']}")
    if res["disagree"]:
        err = UserFixableError(f"{len(res['disagree'])} component pair(s) disagree with the reviewed grouping: change "
                               "the merge values (not the grouping) and rerun detect and pin")
        err.result = res
        raise err
    res["status"] = "agree"
    return res


# ---------------------------------------------------------------- catalog

def _ref_rois(rois_path, rows, stem):
    """One ROI per reference id (its detections unioned) -> (collection path, {ref_id: path})."""
    from shapely.ops import unary_union
    by = {r.name: r for r in roimod.load_rois(rois_path)}
    out, files = [], {}
    for row in rows:
        dets = [d for d in str(row["source_detections"]).split(",") if d]
        miss = [d for d in dets if d not in by]
        if miss:
            raise UserFixableError(f"{rois_path} has no ROI for detection(s) {', '.join(miss)}: use the "
                                   ".sections.rois.geojson of the detect run that wrote --sections")
        first = by[dets[0]].props
        title = f"ref_{row['ref_id']}"
        geom = roimod.tool_safe(unary_union([by[d].geom for d in dets]), title)
        props = {"ref_id": str(row["ref_id"]), "source_detections": row["source_detections"]}
        files[str(row["ref_id"])] = str(roimod.write_roi(
            f"{stem}.{M.safe_name(title)}.geojson", geom, title, first.get("color", roimod.DEFAULT_COLOR),
            first.get("catalogId", ""), first.get("zoomLevel"), **props))
        out.append(roimod.Roi(title, geom, {"color": first.get("color", roimod.DEFAULT_COLOR), **props}))
    return str(roimod.write_roi_collection(f"{stem}.rois.geojson", out)), files


def run_catalog(args):
    for f in (args.sections, args.mapping) + ((args.rois,) if args.rois else ()):
        if not Path(f).is_file():
            raise UserFixableError(f"file not found: {f}")
    srows = sc.read_rows(args.sections)
    need = ["section_id", *sc.GEOM]
    have = list(srows[0]) if srows else []
    miss = [c for c in need if c not in have]
    if srows and miss:
        raise UserFixableError(f"{args.sections}: missing column(s) {', '.join(miss)} (a sections.tsv of `sections "
                               "detect`?)")
    tools.ensure_parent(args.out)
    res = sc.write_catalog(args.sections, args.mapping, args.out)
    stem = str(Path(args.out).with_suffix("")) if str(args.out).endswith(".tsv") else str(args.out)
    outputs = [res["catalog"], res["excluded_path"]]
    rois_coll, roi_files = None, {}
    if args.rois:
        rois_coll, roi_files = _ref_rois(args.rois, res["rows"], stem)
        outputs += [rois_coll, *roi_files.values()]
    prov = tools.write_provenance(stem, kind="catalog", inputs={"sections": args.sections, "mapping": args.mapping,
                                                                 "rois": args.rois}, outputs=outputs)
    n_merged = sum(bool(r["is_merged"]) for r in res["rows"])
    echo(f"{len(res['rows'])} reference sections ({n_merged} merged from over-splits), {len(res['excluded'])} excluded "
         f"-> {res['catalog']}")
    if rois_coll:
        echo(f"ROIs: {rois_coll}")
    return {"n_reference": len(res["rows"]), "n_merged": n_merged, "n_excluded": len(res["excluded"]),
            "catalog": res["catalog"], "excluded": res["excluded_path"], "rows": res["rows"],
            "excluded_rows": res["excluded"], "rois_geojson": rois_coll, "rois": roi_files,
            "provenance": str(prov) if prov else None}
