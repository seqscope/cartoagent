"""`cartoagent qc nuclear|artefact`: descriptive quality checks on a Sample's raster crops and molecule Extracts.

    cartoagent qc nuclear DATASET -r roi.geojson --genes G1,G2 --anchor GENE [--contrast GENE] -o out/qc
    cartoagent qc artefact DATASET -r tissue.geojson --off-roi lawn.geojson --query G1 G2 --reference R1 \\
        --grid-um P --smooth-um U --r-art-min R [--proliferation P1 P2 --r-margin M] [--controls C1] -o out/qc

nuclear: a nuclear stain raster (default dapi) is cropped over the ROI's bounding box (plus the shift range) with
go-pmtiles; the crop box is checked against the raster's own bounds (bounds_um from its header) and clipped to
them. Nuclei = Otsu threshold of the smoothed stain, opened 3 x 3. One registration shift on a +-SHIFT grid
maximises the anchor gene's nuclear enrichment; per gene: molecules, share on nuclear pixels and enrichment (that
share / all molecules' share; > 1 piles on nuclei). Writes <out>.nuclear.tsv, <out>.nuclei.png (stain in grey,
nuclei edges cyan, anchor molecules magenta, contrast molecules yellow, at the chosen shift; row 0 = ymin) with its
.json placement sidecar, and the provenance.

artefact: the tissue molecules (inside -r) and the off-tissue molecules (inside --off-roi, outside every -r ROI).
Per query gene: counts on / off tissue, lawn ratio, and per-bin share correlations with the reference set (and the
proliferation set when given): Pearson, Spearman, within-class and local. A candidate co-varies with the reference
(r >= the floor, raised by the controls), beats proliferation by the margin and is richer off tissue. Writes
<out>.artefact.tsv, <out>.lawn.tsv (every gene's lawn ratio) and the provenance. When the off-tissue ROI holds no
molecules (a Catalog cut to the tissue) every gene is 'unassessable': that is not a pass.

Ported from the earlier analysis code (nuclear and artefact). Its mask, features and apply_mask steps belong to
the fit-sweeps Guide; program_match is covered by `compare-models`; seed stability is not ported.
"""

import logging

import numpy as np
import pandas as pd

from cartoagent import molecules as M, params, qc as Q, raster as rastmod, roi as roimod, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo, stripped
from cartoagent.dataset import open_from_args
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

MAX_STAIN_PX = 150e6     # a nuclear stain crop larger than this needs a smaller ROI or a coarser --zoom

SHIFT_PROV = ("CONVENTION: a registration search of a few µm, below a nucleus radius; widen it when the best "
              "shift lands on the edge")
STEP_PROV = "CONVENTION: half-µm steps, about two pixels of a DAPI raster at its finest zoom"
LAWN_MIN_PROV = "CONVENTION: every gene seen at least once (no count floor)"


def _genes(values):
    """Gene flags: repeatable, space- or comma-separated -> names in order, deduplicated."""
    out = []
    for v in values or []:
        for g in (v if isinstance(v, (list, tuple)) else [v]):
            out += [s.strip() for s in str(g).split(",") if s.strip()]
    return list(dict.fromkeys(out))


