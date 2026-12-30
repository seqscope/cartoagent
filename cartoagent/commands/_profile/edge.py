"""`cartoagent profile edge`: shares of labels by the signed distance from the edge of a structure (nuclei, cells, a
region drawn by hand, a region made of cell clusters or programs), per distance bin and per named zone.

    cartoagent profile edge DATASET (--structure-file FILE | --structure-labels LAYER:K,K | --structure-genes G,G)
        --bins=LO:HI:STEP|E0,E1,.. [--zones NAME=A:B,NAME=A:B] [--compare A/B ..] [-l LAYERS]
        [--units molecules|hexagons|cells] [-r ROI ..] [--sample S|all]
        [--exclude-labels LAYER:K,K|structure ..] [--within LAYER:K,K ..] [--blocks UM] -o OUT

The distance, the sums, the ratios, the notes and the check map are cartoagent-lite's `edge_profile` (its module doc);
the units are read here (cartoagent/profile_edge.py). Only sums, no test.

Shares. Absolute, always: of ALL labels of the layer. Relative, when asked for a layer: of the labels left after
--exclude-labels, or of the --within labels only. Both stand side by side; a ratio A/B of two zones is
log2(share in A / share in B), and log2_ratio_rel = log2_ratio - log2_ratio_kept (the kept labels as a whole). A label
with less than one transcript (cell) in either zone gets no ratio; the column note of the table says so.

Regions: every ROI of -r (clipped to --bbox), --bbox alone, or the whole Sample (`all`). Each is computed alone and is
one line of the tables and of `cartoagent plot profile`. The units inside a hole of a region are left out. A structure
made by labels or genes is found on the region grown by the largest distance and four times the smoothing, so that no
distance is cut by the edge of what was read.

Such structures are also written as outlines, to look at, to correct by hand and to give back with --structure-file: with
the same --grid the distances are the same. A feature names its Sample and region and is used for these only; it holds
the tissue that was found (property `tissue`), so that neither the rim of the tissue nor the end of what was read is an
edge.

Outputs (all Samples and regions of a run in one table each):
  <out>.edge.tsv            bins, in the layout of <out>.profile.tsv (s_* = distance) + region units of_label
                            log2_vs_all area_mm2 per_mm2 share_of
  <out>.edge.labels.tsv     per label: its share, and the quantiles of the distances of its own mass
  <out>.edge.zones.tsv      (--zones)   <out>.edge.compare.tsv  (--compare)
  <out>.edge.regions.tsv    per region: structures, areas, units read (in the region), kept (after --mask), used (within
                            the bins) and inside
  <out>.edge.structure.geojson    (--structure-labels, --structure-genes) the structures, one feature per region
  <out>.edge.map[.<region>].png   units, structures and zone limits: look at it first
  <out>.edge.notes.md       sentences ready for a caption
  <out>.edge.provenance.json
Draw <out>.edge.tsv with `cartoagent plot profile`.
"""

import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FC
from cartoagent import layers as laymod, molecules as M, params, profile_edge as PE, roi as roimod, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.commands import profile as CP
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")
EP = PE._ep
FILE_FLAGS = [v[0] for v in PE.PARAMS.values()]


