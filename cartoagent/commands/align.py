"""`cartoagent align search|apply`: rigid alignment of two Samples (e.g. serial sections on two platforms).

    cartoagent align search --fixed XEN:p1 --moving VHD:p1 -l sc-level2 --groups crc.groups.tsv -o align/p1
    cartoagent align apply align/p1.rigid.json --roi vhd_region.geojson -o vhd_region.in_xen.geojson

search: coarse per-channel density images of both Samples (molecule Extracts, or hexagons with --source hex):
a tissue mask plus one channel per label group of a groups file (cartoagent/groups.py), each group channel the
group's share of the labelled mass in each pixel. Every mirror x angle is tried over all translations at once
(FFT cosine similarity, cartoagent/align.py), then the best angle is refined at a finer pixel, then a scale
check (reported, never applied). Image matching only: no statistics.

Outputs of search (<out> = -o):
  <out>.rigid.json        the Rigid (moving µm -> fixed µm: mirror, angle_deg, tx, ty, scale, matrix), the µm frames
                          and density grids of both Samples, the `cartoagent draw` arguments (orient, rotate_deg),
                          channels, parameters and diagnostics (tissue Dice, coverage, runner-up angle, margins)
  <out>.candidates.tsv    every candidate: stage mirror angle_deg scale score tx ty um_per_px
  <out>.score.png         score vs angle, one line per mirror (stage 1)
  <out>.overlay.png       fixed tissue (magenta) and the aligned moving tissue (green) on the fixed grid, row 0 =
                          ymin (raw orientation; <png>.json carries the frame)
  <out>.align.provenance.json

apply: ROIs of the moving Sample written in the fixed frame (or back with --inverse), as CartoScope GeoJSON.
"""

import json
import logging
import math

import numpy as np
import pandas as pd

from cartoagent import align as A, groups as G, layers as laymod, molecules as M, tools
from cartoagent.cli import add_group, add_output_args, echo, stripped
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

REF = "DATASET[:SAMPLE]"
SOURCES = ("molecules", "hex")
NO_GROUPS_WARNING = ("no --groups: aligning on the tissue outline only. Label groups shared by both Samples "
                     "(e.g. cell types named alike on both platforms) usually pin the angle much better, but "
                     "which labels count as the same is the user's scientific choice (draft one with "
                     "`cartoagent groups draft` and ask the user)")