def register(subparsers):
    sub = add_group(subparsers, "qc", help="descriptive quality checks: nuclear pile-up of genes, lawn artefact genes",
                    description="Descriptive quality checks on a Sample (no statistical tests): does a gene pile up "
                                "on nuclei (`qc nuclear`), is a gene ambient or chip-lawn RNA (`qc artefact`).")

    n = sub.add_parser("nuclear", help="per-gene nuclear pile-up on a nuclear stain crop, after a registration shift "
                                       "set by an anchor gene",
                       description="Nuclear pile-up check. The nuclear stain (--raster, default dapi) is cropped "
                                   "over the ROI's bounding box plus --shift-um and checked against the raster's "
                                   "own bounds. Nuclei: Otsu threshold of the Gaussian-smoothed (1 px) tissue "
                                   "pixels, opened 3 x 3. The shift (dx, dy) on a +-SHIFT grid in STEP steps that "
                                   "maximises the anchor gene's nuclear enrichment is then used for every gene: "
                                   "molecules, share on nuclear pixels, enrichment = that share / all molecules' "
                                   "share (> 1: piles on nuclei, < 1: sits off them). A nuclear-retained gene piles "
                                   "on nuclei; a lawn artefact does not. Writes <out>.nuclear.tsv, "
                                   "<out>.nuclei.png and the provenance. The table is computed at the crop's full "
                                   "resolution. The PNG is only a check image: a crop longer than 4000 px is "
                                   "subsampled by an integer step, which can drop molecule marks that fall between "
                                   "the kept pixels (the result gives the step); use a smaller ROI to see every "
                                   "mark.")
    add_dataset_args(n, model=False, roi=False, positional=True)
    add_output_args(n)
    n.add_argument("--roi", "-r", action="append", required=True, metavar="ROI",
                   help="ROI geojson (one ROI): the molecules inside it are checked")
    n.add_argument("--raster", default="dapi", type=stripped, metavar="NAME",
                   help="nuclear stain raster (default dapi; see `cartoagent raster show`)")
    n.add_argument("--genes", action="append", required=True, metavar="G1,G2",
                   help="genes to report (comma list or repeatable; no default)")
    n.add_argument("--anchor", required=True, type=stripped, metavar="GENE",
                   help="nuclear-retained gene that sets the registration shift (no default: name one that is "
                        "nuclear in this tissue and species, e.g. a nuclear lncRNA on the panel)")
    n.add_argument("--contrast", type=stripped, metavar="GENE",
                   help="cytoplasmic gene reported at the chosen shift (optional; without it the contrast "
                        "enrichment is UNMEASURED)")
    n.add_argument("--shift-um", type=float, default=None, metavar="UM",
                   help="largest registration shift searched on each axis, µm (default 3, a convention; or "
                        "qc.nuclear_shift_um in --params)")
    n.add_argument("--shift-step-um", type=float, default=None, metavar="UM",
                   help="step of the shift grid, µm (default 0.5, a convention; or qc.nuclear_step_um in --params)")
    n.add_argument("--zoom", type=int, help="raster zoom (default: max zoom = native resolution)")
    n.add_argument("--refresh", action="store_true", help="re-extract the cached molecules")
    S.add_source_arg(n)
    params.add_params_arg(n)
    n.set_defaults(func=run_nuclear)

    a = sub.add_parser("artefact", help="lawn artefact candidates: on/off-tissue counts, lawn ratio and share "
                                        "correlations with a reference artefact set",
                       description="Artefact (ambient / chip-lawn RNA) check. Tissue molecules: inside the -r "
                                   "ROIs; off-tissue molecules: inside --off-roi and outside every -r ROI. Per "
                                   "query gene: counts on / off, lawn ratio (off share / on share), and its "
                                   "per-bin share on a --grid-um grid correlated with the reference set's share "
                                   "(and the proliferation set's): r_ Pearson, rho_ Spearman, wc_ within each "
                                   "--classes ROI, loc_ after removing the --smooth-um Gaussian trend. candidate = "
                                   "r_artefact >= r_floor, r_artefact - r_prolif >= --r-margin and lawn ratio > 1; "
                                   "r_floor = --r-art-min, raised to the largest positive r_artefact of the "
                                   "--controls plus the margin. Report only: nothing is dropped. With no "
                                   "off-tissue molecules (a Catalog cut to the tissue) every gene is "
                                   "'unassessable', which is not a pass. Writes <out>.artefact.tsv, <out>.lawn.tsv "
                                   "and the provenance.")
    add_dataset_args(a, model=False, roi=False, positional=True)
    add_output_args(a)
    a.add_argument("--roi", "-r", action="append", required=True, metavar="TISSUE_ROI",
                   help="tissue ROI geojson (repeatable; several ROIs are joined)")
    a.add_argument("--off-roi", action="append", required=True, metavar="LAWN_ROI",
                   help="off-tissue (bare chip / lawn) ROI geojson (repeatable); molecules inside a tissue ROI are "
                        "left out")
    a.add_argument("--query", nargs="+", action="append", required=True, metavar="GENE",
                   help="genes to check (space- or comma-separated; no default list)")
    a.add_argument("--reference", nargs="+", action="append", required=True, metavar="GENE",
                   help="reference artefact genes, whose summed share is the artefact signal (no default: name a "
                        "gene known to be a lawn artefact on this platform and species)")
    a.add_argument("--proliferation", nargs="+", action="append", metavar="GENE",
                   help="proliferation genes (optional): a candidate must co-vary more with the reference than "
                        "with them. Without them the prolif columns and `candidate` are UNMEASURED")
    a.add_argument("--controls", nargs="+", action="append", metavar="GENE",
                   help="known-biology genes: the candidate floor rises above their largest positive r_artefact "
                        "plus --r-margin (recommended: a Pearson r on per-bin shares is not portable across depth "
                        "or platform)")
    g = a.add_argument_group("gates (each is also a key of module 'qc' in a Parameter file)")
    g.add_argument("--grid-um", type=float, default=None, metavar="UM",
                   help="side of the square bins the shares are computed on, µm (no default; the earlier analysis used the "
                        "18 µm punkst hexagons of one Stereo-seq section; or qc.artefact_grid_um in --params)")
    g.add_argument("--smooth-um", type=float, default=None, metavar="UM",
                   help="sigma of the regional trend removed for the loc_ columns, µm (no default; the earlier analysis used "
                        "180 µm = 10 hexagons on one Stereo-seq section: set it to the scale of the tissue's own "
                        "gradients; or qc.artefact_smooth_um in --params)")
    g.add_argument("--r-art-min", type=float, default=None, metavar="R",
                   help="minimum r_artefact of a candidate (no default; the earlier analysis set 0.2 after one MOSTA section; "
                        "or qc.artefact_r_art_min in --params)")
    g.add_argument("--r-margin", type=float, default=None, metavar="R",
                   help="minimum r_artefact - r_prolif of a candidate, also added to the controls' r (required "
                        "with --proliferation or --controls; the earlier analysis set 0.1 after one MOSTA section; or "
                        "qc.artefact_r_margin in --params)")
    a.add_argument("--classes", metavar="ROI",
                   help="ROI file whose ROIs are the classes of the wc_ (within-class) columns, e.g. a Domain "
                        "partition; bins outside every ROI have no class. Without it wc_ is NaN")
    g.add_argument("--min-class-bins", type=int, default=None, metavar="N",
                   help="wc_: classes with fewer bins are skipped (required with --classes; a count, so scale it "
                        "with the grid; the earlier analysis used 50 hexagons; or qc.artefact_min_class_bins in --params)")
    g.add_argument("--lawn-min-counts", type=int, default=None, metavar="N",
                   help="<out>.lawn.tsv lists genes with at least N counts on + off tissue (default 1, every gene "
                        "seen; or qc.artefact_lawn_min_counts in --params)")
    a.add_argument("--refresh", action="store_true", help="re-extract the cached molecules")
    S.add_source_arg(a)
    params.add_params_arg(a)
    a.set_defaults(func=run_artefact)


