"""`cartoagent roi pack`: CartoScope upload payloads of many ROIs, simplified until they fit one bookmark.

A CartoScope bookmark save stores every session asset in one DynamoDB item, and an item cannot exceed 400 KB
(measured live in 2026: `Item size has exceeded the maximum allowed size` on about 2 MB of raw polygon geometry).
`pack` simplifies the polygons (shapely simplify, preserve_topology=True; tolerance 0, then 5 µm rising x1.6 per
step to a 200 µm ceiling) until the payload fits --target-kb, which must stay below 400 KB because the item also
holds the rest of the session.

Refusals (exit 4, nothing written): --target-kb >= 400; the payload still too large at the ceiling; a polygon
part lost to simplification (a lost part also shrinks the payload, so the budget check would pass for the wrong
reason); duplicate ROI titles (CartoScope's deleteRois refuses them); no ROI to pack ('role: hole' display features
are skipped); an ROI whose polygon parts change when roi.load_rois repairs invalid geometry with make_valid
(overlapping parts of one MultiPolygon merged, zero-area parts dropped); the message names it as an input to fix,
not as a part lost to simplification.

Outputs: <out>.per_roi/NN_<title>.geojson (one CartoScope ROI file each), <out>.payload.json (the list of upload
wrappers; <out>.payload.js `window._up = [...];` with --js), <out>.pack.tsv (title color parts holes_dropped
vertices_before vertices_after tolerance) and <out>.pack.provenance.json. Nothing is uploaded.
"""

import json
import shutil
from pathlib import Path

import pandas as pd

from cartoagent import molecules as M, roi as roimod, roi_build as RB, tools
from cartoagent.cli import add_output_args, echo
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv


def register(sub):
    p = sub.add_parser(
        "pack", help="CartoScope upload payloads of many ROIs, simplified to fit one bookmark (local files only)",
        description="Turn an ROI file (any form roi.load_rois reads) into CartoScope upload payloads small enough "
                    "for one bookmark: polygons are simplified (shapely, topology preserved; tolerance 0, then 5 µm "
                    "x1.6 per step up to 200 µm) until the payload fits --target-kb. Refuses when a polygon part "
                    "would be lost, titles repeat, or nothing fits. Writes <out>.per_roi/NN_<title>.geojson, "
                    "<out>.payload.json (or .js) and <out>.pack.tsv. Nothing is uploaded.")
    p.add_argument("rois", metavar="ROIS.geojson", help="the ROIs to pack (FeatureCollection, wrapper list, ...)")
    add_output_args(p)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--dataset", "-d", help="Dataset whose Catalog id (and zoom) go into the payloads")
    g.add_argument("--catalog-id", help="CartoScope catalogId for the payloads (default: the ROIs' own, else '')")
    p.add_argument("--sample", "-s", help="Sample of a Multi-sample dataset (with --dataset)")
    p.add_argument("--runbook", default=None, help="Runbook whose Aliases name Datasets (with --dataset)")
    p.add_argument("--zoom", type=int, default=None, help="zoomLevel of the payloads (default: the Catalog's, else 18)")
    p.add_argument("--target-kb", type=float, default=300.0,
                   help="largest payload in KB (default %(default)s). Must be below 400: a bookmark save stores the "
                        "whole session in one DynamoDB item, whose 400 KB limit was measured live in 2026")
    p.add_argument("--color-by", metavar="PROPERTY",
                   help="colour the ROIs by this property (one palette colour per value; default: each ROI's colour)")
    p.add_argument("--js", action="store_true",
                   help="write <out>.payload.js (`window._up = [...];`, for a browser session) instead of .json")
    p.set_defaults(func=run)


def _dataset(args):
    if not args.dataset:
        return None
    from cartoagent.dataset import open_dataset
    return open_dataset(args.dataset, sample=args.sample, runbook=args.runbook, out=args.out)


def _own_catalog_id(rois):
    ids = {str(r.props.get("catalogId")) for r in rois if r.props.get("catalogId")}
    if len(ids) > 1:
        raise UserFixableError(f"the ROIs carry several catalogIds ({', '.join(sorted(ids))}); pass --catalog-id")
    return ids.pop() if ids else None