def register(subparsers):
    sub = add_group(subparsers, "align", help="rigid alignment of two Samples (serial sections): search, apply",
                    description="Rigid alignment (mirror, rotation, translation) of a moving Sample onto a fixed "
                                "Sample, e.g. serial sections of one tissue imaged on two platforms. Image matching "
                                "of coarse density images only; no statistics.")

    s = sub.add_parser(
        "search", help="find the rigid transform of a moving Sample onto a fixed Sample",
        description="Build coarse per-channel density images of both Samples (a tissue mask plus one channel per "
                    "label group), try every mirror x angle over all translations (FFT cosine similarity), refine "
                    "the best angle at a finer pixel, and write <out>.rigid.json, <out>.candidates.tsv, "
                    "<out>.score.png and <out>.overlay.png.",
        epilog=f"{REF}: an Alias of the active Runbook, a CartoStore Dataset or Multi-sample dataset id, a local "
               "Catalog path or an s3:// / https:// Catalog URL, optionally followed by :SAMPLE for a Sample of a "
               "Multi-sample dataset. Look at <out>.overlay.png and at the runner-up margins in rigid.json before "
               "using the transform; a small margin means the angle or mirror is not pinned down.")
    add_output_args(s)
    s.add_argument("--fixed", required=True, type=stripped, metavar=REF, help="the fixed Sample (target frame)")
    s.add_argument("--moving", required=True, type=stripped, metavar=REF,
                   help="the moving Sample (its µm frame is mapped onto the fixed one)")
    s.add_argument("--layer", "-l", type=stripped,
                   help="layer whose labels the groups map (any spelling: t12-f48, xeniumranger-cell, sc-level2); "
                        "used for both Samples unless --moving-layer is given; required with --groups")
    s.add_argument("--moving-layer", type=stripped, help="layer of the moving Sample when it differs from --layer")
    s.add_argument("--groups", metavar="GROUPS.tsv",
                   help="groups file mapping the labels of both layers to shared groups (see `cartoagent groups "
                        "draft`); without it only the tissue channel is used")
    s.add_argument("--channels", metavar="tissue,GROUP,..",
                   help="channels to match (default: tissue plus every non-background group of --groups)")
    s.add_argument("--source", choices=SOURCES, default="molecules",
                   help="density from the whole-Sample molecule Extract (default) or from the model's hexagons "
                        "(needs a factor model layer)")
    s.add_argument("--um-per-px", type=float, default=16.0,
                   help="pixel of the exhaustive mirror x angle search in µm (default 16: a search resolution, not "
                        "calibrated; finer is slower)")
    s.add_argument("--refine", type=float, default=8.0,
                   help="pixel of the refinement stage in µm; --um-per-px must be a whole multiple of it; 0 skips "
                        "the refinement (default 8: a search resolution, not calibrated)")
    s.add_argument("--angles", default="0:360:1", metavar="START:STOP:STEP",
                   help="clockwise angles of the moving Sample to try, in degrees (STOP excluded; or a comma list; "
                        "default 0:360:1)")
    s.add_argument("--refine-angles", default="2:0.1", metavar="SPAN:STEP",
                   help="refinement: +-SPAN degrees around the best angle in STEP steps (default 2:0.1)")
    s.add_argument("--mirror", choices=("auto", "yes", "no"), default="auto",
                   help="auto tries both (default); yes / no when the mirror is known")
    s.add_argument("--smooth-px", default="1,1.5", metavar="S1,S2",
                   help="gaussian sigma in pixels at the search and refine pixels (default 1,1.5: chosen by eye on "
                        "one pair of serial sections on two platforms; a draft value, not tuned)")
    s.add_argument("--tissue-frac", type=float, default=0.1,
                   help="tissue = smoothed density >= this fraction of its 95th percentile (default 0.1: a draft "
                        "value, not tuned)")
    s.add_argument("--no-scale-check", action="store_true",
                   help="skip the 0.95..1.05 scale scan at the final angle (reported only, never applied)")
    s.add_argument("--runbook", type=stripped, default=None,
                   help="Runbook whose Aliases name Datasets (default: $CARTOAGENT_RUNBOOK, or the Runbook an "
                        "--out path lies in, else the Runbook the current folder lies in)")
    s.set_defaults(func=run_search)

    a = sub.add_parser(
        "apply", help="map ROIs of the moving Sample into the fixed Sample's frame (or back)",
        description="Transform ROIs (CartoScope GeoJSON, µm) with a rigid.json from `cartoagent align search`: "
                    "from the moving Sample's frame into the fixed Sample's frame, or back with --inverse.")
    a.add_argument("rigid", metavar="RIGID.json", help="<out>.rigid.json written by `cartoagent align search`")
    a.add_argument("--roi", "-r", required=True, help="ROI GeoJSON in the moving frame (fixed frame with --inverse)")
    a.add_argument("--out", "-o", required=True, help="output GeoJSON (e.g. region.moved.geojson)")
    a.add_argument("--inverse", action="store_true", help="map fixed-frame ROIs into the moving frame")
    a.add_argument("--catalog-id", default=None,
                   help="catalogId written into the output (default: the target Sample's, from rigid.json)")
    a.set_defaults(func=run_apply)


# ---------------------------------------------------------------- search

def _open(spec, args):
    from cartoagent.dataset import open_dataset
    ref, sample = A.parse_sample_ref(spec)
    return open_dataset(ref, sample=sample, runbook=args.runbook, out=args.out)