def register(sub):
    ex = FC.help_example("profile edge") if "profile edge" in FC.EXAMPLES else {}
    p = sub.add_parser(
        "edge", help="shares of labels by the distance from the edge of a structure (nuclei, cells, a drawn region, a "
                     "tumour), with named zones and their log2 ratios",
        description="Give every transcript (or hexagon, or segmented cell) its distance to the nearest edge of a "
                    "structure, below 0 inside and above 0 outside, and sum the labels per distance bin and per named "
                    "zone. The structures are outlines of a file, or the places where chosen labels or genes are dense. "
                    "Shares are absolute (of all labels of the layer) and, when asked, also relative (after some labels "
                    "are left out). Sums only, no test. Every ROI of -r is a region of its own, without the units inside "
                    "its holes; --sample all runs every Sample of a Multi-sample dataset into one set of tables. Look "
                    "at <out>.edge.map*.png first; draw <out>.edge.tsv with `cartoagent plot profile`. Structures made "
                    "by labels or genes are also written as outlines, <out>.edge.structure.geojson, which can be "
                    "corrected by hand and given back with --structure-file.", **ex)
    add_dataset_args(p, positional=True)
    add_output_args(p)
    st = p.add_mutually_exclusive_group(required=True)
    st.add_argument("--structure-file", metavar="FILE",
                    help="GeoJSON polygons taken as the structures as they are (holes count as outside, overlapping "
                         "polygons are joined): nuclei, cells, a hand-drawn region. Include the outlines just outside "
                         "your regions, since the nearest one may lie there (`roi from-cells --margin`). An outline that "
                         "names its Sample (property sample) is used for that Sample only. The "
                         "<out>.edge.structure.geojson of an earlier run is used for the regions it was made for, and "
                         "gives the same distances with the same --grid")
    st.add_argument("--structure-labels", "--structure-factors", dest="structure_labels", metavar="LAYER:K,K",
                    help="labels that make the structures: where their smoothed share is at least "
                         "--structure-min-fraction. With --units hexagons or cells they are counted in cells (a -cell "
                         "layer) or in hexagons (a model), else in transcripts")
    st.add_argument("--structure-genes", metavar="G,G",
                    help="genes that make the structures, by their smoothed share of all transcripts (only with --units "
                         "molecules)")
    p.add_argument("--bins", required=True, metavar="LO:HI:STEP|E0,E1,..",
                   help="distance bins in µm, below 0 inside the structures, above 0 outside: a range with a step "
                        "(--bins=-3:16:1) or the edges (--bins=-inf,-50,0,50,inf). inf is allowed at the two ends. Units "
                        "outside the bins are not used")
    p.add_argument("--layers", "-l", help="comma list of layers (default: the model)")
    p.add_argument("--units", choices=EP.UNITS, default="molecules",
                   help="what is read. molecules (default): transcripts x probability of the up to three labels. "
                        "hexagons: the probabilities of every label of the model x the transcripts of the hexagon (they "
                        "come from a Run directory's FICTURE2 output). cells: one per segmented cell, so shares of "
                        "cells; needs -cell layers")
    p.add_argument("--weight", choices=("posterior", "top"), default="posterior",
                   help="posterior (default), or top: only the most probable label counts")
    p.add_argument("--mask", action="append", default=[], metavar="LAYER:K,K",
                   help="keep only molecules whose top label (K1) in LAYER is one of K (e.g. the cells of one type). "
                        "Repeatable (all must hold); only with --units molecules. The structures are made without it")
    p.add_argument("--zones", metavar="NAME=A:B,NAME=A:B",
                   help="named distance ranges in µm, A included, B not; inf allowed; zones may overlap")
    p.add_argument("--compare", action="append", default=[], metavar="A/B",
                   help="log2 of the share in zone A over the share in zone B, for every label with at least one "
                        "transcript (cell) in both zones; the others have an empty ratio and a note (repeatable)")
    p.add_argument("--exclude-labels", action="append", default=[], metavar="LAYER:K,K|structure",
                   help="also give relative shares: of the labels left after these are left out (e.g. the labels of the "
                        "structure itself). The word `structure` means the labels of --structure-labels. One list per "
                        "layer; the absolute shares stay")
    p.add_argument("--within", action="append", default=[], metavar="LAYER:K,K",
                   help="also give relative shares: of these labels only (e.g. the immune programs). One list per layer, "
                        "this or --exclude-labels; the absolute shares stay")
    p.add_argument("--min-count", type=float, default=None, metavar="N",
                   help="leave a ratio empty when the two zones together hold fewer transcripts (cells) of the label "
                        "(default: only the rule of --compare)")
    p.add_argument("--blocks", type=float, default=None, metavar="UM",
                   help="also give each ratio a 95 %% interval, by drawing squares of UM µm of the region again. It "
                        "describes this section, not other sections or patients (default: no interval)")
    p.add_argument("--draws", type=int, default=None, metavar="N", help="draws of --blocks (default 2000)")
    p.add_argument("--seed", type=int, default=None, metavar="N", help="random seed of --blocks (default 0)")
    p.add_argument("--grid", type=float, default=None, metavar="UM",
                   help="size of the squares on which distances are measured (default: a quarter of the narrowest bin or "
                        "zone, at most 5 µm; for --structure-file an eighth, and at most a twentieth of the side of a "
                        "typical outline). Run again with half of it to see whether a ratio near the edge depends on it")
    for key, (flag, _, metavar, text) in PE.PARAMS.items():
        p.add_argument(flag, type=float, default=None, metavar=metavar,
                       help=f"structures made by labels or genes: {text}. Set per tissue, no default: look at the map "
                            f"this command draws; or {PE.MOD}.{key} in --params")
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in um (clips the ROIs, or replaces them)")
    p.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    S.add_source_arg(p)
    params.add_params_arg(p)
    p._negative_number_matcher = EP.NEGATIVE       # --bins -3:16:1 also parses without the '='
    p.set_defaults(func=run_edge)