# ---------------------------------------------------------------- helpers

def _one_region(roi_args):
    regs = M.regions(roi_args)
    if len(regs) != 1:
        raise AmbiguousError(f"qc nuclear checks one ROI; the ROI files hold {len(regs)}: pick one "
                             f"(`cartoagent roi copy --name ...`)", choices=[r.name for r in regs])
    if regs[0].roi is None:              # the whole Sample: no crop box to check the stain on
        raise UserFixableError("qc nuclear needs one ROI file (-r ROI.geojson), not the whole Sample")
    return regs[0]


def _known_genes(ds):
    try:
        return list(ds.genes()["gene"].astype(str))
    except UserFixableError:
        return None


def _intersect(a, b):
    box = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return box if box[2] > box[0] and box[3] > box[1] else None


def frame_check(ds, ref, box):
    """Check a crop box against the raster's header bounds (bounds_um): -> (crop box clipped to them, frame record).
    No overlap -> exit 4 (the ROI is off the raster, or the raster is not in the Catalog's µm frame)."""
    h = rastmod.header(ref) or {}
    bu = h.get("bounds_um")
    rec = {"requested": [round(v, 3) for v in box], "raster_bounds_um": bu, "clipped": False}
    try:
        cb = tuple(ds.bbox())
        rec["catalog_bbox"] = list(cb)
    except UserFixableError:
        cb = None
    if not bu:
        rec["note"] = "the raster header gives no bounds: the crop box is not checked"
        return tuple(box), rec
    if cb is not None:
        ov = _intersect(cb, bu)
        area = (cb[2] - cb[0]) * (cb[3] - cb[1])
        rec["catalog_bbox_covered"] = round(((ov[2] - ov[0]) * (ov[3] - ov[1]) / area) if ov and area > 0 else 0.0, 4)
    crop = _intersect(box, bu)
    if crop is None:
        raise UserFixableError(f"the crop box {rec['requested']} does not overlap the raster's bounds {bu} µm: the "
                               f"ROI is off the raster, or the raster is not in the Catalog's µm frame "
                               f"(`cartoagent raster show`, `cartoagent raster register`)")
    if crop != tuple(box):
        rec["clipped"] = True
        log.warning("the crop box %s extends beyond the raster's bounds %s µm; clipped to %s", rec["requested"],
                    bu, [round(v, 3) for v in crop])
    rec["crop"] = [round(v, 3) for v in crop]
    return crop, rec