def _label_names(ly):
    names = {int(k): v for k, v in (ly.names or {}).items()}
    n = ly.n_labels or (max(names) + 1 if names else 0)
    return {k: names.get(k, str(k)) for k in range(n)}


def _load(ds, ly, source, groups):
    """(points dict, lut) of one Sample: x, y and what sums_from_* needs."""
    lut = np.zeros(0, dtype=np.int64)
    if groups is not None:
        lut, mp = groups.lookup(ly.id, _label_names(ly))
        log.info("%s/%s %s: %s", ds.name, ds.sample, ly.id,
                 ", ".join(f"{g}={sum(1 for v in mp.values() if v == g)}" for g in groups.names))
    if source == "hex":
        if ly is not None and ly.kind != "decode":
            raise UserFixableError(f"--source hex needs a factor model layer, not '{ly.id}'")
        # the auto Route (fic in a Run directory when it has the results): the provenance records it
        df = M.load_hexes(ds, model=ly.model if ly is not None else None)
        ks = [c for c in df.columns if isinstance(c, (int, np.integer))]
        return {"kind": "hex", "x": df["x"].to_numpy(float), "y": df["y"].to_numpy(float),
                "probs": df[ks].to_numpy(float) if ks else None, "route": df.attrs.get("route")}, lut
    df = M.load_molecules(ds, layers=[ly] if ly is not None else [])
    kc = [f"{ly.id}_K{i}" for i in range(1, ly.top_k + 1)] if ly is not None else []
    kc = [c for c in kc if c in df.columns]
    return {"kind": "molecules", "x": df["x"].to_numpy(float), "y": df["y"].to_numpy(float),
            "w": df["count"].to_numpy(float) if "count" in df.columns else np.ones(len(df)),
            "K": df[kc].to_numpy() if kc else None,
            "P": df[[c.replace("_K", "_P") for c in kc]].to_numpy(float) if kc else None,
            "route": df.attrs.get("route")}, lut


def _bounds(ds, pts):
    b = None
    try:
        b = list(ds.bbox())
    except UserFixableError:
        pass
    if len(pts["x"]):
        d = [np.nanmin(pts["x"]), np.nanmin(pts["y"]), np.nanmax(pts["x"]), np.nanmax(pts["y"])]
        b = d if b is None else [min(b[0], d[0]), min(b[1], d[1]), max(b[2], d[2]), max(b[3], d[3])]
    if b is None or not all(math.isfinite(v) for v in b):
        raise UserFixableError(f"{ds.name}/{ds.sample}: no molecules and no bbox; nothing to align")
    return b


def _sums(pts, lut, groups, origin, px, shape):
    G_ = len(groups.names) if groups is not None else 0
    names = groups.names if groups is not None else []
    if pts["kind"] == "hex":
        return A.sums_from_hexes(pts["x"], pts["y"], pts["probs"], lut, G_, origin, px, shape, names)
    return A.sums_from_points(pts["x"], pts["y"], pts["w"], pts["K"], pts["P"], lut, G_, origin, px, shape, names)


def _channel_names(args, groups):
    if args.channels:
        names = [c.strip() for c in args.channels.split(",") if c.strip()]
    elif groups is not None:
        names = [A.TISSUE] + [g for g in groups.names if not groups.is_background(g)]
    else:
        names = [A.TISSUE]
    known = [A.TISSUE] + (groups.names if groups is not None else [])
    bad = [c for c in names if c not in known]
    if bad:
        raise UserFixableError(f"unknown channel(s) {bad}; channels: {', '.join(known)}"
                               + ("" if groups is not None else " (give --groups for group channels)"))
    if len(set(names)) != len(names):
        raise UserFixableError(f"--channels lists a channel twice: {args.channels}")
    return names