# ---------------------------------------------------------------- what was typed

def _spec(args):
    """Everything typed that needs no Dataset, checked before any read."""
    edges = PE.user(EP.parse_bins)(args.bins)
    zones = PE.user(EP.parse_zones)(args.zones)
    PE.user(EP.check_zones)(zones, edges)
    pairs = PE.user(EP.parse_compare)(args.compare, zones)
    if args.blocks is None and (args.draws is not None or args.seed is not None):
        raise UserFixableError("--draws and --seed belong to --blocks")
    if (args.blocks is not None and args.blocks <= 0) or (args.grid is not None and args.grid <= 0) \
            or (args.draws is not None and args.draws < 1):
        raise UserFixableError("--blocks and --grid must be above 0, --draws at least 1")
    if args.mask and args.units != "molecules":
        raise UserFixableError("--mask is a rule per molecule: it needs --units molecules")
    if args.structure_genes and args.units != "molecules":
        raise UserFixableError("--structure-genes counts molecules: it needs --units molecules")
    P = params.from_args(args)
    rule = polys = outlines = None
    if args.structure_file:
        given = [f for f in FILE_FLAGS if getattr(args, f.lstrip("-").replace("-", "_")) is not None]
        if given:
            raise UserFixableError(f"{given[0]} belongs to structures made by labels or genes, not to --structure-file")
        outlines = PE.structure_outlines(args.structure_file)
        polys = [p for o in outlines for p in o.polys]
    else:
        rule = PE.user(EP.check_rule)({k: float(P.get(PE.MOD, key, flag=flag))
                                       for key, (flag, k, _, _) in PE.PARAMS.items()})
    made_by = PE.user(EP.parse_labels)(args.structure_labels, "--structure-labels") if args.structure_labels else None
    return {"edges": edges, "zones": zones, "pairs": pairs, "rule": rule, "polys": polys,
            "outlines": outlines, "made_by": made_by,
            "genes": CP._gene_list(args.structure_genes), "masks": PE.user(PE._ap.parse_masks)(args.mask),
            "reach": EP.reach_of(edges, zones), "breaks": EP.breaks_of(edges, zones), "gates": P.report(),
            "cell": args.grid or EP.grid_step(edges, zones, outlines=polys), "draws": args.draws or 2000,
            "seed": args.seed or 0, "hard": args.weight == "top"}


def _check_units(lays, units):
    for ly in lays:
        if units == "hexagons" and ly.kind != "decode":
            raise UserFixableError(f"--units hexagons needs a model layer, and {ly.id} is a layer of cells (use --units "
                                   "cells or molecules)")
        if units == "cells" and ly.kind == "decode":
            raise UserFixableError(f"--units cells needs a -cell layer, and {ly.id} is a model decoded per molecule (use "
                                   "--units hexagons or molecules)")