def _check_size(ref, box, zoom):
    if tools.is_dry_run():
        return
    zooms = {z["zoom"]: z["um_per_px"] for z in (rastmod.describe(ref).get("zooms") or [])}
    if not zooms:
        return
    z = max(zooms) if zoom is None else int(zoom)
    if z not in zooms:
        return
    px = (box[2] - box[0]) * (box[3] - box[1]) / zooms[z] ** 2
    if px > MAX_STAIN_PX:
        fit = [k for k in sorted(zooms, reverse=True)
               if (box[2] - box[0]) * (box[3] - box[1]) / zooms[k] ** 2 <= MAX_STAIN_PX]
        raise UserFixableError(f"the stain crop would be {px / 1e6:.0f} Mpx at z{z}; use a smaller ROI or "
                               + (f"--zoom {fit[0]}" if fit else "a coarser --zoom"))


def _rois_info(regs):
    return [{"name": r.name, "hash": r.key, "file": str(r.roi.source) if r.roi and r.roi.source else None}
            for r in regs if r.roi is not None]


def _fmt(v, nd=3):
    if isinstance(v, str):
        return v
    try:
        return "NaN" if not np.isfinite(v) else f"{v:.{nd}f}"
    except TypeError:
        return str(v)


def _records(df):
    """DataFrame rows as dicts with numpy scalars made plain (NaN -> None in the JSON output)."""
    return [{k: (v.item() if hasattr(v, "item") else v) for k, v in r.items()} for r in df.to_dict("records")]


# ---------------------------------------------------------------- qc nuclear