def _floats(spec, n, flag):
    try:
        v = [float(x) for x in str(spec).split(",") if x.strip()]
    except ValueError:
        v = []
    if len(v) not in (1, n) or any(x < 0 for x in v):
        raise UserFixableError(f"{flag} {spec!r}: give {n} non-negative numbers separated by commas")
    return v * n if len(v) == 1 else v


def _refine_angles(spec):
    try:
        span, step = (float(x) for x in str(spec).split(":"))
    except ValueError:
        raise UserFixableError(f"--refine-angles {spec!r}: use SPAN:STEP, e.g. 2:0.1") from None
    if span < 0 or step <= 0:
        raise UserFixableError(f"--refine-angles {spec!r}: SPAN >= 0 and STEP > 0")
    return span, step


def _where(ds):
    return ds.name if ds.sample in (None, ds.name) else f"{ds.name}:{ds.sample}"


def _frame(ds, spec, ly, source, bounds, sums):
    from cartoagent.commands.roi import catalog_id
    return {"ref": spec, "dataset": ds.name, "sample": ds.sample, "catalog_id": catalog_id(ds),
            "layer": ly.id if ly is not None else None, "source": source,
            "bounds": [round(float(v), 3) for v in bounds],
            "grid": {"origin": [float(v) for v in sums.origin], "um_per_px": sums.px,
                     "size": [int(sums.shape[1]), int(sums.shape[0])], "row0": "ymin"}}


def _score_plot(rows, best, prefix, fixed, moving):
    from cartoagent import plotting as PL
    fig = PL.figure(90, 50)
    ax = fig.add_subplot(111)
    for m, col, lab in ((False, "#1f77b4", "not mirrored"), (True, "#d62728", "mirrored")):
        rr = sorted((r for r in rows if r["mirror"] == m), key=lambda r: r["angle_deg"])
        if rr:
            ax.plot([r["angle_deg"] for r in rr], [r["score"] for r in rr], color=col, label=lab)
    ax.axvline(best.angle_deg, color="k", lw=0.5, ls=":")
    ax.set_xlabel(f"clockwise rotation of {moving} (degrees)")
    ax.set_ylabel("score (mean cosine)")
    ax.set_title(f"{moving} onto {fixed}: best {'mirrored, ' if best.mirror else ''}{best.angle_deg:g} degrees")
    ax.legend(loc="best")
    return PL.save_figure(fig, f"{prefix}.score", formats=("png",))


def _overlay(res, prefix):
    from PIL import Image

    from cartoagent import orient as O
    F, W = res["fixed_image"][0] > 0.5, res["warped_moving"][0] > 0.5
    img = np.zeros(F.shape + (3,), dtype=np.uint8)
    img[F] = (230, 0, 230)
    img[W] = (0, 200, 0)
    img[F & W] = (255, 255, 255)
    H, Wd = F.shape
    up = max(1, int(math.ceil(600 / max(H, Wd))))
    path = f"{prefix}.overlay.png"
    Image.fromarray(img).resize((Wd * up, H * up), Image.NEAREST).save(path)
    pl = O.Placement(O.Orient(), res["fixed_origin"][0], res["fixed_origin"][1], res["px"] / up, Wd * up, H * up)
    O.write_sidecar(path, pl, {"legend": {"fixed tissue": "#e600e6", "moving tissue (aligned)": "#00c800",
                                          "both": "#ffffff"}})
    return path