def _layers(ds, args, sp):
    """(profiled layers, the structure's layer or None, [(mask layer id, Ks)], mask layers, {layer: Relative})."""
    lays = laymod.resolve_many(ds, args.layers)
    _check_units(lays, args.units)
    slay = None
    made = None
    if sp["made_by"]:
        slay = laymod.resolve(ds, sp["made_by"][0])
        CP._check_ks(slay, sp["made_by"][1], "--structure-labels")
        made = (slay.id, sp["made_by"][1])
    mlays = [laymod.resolve(ds, m) for m, _ in sp["masks"]]
    for ml, (_, ks) in zip(mlays, sp["masks"]):
        CP._check_ks(ml, sorted(ks), "--mask")
    masks = [(ml.id, ks) for ml, (_, ks) in zip(mlays, sp["masks"])]
    rel = PE.user(EP.parse_relative)(args.exclude_labels, args.within, [ly.id for ly in lays], made,
                                     lambda name: laymod.resolve(ds, name).id)
    for ly in lays:
        if ly.id in rel and ly.n_labels:
            PE.user(EP.check_relative)(ly.id, rel[ly.id], ly.n_labels)
    return lays, slay, masks, mlays, rel


# ---------------------------------------------------------------- the units of one region

def _inside(roi, df):
    return np.ones(len(df), bool) if roi is None else roimod.contains_xy(roi.geom, df["x"].to_numpy(float),
                                                                         df["y"].to_numpy(float))


def _read(ds, args, sp, roi, lays, slay, masks, mlays):
    """The units of one region: {'sets': [(layers, Points inside the region)], 'structure': Structure or None (outlines),
    'read': units in the region, 'kept': those that pass --mask, 'holes': units inside its holes, left out, 'routes',
    'files'}, or None in a dry run."""
    if roi is None or sp["polys"] is not None:              # a region with a hole is read by its outer outline
        around = PE.filled(roi) if roi is not None and roimod.has_holes(roi.geom) else roi
    else:
        around = PE.grown(roi, sp["reach"] + 4 * sp["rule"]["sigma_um"])
    hard, rois, kw = sp["hard"], [around] if around is not None else None, {"refresh": args.refresh,
                                                                            "source": args.source}
    out = {"sets": [], "structure": None, "read": 0, "kept": 0, "holes": 0, "routes": [], "files": [], "joins": None}

    def in_holes(df):
        return PE.in_holes(roi, df["x"].to_numpy(float), df["y"].to_numpy(float))
    if args.units == "molecules":
        load = list({ly.id: ly for ly in lays + ([slay] if slay else []) + mlays}.values())
        df = M.load_molecules(ds, rois=rois, layers=load, **kw)
        if tools.is_dry_run():
            return None
        out["routes"].append(df.attrs.get("route"))
        out["joins"] = df.attrs.get("joins")
        sel = _inside(roi, df)
        out["read"] = int(sel.sum())
        kept, _ = S._lite_user(S._lm.restrict, df[sel], [(lid, ks, True) for lid, ks in masks])
        out["kept"], out["holes"] = len(kept), in_holes(df)
        out["sets"].append((lays, PE.user(EP.points_from_molecules)(kept, [ly.id for ly in lays], hard)))
        if slay is not None:
            pts = PE.user(EP.points_from_molecules)(df, [slay.id], hard)
            out["structure"] = PE.structure_units(pts, slay.id, sp["made_by"][1], sp["rule"])
        elif sp["genes"]:
            cnt = df["count"].to_numpy(float)
            hit = df["gene"].astype(str).isin(sp["genes"]).to_numpy()
            out["structure"] = EP.Structure(x=df["x"].to_numpy(float), y=df["y"].to_numpy(float), all_w=cnt,
                                            sig_w=np.where(hit, cnt, 0.0), rule=sp["rule"])
        return out

    def units(ly):
        """(Points, the table) of a layer in its own unit: the hexagons of a model, or the cells of a -cell layer."""
        if ly.kind == "decode":
            hx = M.load_hexes(ds, rois=rois, model=ly.model, **kw)
            if tools.is_dry_run():
                return None, None
            pts, src = PE.hexagon_points(ds, hx, ly.id, hard)
            out["files"].append(src)
            out["routes"].append(hx.attrs.get("route"))
            return pts, hx
        df = M.load_cells(ds, rois=rois, cell_model=ly.model, **kw)
        if tools.is_dry_run():
            return None, None
        out["routes"].append(df.attrs.get("route"))
        return PE.cell_points(df, ly.id), df
    for ly in lays:
        pts, df = units(ly)
        if pts is None:
            continue
        sel = _inside(roi, df)
        out["read"] += int(sel.sum())
        out["kept"] = out["read"]
        out["holes"] += in_holes(df)
        out["sets"].append(([ly], pts.take(sel)))
        if slay is not None and slay.id == ly.id:
            out["structure"] = PE.structure_units(pts, slay.id, sp["made_by"][1], sp["rule"])
    if slay is not None and out["structure"] is None:
        pts, _ = units(slay)
        if pts is not None:
            out["structure"] = PE.structure_units(pts, slay.id, sp["made_by"][1], sp["rule"])
    return None if tools.is_dry_run() else out