def run_nuclear(args):
    from cartoagent import orient as orientmod
    from cartoagent.commands.raster import raster_ref
    from cartoagent.tsv import write_tsv
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    P = params.from_args(args)
    shift_um = float(P.get("qc", "nuclear_shift_um", flag="--shift-um", default=3.0, provenance=SHIFT_PROV))
    step_um = float(P.get("qc", "nuclear_step_um", flag="--shift-step-um", default=0.5, provenance=STEP_PROV))
    if shift_um < 0 or step_um <= 0:
        raise UserFixableError("--shift-um must be >= 0 and --shift-step-um > 0")
    genes = _genes(args.genes)
    if not genes:
        raise UserFixableError("--genes: name at least one gene")
    anchor, contrast = args.anchor, args.contrast
    table_genes = list(dict.fromkeys([anchor] + ([contrast] if contrast else []) + genes))
    known = _known_genes(ds)
    if known is not None and anchor not in known:
        raise UserFixableError(f"the anchor gene {anchor} is not among the Dataset's genes")
    reg = _one_region(args.roi)
    name = args.raster
    ref = raster_ref(ds, name)
    crop_box, frame = frame_check(ds, ref, reg.bounds(shift_um))
    _check_size(ref, crop_box, args.zoom)
    route = M.choose_source(ds, None, args.source)
    df = M.load_molecules(ds, rois=[reg.roi], layers=[], refresh=args.refresh, source=route)
    crop = Q.stain_crop(ref, crop_box, args.zoom)
    if tools.is_dry_run() or crop is None:
        return {"dry_run": True, "commands": tools.commands_run()}
    img, origin, upp, meta = crop
    nuc, tissue, thr = Q.nuclei_mask(img)
    gene_col = df["gene"].astype(str).to_numpy()
    T, sh = Q.nuclear_pileup(df["x"], df["y"], gene_col, df["count"], img, upp, origin, table_genes, anchor,
                             shift_um, step_um, contrast=contrast, y_down=True, nuclei=(nuc, tissue))
    T.insert(1, "role", ["anchor" if g == anchor else "contrast" if g == contrast else "query" for g in T["gene"]])
    tsv = write_tsv(T, f"{out}.nuclear.tsv")

    def marks(gene, colour):
        s = gene_col == gene
        c = np.floor((df["x"].to_numpy(float)[s] + sh["dx"] - origin[0]) / upp)
        r = np.floor((df["y"].to_numpy(float)[s] + sh["dy"] - origin[1]) / upp)
        return c, r, colour
    mk = [marks(anchor, (255, 0, 255))] + ([marks(contrast, (255, 220, 0))] if contrast else [])
    png, step = Q.nuclei_png(f"{out}.nuclei.png", img, nuc, mk)
    place = orientmod.Orient().place(origin[0], origin[1], upp * step, -(-img.shape[1] // step),
                                     -(-img.shape[0] // step))
    side = orientmod.write_sidecar(png, place, {"kind": "qc nuclear", "raster": name})
    warnings = []
    if sh["on_edge"]:
        warnings.append(f"the best shift ({sh['dx']:+.2f}, {sh['dy']:+.2f}) µm lies on the edge of the "
                        f"+-{shift_um:g} µm search: widen --shift-um, or check the registration with "
                        f"`cartoagent raster register`")
    if not sh["anchor_enrichment"] > 1:
        warnings.append(f"the anchor {anchor} does not pile on nuclei at any shift (enrichment "
                        f"{sh['anchor_enrichment']:.2f}): the stain may not be registered, or {anchor} is not "
                        f"nuclear here; read the enrichments with care")
    if step > 1:
        warnings.append(f"{png} is subsampled by {step} (the crop is longer than 4000 px): some molecule marks may "
                        f"be missing from the image; the table is computed at full resolution")
    for w in warnings:
        log.warning("%s", w)
    stain = {"raster": name, "raster_file": str(ref), "zoom": meta["zoom"], "um_per_px": upp, "png_step": step,
             "size": [int(img.shape[1]), int(img.shape[0])], "origin_um": [round(v, 3) for v in origin],
             "otsu_threshold": thr, "nuclear_pixel_share": sh["nuclear_pixel_share"],
             "missing_tiles": meta["missing_tiles"], "tiles": meta["tiles"]}
    outputs = [str(tsv), png, side]
    gates = P.report()
    prov = tools.write_provenance(out, kind="qc-nuclear", inputs={
        "dataset": S.dataset_record(ds, route), "route": route, "sample": ds.sample,
        "raster": str(ref), "rois": _rois_info([reg])}, outputs=outputs,
        params={"genes": genes, "anchor": anchor, "contrast": contrast, "shift_um": shift_um, "step_um": step_um,
                "zoom": args.zoom, "gates": gates},
        notes={"shift": sh, "frame": frame, "stain": stain, "warnings": warnings})
    lines = [f"{ds.name}/{ds.sample} ROI {reg.name}: {sh['n_reads_used']} molecule rows inside the {name} crop "
             f"({upp:.3g} µm/px, nuclei {sh['nuclear_pixel_share']:.0%} of tissue pixels)",
             f"shift dx {sh['dx']:+.2f} µm, dy {sh['dy']:+.2f} µm: {anchor} enrichment {sh['anchor_enrichment']:.2f} "
             f"(unshifted {sh['anchor_unshifted']:.2f})"
             + (f"; {contrast} {_fmt(sh['contrast_enrichment'], 2)}" if contrast else "; contrast UNMEASURED"),
             f"{'gene':<16} {'role':<9} {'mids':>9} {'nuclear':>8} {'enrich':>7}"]
    for r in T.itertuples(index=False):
        lines.append(f"{r.gene:<16} {r.role:<9} {r.mids:>9} {_fmt(r.nuclear_share):>8} {_fmt(r.enrichment, 2):>7}")
    lines += [f"WARNING: {w}" for w in warnings]
    lines += [f"table       {tsv}", f"image       {png}"] + ([f"provenance  {prov}"] if prov else [])
    echo("\n".join(lines))
    return {"dataset": ds.name, "sample": ds.sample, "roi": reg.name, "shift": sh, "frame": frame, "stain": stain,
            "table": _records(T), "warnings": warnings, "gates": gates, "outputs": outputs,
            "provenance": str(prov) if prov else None}


# ---------------------------------------------------------------- qc artefact

def _load_without(ds, regs, exclude, refresh, source="auto"):
    """Molecules of each region, each molecule once: rows inside an earlier region or inside an `exclude` ROI are
    left out. source: a concrete Route (molecules.choose_source) or auto."""
    frames, seen = [], []
    for reg in regs:
        df = M.load_molecules(ds, rois=[reg.roi], layers=[], refresh=refresh, source=source)
        if df is None or not len(df):
            seen.append(reg.roi)
            continue
        x, y = df["x"].to_numpy(float), df["y"].to_numpy(float)
        drop = np.zeros(len(df), bool)
        for r in list(exclude) + seen:
            drop |= roimod.contains_xy(r, x, y)
        frames.append(df.loc[~drop, ["x", "y", "gene", "count"]])
        seen.append(reg.roi)
    if not frames:
        return pd.DataFrame({"x": [], "y": [], "gene": [], "count": []})
    return pd.concat(frames, ignore_index=True)


def _classes(path):
    rois = roimod.load_rois(path)

    def fn(x, y):
        cls = np.full(len(x), -1, np.int64)
        for i, r in enumerate(rois):
            m = (cls < 0) & roimod.contains_xy(r, x, y)
            cls[m] = i
        return cls
    return fn, [r.name for r in rois]


def artefact_gates(args, P):
    """The artefact gates, every one read before any molecule is loaded (exit 4 early)."""
    prolif, ctrl = _genes(args.proliferation), _genes(args.controls)
    g = {"grid_um": P.get("qc", "artefact_grid_um", flag="--grid-um"),
         "smooth_um": P.get("qc", "artefact_smooth_um", flag="--smooth-um"),
         "r_art_min": P.get("qc", "artefact_r_art_min", flag="--r-art-min")}
    need_margin = bool(prolif or ctrl)
    rm = P.get("qc", "artefact_r_margin", flag="--r-margin",
               default=params.REQUIRED if need_margin else params.UNMEASURED)
    g["r_margin"] = None if params.is_unmeasured(rm) else rm
    g["min_class_bins"] = (P.get("qc", "artefact_min_class_bins", flag="--min-class-bins") if args.classes
                           else None)
    g["lawn_min_counts"] = P.get("qc", "artefact_lawn_min_counts", flag="--lawn-min-counts", default=1,
                                 provenance=LAWN_MIN_PROV)
    return g


def run_artefact(args):
    from cartoagent.tsv import write_tsv
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    P = params.from_args(args)
    gt = artefact_gates(args, P)
    query, reference = _genes(args.query), _genes(args.reference)
    prolif, controls = _genes(args.proliferation), _genes(args.controls)
    tissue = M.regions(args.roi)
    lawn_regs = M.regions(args.off_roi)
    if any(r.roi is None for r in tissue + lawn_regs):
        raise UserFixableError("-r and --off-roi need ROI files")
    classes, class_names = (_classes(args.classes) if args.classes else (None, []))
    route = M.choose_source(ds, None, args.source)
    on = _load_without(ds, tissue, [], args.refresh, route)
    off = _load_without(ds, lawn_regs, [r.roi for r in tissue], args.refresh, route)
    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run()}
    frame = {}
    try:
        cb = tuple(ds.bbox())
        lawn_geom = roimod.union([r.roi for r in lawn_regs]).geom
        inside = lawn_geom.intersection(roimod.rect(*cb)).area
        frame = {"catalog_bbox": list(cb),
                 "off_roi_area_in_catalog": round(inside / lawn_geom.area, 4) if lawn_geom.area > 0 else None}
    except UserFixableError:
        pass
    T, info = Q.artefact_check(on, off, query, reference, gt["grid_um"], gt["smooth_um"], gt["r_art_min"],
                               proliferation=prolif, r_margin=gt["r_margin"], controls=controls,
                               features=_known_genes(ds), classes=classes, min_class_bins=gt["min_class_bins"])
    tot_on, tot_off = info.pop("totals")
    L = Q.lawn_ratios(tot_on, tot_off, gt["lawn_min_counts"])
    tsv = write_tsv(T, f"{out}.artefact.tsv")
    lawn_tsv = write_tsv(L, f"{out}.lawn.tsv")
    if info["lawn"] == "unassessable" and frame.get("off_roi_area_in_catalog") is not None \
            and frame["off_roi_area_in_catalog"] < 0.5:
        info["warnings"].append(f"only {frame['off_roi_area_in_catalog']:.0%} of the off-tissue ROI lies inside "
                                f"the Catalog's bounding box")
    for w in info["warnings"]:
        log.warning("%s", w)
    counts = {s: int((T["status"] == s).sum()) for s in Q.STATUS if (T["status"] == s).any()}
    outputs = [str(tsv), str(lawn_tsv)]
    gates = P.report()
    summary = {k: info[k] for k in ("n_bins", "n_on", "n_off", "lawn", "r_floor", "r_art_min", "r_margin",
                                    "controls", "controls_absent", "proliferation", "proliferation_absent")}
    prov = tools.write_provenance(out, kind="qc-artefact", inputs={
        "dataset": S.dataset_record(ds, route), "route": route, "sample": ds.sample,
        "tissue_rois": _rois_info(tissue), "off_rois": _rois_info(lawn_regs),
        "classes": {"file": args.classes, "names": class_names} if args.classes else None}, outputs=outputs,
        params={"query": query, "reference": reference, "proliferation": prolif, "controls": controls,
                "gates": gates},
        notes={"summary": summary, "status_counts": counts, "frame": frame, "warnings": info["warnings"]})
    lines = [f"{ds.name}/{ds.sample}: {info['n_on']:.0f} molecules on tissue in {info['n_bins']} bins of "
             f"{gt['grid_um']:g} µm; {info['n_off']:.0f} off tissue (lawn {info['lawn']})",
             f"candidate floor r_floor {info['r_floor']:.3f} (minimum {info['r_art_min']:g}"
             + (f", controls {', '.join(f'{g} {_fmt(r)}' for g, r in info['controls'].items())}"
                if info["controls"] else "") + ")",
             f"{'gene':<16} {'status':<13} {'lawn':>7} {'r_art':>7} {'r_prolif':>8} {'loc_art':>7}"]
    for r in T.itertuples(index=False):
        lines.append(f"{r.gene:<16} {r.status:<13} {_fmt(r.lawn_ratio, 2):>7} {_fmt(r.r_artefact):>7} "
                     f"{_fmt(r.r_prolif):>8} {_fmt(r.loc_artefact):>7}")
    lines += [f"WARNING: {w}" for w in info["warnings"]]
    lines += [f"table       {tsv}", f"lawn        {lawn_tsv}"] + ([f"provenance  {prov}"] if prov else [])
    echo("\n".join(lines))
    return {"dataset": ds.name, "sample": ds.sample, "summary": summary, "status_counts": counts, "frame": frame,
            "table": _records(T), "warnings": info["warnings"], "gates": gates, "outputs": outputs,
            "provenance": str(prov) if prov else None}