def run_search(args):
    if args.um_per_px <= 0 or args.refine < 0:
        raise UserFixableError("--um-per-px must be > 0 and --refine >= 0")
    angles = A.parse_angles(args.angles)
    mirrors = A.mirrors_for(args.mirror)
    span, step = _refine_angles(args.refine_angles)
    sigma = _floats(args.smooth_px, 2, "--smooth-px")
    refine = args.refine if args.refine and args.refine < args.um_per_px else 0.0
    base_px = refine or args.um_per_px
    if refine and abs(round(args.um_per_px / refine) * refine - args.um_per_px) > 1e-6:
        raise UserFixableError(f"--um-per-px {args.um_per_px:g} must be a whole multiple of --refine {refine:g}")
    groups = G.load_groups(args.groups) if args.groups else None
    if groups is None:
        log.warning(NO_GROUPS_WARNING)
    elif not args.layer:
        raise UserFixableError("--groups needs --layer (the layer whose labels the groups map)")
    names = _channel_names(args, groups)

    fds, mds = _open(args.fixed, args), _open(args.moving, args)
    lid_m = args.moving_layer or args.layer
    fly = laymod.resolve(fds, args.layer) if args.layer else None
    mly = laymod.resolve(mds, lid_m) if lid_m else None
    fpts, flut = _load(fds, fly, args.source, groups)
    mpts, mlut = _load(mds, mly, args.source, groups)
    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run()}

    fb, mb = _bounds(fds, fpts), _bounds(mds, mpts)
    fo, fshape = A.base_grid(fb, base_px, args.um_per_px)
    mo, mshape = A.base_grid(mb, base_px, args.um_per_px)
    fs = _sums(fpts, flut, groups, fo, base_px, fshape)
    ms = _sums(mpts, mlut, groups, mo, base_px, mshape)
    res = A.search_pair(fs, ms, names, args.um_per_px, refine_px=refine or None, angles=angles, mirrors=mirrors,
                        refine_span=span, refine_step=step, sigma_px=sigma, tissue_frac=args.tissue_frac,
                        scale_check=not args.no_scale_check)
    rigid, diag = res["rigid"], res["diagnostics"]
    fw, mw = _where(fds), _where(mds)

    out = tools.ensure_parent(args.out)
    rows = ([dict(r, stage="search", um_per_px=args.um_per_px) for r in res["stage1"]]
            + [dict(r, stage="refine", um_per_px=refine) for r in res["stage2"]]
            + [dict(r, stage="scale", um_per_px=res["px"]) for r in res["scale"]])
    cand = pd.DataFrame(rows, columns=["stage", "mirror", "angle_deg", "scale", "score", "tx", "ty", "um_per_px"])
    cand["mirror"] = cand["mirror"].astype(int)
    cand_path = write_tsv(cand, f"{out}.candidates.tsv")
    plots = _score_plot(res["stage1"], rigid, out, fw, mw)
    overlay = _overlay(res, out)
    orient = A.rigid_to_orient(rigid)
    params = {"um_per_px": args.um_per_px, "refine": refine, "angles": args.angles,
              "refine_angles": args.refine_angles, "mirror": args.mirror, "smooth_px": sigma,
              "tissue_frac": args.tissue_frac, "scale_check": not args.no_scale_check, "source": args.source,
              "groups": args.groups, "channels": names}
    doc = {"rigid": rigid.to_dict(), "score": res["score"],
           "direction": "moving µm -> fixed µm: (x', y') = scale R(angle) F(mirror) (x, y) + (tx, ty)",
           "draw": orient,
           "fixed": _frame(fds, args.fixed, fly, args.source, fb, fs),
           "moving": _frame(mds, args.moving, mly, args.source, mb, ms),
           "channels": names, "params": params, "diagnostics": diag}
    rig_path = f"{out}.rigid.json"
    with open(rig_path, "w") as fh:
        fh.write(json.dumps(tools.json_safe(doc), indent=1, default=float, allow_nan=False) + "\n")
    outputs = [rig_path, str(cand_path), *plots, overlay, f"{overlay}.json"]
    from cartoagent.summaries import dataset_record
    routes = {fpts.get("route"), mpts.get("route")}
    route = routes.pop() if len(routes) == 1 else None
    tools.write_provenance(out, kind="align", inputs={"fixed": args.fixed, "moving": args.moving,
                                                      "fixed_dataset": dataset_record(fds, fpts.get("route")),
                                                      "moving_dataset": dataset_record(mds, mpts.get("route")),
                                                      "route": route,
                                                      "groups": args.groups}, outputs=outputs, params=params,
                           notes="image matching of coarse density images; no statistics")

    m1, m2 = diag.get("margin_same_mirror"), diag.get("margin_other_mirror")
    echo(f"{mw} onto {fw}: {'mirrored, ' if rigid.mirror else ''}{rigid.angle_deg:g} deg clockwise, "
         f"t = ({rigid.tx:.1f}, {rigid.ty:.1f}) µm, score {res['score']:.3f} on {', '.join(names)}")
    echo(f"  tissue Dice {diag['tissue_dice']:.3f}; margin over the runner-up angle "
         f"{'n/a' if m1 is None else f'{m1:.3f}'}, over the other mirror {'n/a' if m2 is None else f'{m2:.3f}'}")
    sc = diag.get("scale_check")
    if sc and abs(sc["best_scale"] - 1.0) > 0.015:
        log.warning("scale check: best scale %.2f (score %.4f vs %.4f at 1.00); one Sample may be scaled; the "
                    "transform keeps scale 1", sc["best_scale"], sc["best_score"], sc["score_at_1"] or float("nan"))
    if (m1 is not None and m1 < 0.02) or (m2 is not None and m2 < 0.02):
        log.warning("the best angle or mirror wins by less than 0.02: look at %s and the score plot before "
                    "using this transform", overlay)
    echo(f"  draw the moving Sample in fixed axes with --orient {orient['orient']} --rotate-deg "
         f"{orient['rotate_deg']:g}, or pixel-aligned with a fixed-Sample map: cartoagent draw <kind> ... "
         f"--rigid {rig_path} --bbox <fixed box>")
    for p in outputs:
        echo(f"  {p}")
    return {"rigid": rigid.to_dict(), "score": res["score"], "draw": orient, "fixed": fw, "moving": mw,
            "channels": names, "diagnostics": {k: v for k, v in diag.items() if k not in ("stage1",)},
            "outputs": outputs}