def _region(ds, args, sp, roi, name, got, rel, seed):
    """(tables, regions row, Field, points per set) of one region; EP.NoEdge when it has no edge or no unit."""
    sets = got["sets"]
    xy = [(p.x, p.y) for _, p in sets]
    if not sum(len(x) for x, _ in xy):
        raise EP.NoEdge(f"region {name}: no unit lies in it" + (" (after --mask)" if sp["masks"] else ""))
    if roi is not None:
        shape, box = PE.rings(roi.geom), tuple(roi.bounds)
    else:
        X, Y = np.concatenate([x for x, _ in xy]), np.concatenate([y for _, y in xy])
        shape, box = None, (X.min(), Y.min(), X.max(), Y.max())
    st = got["structure"]
    if st is None:
        st, said = EP.outlines_for(sp["outlines"], sp["sample_names"], name)
        if said:
            log.warning("%s", said)
    f = PE.user(EP.measure)(st, shape, box, xy, sp["cell"], sp["reach"], sp["breaks"], name=name)
    ident = {**S._identity(ds), "region": name}
    parts, used, inside, li = [], 0, 0, 0
    for (lays, pts), d, on in zip(sets, f.d, f.on):
        t = PE.user(EP.edge_tables)(
            pts, d, [S._LiteLayer(ly) for ly in lays], sp["edges"], sp["zones"], sp["pairs"], rel, f.area, on,
            args.min_count, args.blocks, sp["draws"], [sp["seed"], seed], args.weight, args.units, ident,
            first_layer=li, note=log.warning)
        parts.append(t)
        used += t["n_used"]
        inside += int((EP.member(d, sp["edges"][0], sp["edges"][-1]) & (d < 0)).sum())
        li += len(lays)
    if not used:
        raise EP.NoEdge(f"region {name}: no unit lies within the bins")
    row = {**ident, "layers": ",".join(ly.id for lays, _ in sets for ly in lays), "units": args.units,
           "structure": sp["words"], **f.info, "grid_um": sp["cell"], "units_read": got["read"], "units_kept": got["kept"],
           "units_used": used, "units_inside": inside}
    return parts, row, f, xy


# ---------------------------------------------------------------- run

def _structure_words(args, sp, slay):
    if sp["polys"] is not None:
        return f"the outlines of {Path(args.structure_file).name}"
    if slay is not None:
        return f"the structures of {slay.id} {EP.label_words(sp['made_by'][1])}"
    return f"the structures of the genes {', '.join(sp['genes'])}"