def run(args):
    if args.target_kb >= RB.ITEM_LIMIT_KB:
        raise UserFixableError(
            f"--target-kb {args.target_kb:g} is at or above the 400 KB item limit of a CartoScope bookmark "
            "(DynamoDB), so a payload this check passes would still fail at save (the item also holds the rest of "
            "the session). Use the default 300 KB or lower.")
    if args.target_kb <= 0:
        raise UserFixableError("--target-kb must be > 0")
    raw = RB.file_features(args.rois)
    titles = [t for t, _, props in raw if not RB.is_hole(props)]
    dup = sorted({t for t in titles if titles.count(t) > 1})
    if dup:
        raise UserFixableError(f"duplicate ROI titles {dup}: CartoScope's deleteRois refuses them; rename them or "
                               "merge the features into one per title before packing")
    rois = roimod.load_rois(args.rois)
    ds = _dataset(args)
    cat_id = args.catalog_id if args.catalog_id is not None else (None if ds is not None else _own_catalog_id(rois))
    cat_id, zoom = RB.catalog_meta(ds, cat_id, args.zoom)
    color_map = RB.colors_by(rois, args.color_by) if args.color_by else None
    items = RB.pack_items(rois, raw, color_map)
    n_holes_skipped = sum(1 for r in rois if RB.is_hole(r.props))
    if not items:
        raise UserFixableError(f"no payload: {args.rois} has no ROI to pack"
                               + (f" ({n_holes_skipped} 'role: hole' display feature(s) skipped)"
                                  if n_holes_skipped else "") + "; nothing written")
    repaired = RB.repaired_items(items)
    if repaired:
        detail = ", ".join(f"{t} ({a} -> {b} parts)" for t, a, b in repaired)
        raise UserFixableError(
            f"{len(repaired)} ROI(s) have invalid geometry in {args.rois}: repaired on load (make_valid), the "
            f"repair changed their polygon parts, nothing written: {detail}. Overlapping parts of one ROI are "
            "merged and zero-area parts dropped; fix the geometry in the file (union the overlapping parts, remove "
            "the degenerate ones) and pack again.")
    res = RB.simplify_to_budget(items, args.target_kb, cat_id, zoom)
    tol, kb = res["tolerance"], res["kb"]
    if res["lost"]:
        detail = ", ".join(f"{t} ({lost}/{tot} parts)" for t, lost, tot in res["lost"])
        raise UserFixableError(
            f"{len(res['lost'])} ROI(s) lost polygon parts at tolerance {tol:.1f} µm, nothing written: {detail}. "
            "The upload must carry every part of every ROI (a lost part also shrinks the payload, so the size check "
            "cannot be trusted). Check those parts, merge small pieces, or split the ROIs across two bookmarks.")
    if not res["fit"]:
        raise UserFixableError(
            f"{kb:.0f} KB at the {tol:.1f} µm tolerance ceiling still exceeds --target-kb {args.target_kb:g}, "
            "nothing written. Use fewer or larger ROIs, or split them across two bookmarks.")
    payloads = res["payloads"]
    out = tools.ensure_parent(args.out)
    if tools.is_dry_run():
        echo(f"dry-run: would write {len(payloads)} payload(s), {kb:.0f} KB at tolerance {tol:.1f} µm")
        return {"dry_run": True, "n_payloads": len(payloads), "kb": round(kb, 2), "tolerance_um": tol}
    per = Path(f"{out}.per_roi")
    if per.exists():
        shutil.rmtree(per)
    width = max(2, len(str(len(payloads))))
    outputs = []
    for i, doc in enumerate(payloads, 1):
        title = doc["title"]
        geom = next(it for it in items if it["title"] == title)
        g = RB.simplify_parts(geom["geom"], tol)
        outputs.append(roimod.write_roi(per / f"{i:0{width}d}_{M.safe_name(title)}.geojson", g, title, doc["color"],
                                        cat_id, zoom))
    body = json.dumps(payloads, separators=(",", ":"))
    payload_path = Path(f"{out}.payload.js" if args.js else f"{out}.payload.json")
    payload_path.write_text(("window._up = " + body + ";") if args.js else body)
    outputs.append(payload_path)
    table = pd.DataFrame(res["rows"])
    outputs.append(write_tsv(table, f"{out}.pack.tsv"))
    outputs = [str(o) for o in outputs]
    holes = int(table["holes_dropped"].sum()) if len(table) else 0
    if holes:
        RB.log.warning("%d hole(s) dropped: CartoScope ROIs are written with exterior rings only", holes)
    params = {"target_kb": args.target_kb, "tolerance_um": tol, "kb": round(kb, 2), "ladder": res["tried"],
              "catalog_id": cat_id, "zoom": zoom, "color_by": args.color_by, "digits": RB.PACK_DIGITS,
              "item_limit_kb": RB.ITEM_LIMIT_KB}
    inputs = {"rois": str(args.rois), "dataset": ds.name if ds is not None else None,
              "n_rois": len(items), "hole_features_skipped": n_holes_skipped}
    prov = tools.write_provenance(out, kind="pack", inputs=inputs, outputs=outputs, params=params,
                                  notes={"holes_dropped": holes})
    v0, v1 = int(table["vertices_before"].sum()), int(table["vertices_after"].sum())
    echo(f"{len(payloads)} payload(s), {kb:.0f} KB (target {args.target_kb:g}) at tolerance {tol:.1f} µm; "
         f"vertices {v0:,} -> {v1:,}")
    echo(f"{payload_path}  {out}.pack.tsv  {per}/")
    if prov:
        echo(str(prov))
    return {"n_payloads": len(payloads), "kb": round(kb, 2), "target_kb": args.target_kb, "tolerance_um": tol,
            "catalog_id": cat_id, "zoom": zoom, "vertices_before": v0, "vertices_after": v1,
            "holes_dropped": holes, "rows": res["rows"], "payload": str(payload_path), "per_roi": str(per),
            "outputs": outputs, "provenance": str(prov) if prov else None}