# ---------------------------------------------------------------- apply

def run_apply(args):
    from cartoagent import roi as roimod
    from cartoagent.roi import Roi
    rigid, doc = A.load_rigid(args.rigid)
    rois = roimod.load_rois(args.roi)
    target = (doc.get("moving") if args.inverse else doc.get("fixed")) or {}
    cat = args.catalog_id if args.catalog_id is not None else (target.get("catalog_id") or "")
    direction = "fixed -> moving" if args.inverse else "moving -> fixed"
    moved = [Roi(r.name, rigid.apply_geom(r.geom, inverse=args.inverse), dict(r.props)) for r in rois]
    if tools.is_dry_run():
        return {"dry_run": True, "rois": [r.name for r in moved]}
    out = args.out
    tools.ensure_parent(out)
    if len(moved) == 1:
        r = moved[0]
        roimod.write_roi(out, r.geom, r.name, r.color, catalog_id=cat, aligned_with=str(args.rigid),
                         direction=direction)
    else:
        for r in moved:
            r.props.update(aligned_with=str(args.rigid), direction=direction)
            if cat:
                r.props["catalogId"] = cat
        roimod.write_roi_collection(out, moved)
    prefix = out[:-len(".geojson")] if out.endswith(".geojson") else out
    tools.write_provenance(prefix, kind="align-apply", inputs={"rigid": args.rigid, "roi": args.roi},
                           outputs=[out], params={"inverse": args.inverse, "rigid": rigid.to_dict()})
    rows = [{"roi": r.name, "area_um2": round(float(r.geom.area), 1),
             "bounds": [round(float(v), 2) for v in r.geom.bounds]} for r in moved]
    echo(f"{len(moved)} ROI(s) mapped {direction} with {args.rigid} -> {out}")
    for row in rows:
        echo(f"  {row['roi']}: bounds {row['bounds']}")
    return {"direction": direction, "rois": rows, "outputs": [out]}