def run_edge(args):
    from cartoagent.dataset import open_from_args
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    sp = _spec(args)
    keys = CP._sample_keys(args)
    rois = CP._rois(args, holes="left_out") or [None]
    alone = len(keys) * len(rois) == 1
    parts, rows, fields, skipped, records, joins, found, holes = [], [], [], [], [], {}, [], []
    info = {}
    for s in keys:
        ds = open_from_args(args, sample=s)
        lays, slay, masks, mlays, rel = _layers(ds, args, sp)
        sp["words"] = _structure_words(args, sp, slay)
        sp["sample_names"] = [ds.sample, roimod.catalog_id(ds)]
        if sp["genes"]:
            sp["genes"] = M._check_genes(ds, sp["genes"])
        info.setdefault("layers", [ly.id for ly in lays])
        routes, files = [], []
        for roi in rois:
            name = roi.name if roi is not None else "all"
            got = _read(ds, args, sp, roi, lays, slay, masks, mlays)
            if got is None:                                     # dry run: the reads are planned, nothing is written
                continue
            routes += got["routes"]
            files += [f for f in got["files"] if f]
            try:
                t, row, f, xy = _region(ds, args, sp, roi, name, got, rel, len(rows) + len(skipped))
            except EP.NoEdge as e:
                if alone:
                    raise UserFixableError(str(e)) from None
                log.warning("%s: left out", e)
                skipped.append({"sample": ds.sample, "region": name, "reason": str(e)})
                continue
            if sp["polys"] is not None and not f.info["structures"]:
                log.warning("region %s: no outline of %s meets it; its distances are to outlines around it", name,
                            args.structure_file)
            parts += t
            rows.append(row)
            fields.append((ds.sample, name, f, xy))
            joins[f"{ds.sample}/{name}"] = got["joins"]
            if f.outline:
                found.append({**f.outline, "sample": ds.sample, "region": name, "catalog": sp["sample_names"][1]})
            holed = roi is not None and roimod.has_holes(roi.geom)
            if holed:
                holes.append((ds.sample, name, got["holes"]))
            tot = row["units_used"]
            echo(f"profile edge  {ds.name}/{ds.sample}  {name}: {row['structures']} structure(s), "
                 + EP.used_words(tot, row["units_kept"], row["units_read"], args.units, masks)
                 + f", {row['units_inside'] / tot:.1%} inside"
                 + EP.hole_words(holed, got["holes"], args.units))
        if tools.is_dry_run():
            continue
        records.append(S.dataset_record(ds, next((r for r in routes if r), None), files=list(dict.fromkeys(files))))
        info.update(rel=rel, draft=PE.draft_layers(lays), masks=masks,
                    made=(slay.id, sp["made_by"][1]) if slay is not None else None,
                    kept={ly.id: np.flatnonzero(rel[ly.id].kept(ly.n_labels)).tolist() for ly in lays if ly.id in rel})
    if tools.is_dry_run():
        log.info("dry-run: would write %s.edge.{tsv,labels.tsv,regions.tsv,notes.md,map.png}%s", out,
                 "" if sp["polys"] is not None else f" and {out}.edge.structure.geojson")
        return {"dry_run": True, "samples": keys, "regions": [r.name if r is not None else "all" for r in rois]}
    if not parts:
        raise UserFixableError("every region was left out: " + "; ".join(r["reason"] for r in skipped))

    rel, made = info["rel"], info["made"]
    tabs = EP.join_tables(parts, rel)
    outs = [write_tsv(tabs["bins"], f"{out}.edge.tsv"), write_tsv(tabs["labels"], f"{out}.edge.labels.tsv")]
    if sp["zones"]:
        outs.append(write_tsv(tabs["zones"], f"{out}.edge.zones.tsv"))
    if sp["pairs"]:
        outs.append(write_tsv(tabs["compare"], f"{out}.edge.compare.tsv"))
    outs.append(write_tsv(pd.DataFrame(rows)[EP.REGION_COLS], f"{out}.edge.regions.tsv"))
    edge_file = EP.write_structures(f"{out}.edge.structure.geojson", found, sp["cell"])
    if edge_file:
        outs.append(edge_file)
    several = len({s for s, *_ in fields}) > 1
    names = [f"{s}.{n}" if several else n for s, n, *_ in fields]
    for tag, label, (_, _, f, xy) in zip(PE._bs.file_tags(names), names, fields):
        path = f"{out}.edge.map.png" if len(fields) == 1 else f"{out}.edge.map.{tag}.png"
        outs.append(EP.draw_map(f.map, xy, EP.map_breaks(sp["edges"], sp["zones"]), path, title=label))
    own = made is not None and made[0] in info["layers"] and made[0] not in rel
    share_of = {lid: {"absolute": EP.share_text(args.units),
                      "relative": EP.share_text(args.units, rel[lid]) if lid in rel else None,
                      "relative_K": info["kept"].get(lid)} for lid in info["layers"]}
    on_tissue = sp["polys"] is None or ("file" if any(f.on[0] is not None for *_, f, _ in fields) else False)
    notes = EP.notes_text({
        "structure": sp["words"], "units": args.units, "hard": sp["hard"], "structure_labels": made, "own": own,
        "relative": {lid: EP.share_text(args.units, r) for lid, r in rel.items()}, "rule": sp["rule"],
        "grid_um": sp["cell"], "on_tissue": on_tissue, "whole_box": rois == [None],
        "holes": [(f"{s}/{n}" if several else n, k) for s, n, k in holes],
        "ratios": bool(sp["pairs"]), "min_count": args.min_count, "blocks_um": args.blocks, "draws": sp["draws"],
        "masks": [f"{m}: {', '.join(map(str, sorted(k)))}" for m, k in info["masks"]],
        "regions": [(s, n) for s, n, *_ in fields], "draft": info["draft"]})
    npath = Path(f"{out}.edge.notes.md")
    npath.write_text(notes + "\n", encoding="utf-8")
    outs.append(npath)
    if own:
        log.warning("%s", EP.structure_note(*made))

    one = len(records) == 1
    prov = tools.write_provenance(
        f"{out}.edge",
        inputs={**({"dataset": records[0]} if one else {"datasets": records}), "samples": keys if keys != [None] else
                [records[0].get("sample")], "model": args.model, "rois": [str(r) for r in args.roi],
                "structure": {"file": str(args.structure_file)} if args.structure_file else
                {"labels": [made[0], list(made[1])]} if made else {"genes": sp["genes"]}},
        outputs=outs,
        params={"layers": info["layers"], "bins_um": [str(v) if np.isinf(v) else float(v) for v in sp["edges"]],
                "zones": [[z, str(a) if np.isinf(a) else a, str(b) if np.isinf(b) else b] for z, a, b in sp["zones"]],
                "compare": ["/".join(q) for q in sp["pairs"]], "units": args.units, "weight": args.weight,
                "masks": [[m, sorted(k)] for m, k in info["masks"]], "grid_um": sp["cell"], "reach_um": sp["reach"],
                "structure_rule": sp["rule"], "share_of": share_of, "min_count": args.min_count,
                "blocks_um": args.blocks, "draws": sp["draws"] if args.blocks else None,
                "seed": sp["seed"] if args.blocks else None, "bbox": args.bbox, "gates": sp["gates"],
                "elapsed_s": round(time.time() - t0, 2)},
        notes={"regions": rows, "joins": joins, "skipped": skipped, "structure_labels_profiled": own,
               "holes_left_out": {f"{s}/{n}": k for s, n, k in holes},
               "text": notes})
    for lid in info["layers"]:
        echo(f"  {lid}: share of {share_of[lid]['absolute']}"
             + (f"; relative share of {share_of[lid]['relative']}" if lid in rel else ""))
    for line in EP.ratio_lines(tabs["compare"]):
        echo("  " + line)
    echo("look at the map first: wrong structures give wrong distances")
    if edge_file:
        echo(EP.edge_file_words(edge_file, sp["cell"]))
    for o in outs + ([prov] if prov else []):
        echo(str(o))
    return {"dataset": records[0].get("name"), "samples": [r.get("sample") for r in records], "layers": info["layers"],
            "units": args.units, "share_of": share_of, "structure_labels_profiled": own, "regions": rows,
            "skipped": skipped, "grid_um": sp["cell"], "gates": sp["gates"], "notes": notes,
            "outputs": [str(o) for o in outs], "provenance": str(prov) if prov else None}
