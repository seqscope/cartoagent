"""`cartoagent domains partition|tree|compose|subfloor`: tissue domains from a Catalog model's hexagons, with no local
fit (cartoagent.domains has the algorithm).

    cartoagent domains partition DATASET [-s S] -m MODEL [-r ROI] [--smooth N] [--min-hex N | --min-area-um2 A] \\
        [--alpha UM] [--link-factor F] [--cos-cut C] [--labels CLASS_LABELS.tsv] [--params FILE] -o PREFIX
    cartoagent domains tree PREFIX [--cut C] [--labels TSV] [--supergroups N | --group-cut C] -o DIR
    cartoagent domains compose PREFIX --tree DIR/tree.json (--expand DOM.X .. | --expand-all) [--base-cut C] \\
        [-r ROI] [--max-kb K] -o FRONTIER.geojson
    cartoagent domains subfloor PREFIX [--factors K,K] [--floor N] [--prep DIR] -o OUT

partition writes PREFIX.geojson (CartoScope ROIs: classes DOM.<LABEL>, domains DOM.<LABEL>/D###), .assignments.tsv.gz
(one row per hexagon), .classes.tsv, .metrics.json and .map.png. tree, compose and subfloor read those files only.
Values tuned on one dataset come from flags or a Parameter file (module `domains`); a missing one exits 4.
Nothing is uploaded: an upload of these ROIs goes through the CartoScope browser skills, with the user's consent.
"""

import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import domains as D, molecules as M, orient as orimod, params, roi as roimod, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_group, echo, stripped
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

MOD = "domains"
PUP = "the Xenium 5K mouse pup in the earlier analysis"
BOOKMARK_KB_LIMIT = 400.0   # PHYSICAL: DynamoDB's item limit that holds a CartoScope Bookmark (roi_build.py)


def register(subparsers):
    sub = add_group(subparsers, "domains",
                    help="tissue domains from a model's hexagons: partition, tree, compose, sub-floor sweep",
                    description="Partition a Sample into contiguous tissue domains from a Catalog model's hexagon "
                                "factor map (no local fit), browse the class tree, compose ROI sets at mixed "
                                "granularity, and list the domains the size floor dropped. Outputs are local "
                                "CartoScope ROI files; nothing is uploaded.")

    p = sub.add_parser(
        "partition", help="hexagon top factors -> smoothed domains -> UPGMA classes, as CartoScope ROIs",
        description="Partition the hexagons of one model into domains: top factor per hexagon, iterated "
                    "6-nearest-neighbour majority smoothing, connected components linked within --link-factor x the "
                    "pitch, a size floor, alpha-shape polygons, and UPGMA classes on the domains' mean posteriors "
                    "(sqrt, L2, cosine cut). Writes PREFIX.geojson (classes DOM.<LABEL> and domains "
                    "DOM.<LABEL>/D###, a CartoScope ROI file), PREFIX.assignments.tsv.gz, PREFIX.classes.tsv, "
                    "PREFIX.metrics.json and PREFIX.map.png. Class labels are DRAFT until the user approves them. "
                    "The metrics advise; they do not pick a run. Follow every partition with `domains subfloor`.")
    add_dataset_args(p, roi=True, positional=True)
    S.add_source_arg(p, "where to read the hexagons from: auto (a Run directory's <s>.<m>.results.tsv.gz when it "
                        "has one, else the hexagon PMTiles), pmtiles (the Catalog's PMTiles; reproduces the public "
                        "numbers), fic (only the run's results; exit 4 when they are missing). The choice made is "
                        "recorded in the provenance [auto]")
    p.add_argument("--smooth", type=int, default=None, metavar="N",
                   help=f"majority-vote rounds (tuned on one dataset: no default; 10 on {PUP}, chosen against "
                        "hand-drawn organ ROIs; or domains.smooth in --params)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--min-hex", type=int, default=None, metavar="N",
                   help=f"size floor: smallest domain in hexagons (no default; 200 on {PUP}, where pmtiles rows "
                        "counted about 20%% above distinct hexagons, so about 166 here; or domains.min_hex)")
    g.add_argument("--min-area-um2", type=float, default=None, metavar="A",
                   help="size floor as an area in µm²: the smallest hexagon count reaching it at the measured "
                        "pitch (or domains.min_area_um2)")
    p.add_argument("--alpha", type=float, default=None, metavar="UM",
                   help=f"alpha-shape radius in µm: triangles with a larger circumradius are left out of a domain's "
                        f"polygon (no default; 90 on {PUP}, inherited; or domains.alpha)")
    p.add_argument("--link-factor", type=float, default=None, metavar="F",
                   help=f"same-label hexagons closer than F x the pitch are one component (no default; 1.6 on {PUP}; "
                        "between 1 and sqrt(3) it links the six first-ring neighbours only; or domains.link_factor)")
    p.add_argument("--cos-cut", type=float, default=None, metavar="C",
                   help=f"UPGMA cut: domains merge into one class while their cosine similarity (sqrt mean "
                        f"posteriors) is >= C (no default; 0.90 on {PUP}, inherited from gene-profile classes and "
                        "never re-validated on posteriors; or domains.cos_cut)")
    p.add_argument("--labels", metavar="TSV",
                   help="class labels: class_token<TAB>label lines (C01<TAB>LIVER); two tokens with one label "
                        "merge. Labels stay DRAFT until the user approves them")
    p.add_argument("--catalog-id", default=None,
                   help="CartoScope catalogId written into the features (default: the Catalog id)")
    orimod.add_args(p)
    params.add_params_arg(p)
    p.add_argument("--out", "-o", required=True, help="output prefix (PREFIX.geojson, PREFIX.assignments.tsv.gz, ...)")
    p.set_defaults(func=run_partition)

    t = sub.add_parser(
        "tree", help="the UPGMA tree of a partition's domains: tree.json and a self-contained tree.html",
        description="Replay the partition's UPGMA as a full merge log, check that the cut reproduces every "
                    "domain's class (the anchor check: exit 4 when it does not), and write DIR/tree.json (merge log, "
                    "cut sweep, supergroups, domains; the input of `domains compose`) and DIR/tree.html (supergroup "
                    "/ class / domain overview with thumbnails, cohesion and factor tables, one file).")
    t.add_argument("prefix", metavar="PREFIX", type=stripped, help="the -o prefix of `domains partition`")
    t.add_argument("--cut", type=float, default=None,
                   help="the class level to anchor on (default: the partition's --cos-cut, from PREFIX.metrics.json)")
    t.add_argument("--labels", metavar="TSV",
                   help="class labels (class_token<TAB>label) as given to the partition (default: the partition's)")
    tg = t.add_mutually_exclusive_group()
    tg.add_argument("--supergroups", type=int, default=None, metavar="N",
                    help="aimed number of supergroups: the sweep cut below --cut whose group count is closest (a "
                         "display choice, no default; 12 on the mouse pup in the earlier analysis, set by the author; or "
                         "domains.tree_supergroups, or a2_tree.t0_target of a profile)")
    tg.add_argument("--group-cut", type=float, default=None, metavar="C", help="supergroup cut height, given directly")
    params.add_params_arg(t)
    t.add_argument("--out", "-o", required=True, help="output directory (tree.json, tree.html)")
    t.set_defaults(func=run_tree)

    c = sub.add_parser(
        "compose", help="a mixed-granularity ROI set from the tree: a base cut plus expanded groups",
        description="Cut the tree at one height and expand named groups into their classes and member domains, "
                    "reusing the partition's polygons. Titles: DOM.<LABEL> (one class), SUP.<A+B[+n]> (a group "
                    "above the class level, named from its two largest classes), DOM.<LABEL>.G<k> (a group below "
                    "it), DOM.<LABEL>/D### (a member domain). Writes one CartoScope ROI GeoJSON. Refuses a "
                    "frontier that loses any polygon part.")
    c.add_argument("prefix", metavar="PREFIX", type=stripped, help="the -o prefix of `domains partition`")
    c.add_argument("--tree", required=True, help="DIR/tree.json of `domains tree`")
    eg = c.add_mutually_exclusive_group()
    eg.add_argument("--expand", action="append", nargs="+", default=[], metavar="NAME",
                    help="groups or classes to expand (DOM.X, SUP.X or a bare label; case-insensitive; commas or "
                         "spaces between names; repeatable)")
    eg.add_argument("--expand-all", action="store_true", help="expand every group")
    c.add_argument("--base-cut", type=float, default=None,
                   help="the collapsed level (default: the tree's supergroup cut)")
    c.add_argument("--roi", "-r", action="append", default=[],
                   help="keep only expanded member domains that intersect this ROI (repeatable: their union)")
    c.add_argument("--max-kb", type=float, default=None, metavar="K",
                   help="simplify the polygons until the CartoScope upload payload fits K KB (for a Bookmark save "
                        "through the browser skills; must be < 400, DynamoDB's item limit; 300 leaves headroom). "
                        "Default: no simplification")
    c.add_argument("--out", "-o", required=True, help="output GeoJSON (FRONTIER.geojson)")
    c.set_defaults(func=run_compose)

    s = sub.add_parser(
        "subfloor", help="the domains under the size floor, ranked: candidates for a follow-up, not findings",
        description="List every component the partition's size floor dropped (domain 0 in the assignments): its "
                    "hexagons, molecules (when measured), dominant factor and share, and the mass of --factors. A "
                    "floor can drop whole instances of a small tissue; a factor whose unassigned mass sits in a few "
                    "sub-floor domains needs its own follow-up (ROI overlap, neighbourhood, marker counts). The "
                    "dominant factor names a candidate; it never certifies one. Writes OUT.subfloor_domains.tsv; "
                    "the dominant-factor census of the unassigned territory is in the result.")
    s.add_argument("prefix", metavar="PREFIX", type=stripped, help="the -o prefix of `domains partition`")
    s.add_argument("--factors", "-k", default="", help="factors to rank by (comma list of K)")
    s.add_argument("--floor", type=int, default=None,
                   help="the floor the partition used, for the report only (default: from PREFIX.metrics.json)")
    s.add_argument("--prep", metavar="DIR",
                   help="a `fit prep` directory whose hex.txt gives molecules per hexagon (joined to the nearest "
                        "partition hexagon); used when the assignments carry no molecule counts")
    s.add_argument("--top", type=int, default=10, help="sub-floor domains listed per factor (default 10)")
    s.add_argument("--out", "-o", required=True, help="output prefix (OUT.subfloor_domains.tsv)")
    s.set_defaults(func=run_subfloor)


# ======================================================================== partition

def _resolve_min_hex(P, args):
    """('hex', N) or ('area', A): flag > Parameter file; neither -> exit 4 naming domains.min_hex."""
    if args.min_hex is not None:
        return "hex", P.get(MOD, "min_hex", flag="--min-hex")
    if args.min_area_um2 is not None:
        return "area", P.get(MOD, "min_area_um2", flag="--min-area-um2")
    if P.has(MOD, "min_hex"):
        return "hex", P.get(MOD, "min_hex", flag="--min-hex")
    if P.has(MOD, "min_area_um2"):
        return "area", P.get(MOD, "min_area_um2", flag="--min-area-um2")
    return "hex", P.get(MOD, "min_hex", flag="--min-hex")      # raises ParamsRequired (exit 4)


def _region(paths_):
    rois = [r for p in paths_ for r in roimod.load_rois(p)]
    if not rois:
        return None
    return rois[0] if len(rois) == 1 else roimod.union(rois, name="region")


def run_partition(args):
    t0 = time.time()
    P = params.from_args(args)
    smooth = int(P.get(MOD, "smooth", flag="--smooth"))     # every tuned value first: exit 4 before any export
    floor_kind, floor_val = _resolve_min_hex(P, args)
    alpha = float(P.get(MOD, "alpha", flag="--alpha"))
    link = float(P.get(MOD, "link_factor", flag="--link-factor"))
    cos_cut = float(P.get(MOD, "cos_cut", flag="--cos-cut"))
    if smooth < 0 or alpha <= 0 or link <= 0 or float(floor_val) <= 0:
        raise UserFixableError("--smooth must be >= 0; --alpha, --link-factor and the size floor must be > 0")
    orient = orimod.Orient.from_args(args)
    from cartoagent.dataset import open_from_args
    from cartoagent import roi_build as RB
    ds = open_from_args(args)
    mid = ds.entry(args.model)["id"]
    labels = D.read_labels(args.labels)[0] if args.labels else None
    out = tools.ensure_parent(args.out)
    region = _region(args.roi)
    df = M.load_hexes(ds, rois=[region] if region is not None else None, model=mid, source=args.source)
    if tools.is_dry_run():
        echo("dry-run: would export the model's hexagons and partition them")
        return {"dry_run": True, "commands": tools.commands_run()}
    hex_source, hex_route = str(df.attrs.get("source")), df.attrs.get("route")
    df = df.reset_index(drop=True)
    xy, Pm, fids, lab0 = D.hex_arrays(df)
    if len(xy) <= D.KNN_K:
        raise UserFixableError(f"{len(xy)} hexagons: a partition needs more than {D.KNN_K}")
    ccol = D.count_column(df)
    res = D.lite_partition(xy, Pm, lab0, smooth=smooth, alpha=alpha, link_factor=link, cos_cut=cos_cut,
                           min_hex=int(floor_val) if floor_kind == "hex" else None,
                           min_area_um2=floor_val if floor_kind == "area" else None)
    nbr, pitch, min_hex, lab, comp, sizes = (res[k] for k in ("nbr", "pitch", "min_hex", "lab", "comp", "sizes"))
    dom, n_domains, met, merges, cls_of = (res[k] for k in ("dom", "n_domains", "metrics", "merges", "cls_of"))
    n_drop = int((dom < 0).sum())
    echo(f"GATE domains.min_hex={min_hex}"
         + (f" (from {floor_val:g} µm² at pitch {pitch:.3g} µm)" if floor_kind == "area" else "")
         + f": {n_drop:,} of {len(dom):,} hexagons in {int((sizes < min_hex).sum()):,} component(s) under it; "
           f"{n_domains} domains kept")
    names = ds.factor_names(mid)
    cat_id, zoom = RB.catalog_meta(ds, args.catalog_id)
    note = (f"{mid} top factor + {smooth}x 6-NN majority, components within {link:g} x pitch ({pitch:.3g} µm), "
            f"min {min_hex} hexagons, alpha {alpha:g} µm, UPGMA cos_cut {cos_cut:g}")
    rois = D.partition_rois(xy, Pm, fids, dom, cls_of, n_domains, alpha, labels, names, note,
                            extra_props={"catalogId": cat_id, "zoomLevel": zoom})
    fp = D.paths(out)
    D.write_geojson(fp["geojson"], rois)
    tok, _, _, _ = D.class_tokens(dom, cls_of, n_domains)
    final = {c: (labels or {}).get(t, t) for c, t in tok.items()}
    cls_label = np.array([final[int(cls_of[d])] if d >= 0 else "-" for d in dom], dtype=object)
    n_mol = df[ccol].to_numpy() if ccol else None
    D.write_assignments(fp["assignments"], xy, fids[lab0], fids[lab], dom, comp, cls_label, Pm, fids, n_mol)
    class_rows, hex_area = [], D.hex_area_um2(pitch)
    for r in rois:
        if r.props.get("level") != "class":
            continue
        tokn = r.props["class_token"]
        member_idx = [int(m[1:]) - 1 for m in r.props["member_domains"].split(",") if m]
        rows = np.isin(dom, member_idx)
        class_rows.append({"class": tokn, "raw_tokens": r.props["raw_tokens"], "label_status": r.props["label_status"],
                           "n_domains": r.props["n_domains"], "n_hex": r.props["n_hex"],
                           "area_um2": round(r.props["n_hex"] * hex_area, 1),
                           "outline_area_um2": round(float(r.geom.area), 1),
                           "cohesion": D.union_cohesion(n_domains, merges, member_idx),
                           "member_domains": r.props["member_domains"],
                           "top_factors": D.top_factors(Pm, rows, fids, names)})
    cols = ["class", "raw_tokens", "label_status", "n_domains", "n_hex", "area_um2", "outline_area_um2", "cohesion",
            "member_domains", "top_factors"]
    write_tsv(pd.DataFrame(class_rows, columns=cols), fp["classes"])
    map_png = D.render_partition(xy, dom, cls_of, fp["map"], labels=labels, orient=orient, pitch=pitch,
                                 title=f"{ds.name} {mid}: {len(class_rows)} classes, {n_domains} domains",
                                 colors={r.props["class_token"]: r.color for r in rois
                                         if r.props.get("level") == "class"})
    if map_png is None:
        echo("no kept domains: map skipped")
    status = "draft" if labels else "unlabelled"
    met.update(model=mid, dataset=ds.name, dataset_id=ds.id, sample=ds.sample, hex_pitch=round(pitch, 4),
               smooth=smooth, min_hex=min_hex, min_area_um2=float(floor_val) if floor_kind == "area" else None,
               alpha=alpha, link_factor=link, cos_cut=cos_cut, n_classes=len(class_rows),
               n_subfloor_components=int((sizes < min_hex).sum()), catalog_id=cat_id, zoom=zoom,
               labels=str(Path(args.labels).resolve()) if args.labels else None, label_status=status,
               orient=orient.name, region=[str(p) for p in args.roi] or None,
               hex_source=hex_source, n_mol_column=ccol, source_note=note,
               factor_names={str(k): v for k, v in names.items()},
               draft_names=bool(getattr(args, "draft_names", False)), gates=P.report())
    fp["metrics"].write_text(json.dumps(tools.json_safe(met), indent=2) + "\n")
    outputs = [str(fp[k]) for k in ("geojson", "assignments", "classes", "metrics")] + ([map_png] if map_png else [])
    prov = tools.write_provenance(out, kind="partition",
                                  inputs={"dataset": S.dataset_record(ds, hex_route),
                                          "route": hex_route, "sample": ds.sample, "model": mid,
                                          "hexagons": hex_source, "labels": args.labels,
                                          "region": [str(p) for p in args.roi] or None},
                                  outputs=outputs,
                                  params={k: met[k] for k in ("smooth", "min_hex", "min_area_um2", "alpha",
                                                              "link_factor", "cos_cut", "hex_pitch", "orient")}
                                  | {"gates": P.report(), "elapsed_s": round(time.time() - t0, 2)})
    echo(json.dumps({k: met[k] for k in ("n_hex", "n_domains", "coverage", "fragment_frac", "boundary_density",
                                         "median_domain_hex", "max_domain_hex", "hex_pitch")}, indent=1))
    echo(f"{len(class_rows)} classes (cut {cos_cut:g}), {n_domains} domains -> {fp['geojson']}"
         + ("; class labels are DRAFT until the user approves them" if labels else ""))
    echo(f"next: cartoagent domains subfloor {out} -o {out}  (the domains the floor dropped)")
    return {"dataset": ds.name, "sample": ds.sample, "model": mid, "metrics": {k: met[k] for k in (
                "n_hex", "n_labels_used", "n_domains", "coverage", "fragment_frac", "boundary_density",
                "median_domain_hex", "max_domain_hex", "hex_pitch", "n_classes", "n_subfloor_components")},
            "classes": class_rows, "label_status": status, "gates": P.report(),
            "outputs": {k: str(fp[k]) for k in ("geojson", "assignments", "classes", "metrics")} | {"map": map_png},
            "provenance": str(prov) if prov else None}


# ======================================================================== tree

def _supergroup_target(P, args):
    """--supergroups > domains.tree_supergroups > a2_tree.t0_target (a profile) > exit 4."""
    if args.supergroups is None and not P.has(MOD, "tree_supergroups") and P.has("a2_tree", "t0_target"):
        return int(P.get("a2_tree", "t0_target"))
    return int(P.get(MOD, "tree_supergroups", flag="--supergroups"))


def _load_partition(prefix):
    met = D.read_metrics(prefix)
    fp = D.paths(prefix)
    df, P, fids = D.read_assignments(fp["assignments"])
    return met, fp, df, P, fids


def run_tree(args):
    Pa = params.from_args(args)
    group_cut = args.group_cut
    target = None if group_cut is not None else _supergroup_target(Pa, args)
    met, fp, df, P, fids = _load_partition(args.prefix)
    cut = float(args.cut) if args.cut is not None else float(met["cos_cut"])
    lab_path = args.labels or met.get("labels")
    labels = D.read_labels(lab_path)[0] if lab_path else None
    dom_feats, _ = D.read_partition_features(fp["geojson"])
    xy = df[["x", "y"]].to_numpy(np.float64)
    dom0 = df["domain"].to_numpy(np.int64) - 1
    col = {int(f): i for i, f in enumerate(fids)}
    topk_col = np.array([col.get(int(k), 0) for k in df["topK"].to_numpy()], np.int64)
    tree = D.build_tree(xy, P, fids, topk_col, dom0, dom_feats, cut, labels, target, group_cut)
    echo(f"anchor OK: {len(dom_feats)} domains reproduce the partition's classes at cut {cut:g}")
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    names = met.get("factor_names") or {}
    doc = {k: v for k, v in tree.items() if k != "_"}
    doc["source"] = {"prefix": str(Path(args.prefix).resolve()), "geojson": str(fp["geojson"].resolve()),
                     "assignments": str(fp["assignments"].resolve()), "metrics": str(fp["metrics"].resolve()),
                     "labels": str(Path(lab_path).resolve()) if lab_path else None}
    doc["model"] = met.get("model")
    doc["supergroup_target"] = target
    jp = outdir / "tree.json"
    jp.write_text(json.dumps(tools.json_safe(doc)) + "\n")
    names_note = "(draft names applied)" if met.get("draft_names") else "(approved or Catalog names)"
    hp = outdir / "tree.html"
    hp.write_text(D.tree_html(tree, xy, P, fids, dom0, names, met.get("model", "model"), Path(args.prefix).name,
                              met.get("source_note", ""), met.get("orient", "raw"), names_note))
    w = tree["_"]
    straddles = sorted(k for k, v in w["straddle_of"].items() if v > 1)
    prov = tools.write_provenance(outdir / "tree", inputs={"prefix": args.prefix, "labels": lab_path},
                                  outputs=[str(jp), str(hp)],
                                  params={"cut": cut, "group_cut": tree["t0_cut"], "supergroups": target,
                                          "gates": Pa.report()})
    echo("sweep: " + ", ".join(f"{c:.2f}:{n}" for c, n in tree["sweep"]))
    echo(f"supergroup cut {tree['t0_cut']:g} -> {len(w['sup_list'])} supergroups; cut {cut:g} -> "
         f"{len(w['hex_of_label'])} classes; {tree['n_domains']} domains")
    echo(f"wrote {jp} and {hp}")
    return {"n_domains": tree["n_domains"], "cut": cut, "group_cut": tree["t0_cut"],
            "n_supergroups": len(w["sup_list"]), "n_classes": len(w["hex_of_label"]), "sweep": tree["sweep"],
            "supergroups": tree["supergroups"], "straddling_classes": straddles, "anchor": "ok",
            "gates": Pa.report(), "outputs": {"tree_json": str(jp), "tree_html": str(hp)},
            "provenance": str(prov) if prov else None}


# ======================================================================== compose

def run_compose(args):
    from cartoagent import colors as colmod, roi_build as RB
    from shapely.geometry import shape
    if args.max_kb is not None and not 0 < args.max_kb < BOOKMARK_KB_LIMIT:
        raise UserFixableError(f"--max-kb {args.max_kb:g}: must be above 0 and below DynamoDB's 400 KB item limit "
                               "(a payload at the limit fails at Bookmark save, as the item also holds the rest of "
                               "the session); 300 leaves headroom")
    met = D.read_metrics(args.prefix)
    fp = D.paths(args.prefix)
    tp = Path(args.tree)
    if not tp.exists():
        raise UserFixableError(f"{tp} not found: run `cartoagent domains tree {args.prefix} -o DIR` first")
    tree = json.loads(tp.read_text())
    dom_feats, cls_feats = D.read_partition_features(fp["geojson"])
    if int(tree["n_domains"]) != len(dom_feats):
        raise UserFixableError(f"{tp} has {tree['n_domains']} domains but {fp['geojson']} has {len(dom_feats)}: "
                               "the tree was built from another partition")
    region = _region(args.roi)
    expand = [w for grp in args.expand for w in grp]
    feats, titled, n_exp, notes, cut = D.compose_frontier(
        tree, dom_feats, cls_feats, args.base_cut, expand, args.expand_all,
        region.geom if region is not None else None, palette=colmod.palette(20))
    for n_ in notes:
        log.warning("%s", n_)
    built = D.frontier_geometry(feats)
    cat_id, zoom = met.get("catalog_id") or "", int(met.get("zoom") or roimod.DEFAULT_ZOOM)
    pack = None
    if args.max_kb is not None:
        items = [{"title": f["title"], "geom": g, "color": f["color"], "parts_in": len(roimod.polygons(g)),
                  "holes_in": 0, "vertices_in": RB._n_vertices(g)} for f, g, _ in built]
        pack = RB.simplify_to_budget(items, args.max_kb, cat_id, zoom)
        if pack["lost"]:
            detail = ", ".join(f"{t} ({k}/{n} parts)" for t, k, n in pack["lost"])
            raise UserFixableError(f"{len(pack['lost'])} ROI(s) lost polygon parts at tolerance "
                                   f"{pack['tolerance']:g} µm: {detail}. Nothing written (a lost part also shrinks "
                                   "the payload, so the size check cannot be trusted); expand fewer groups or use -r")
        if not pack["fit"]:
            raise UserFixableError(f"cannot fit {len(built)} ROIs under {args.max_kb:g} KB: {pack['kb']:.0f} KB at "
                                   f"the {pack['tolerance']:g} µm ceiling; expand fewer groups, narrow -r, or raise "
                                   "--max-kb (below 400)")
        simp = {p["title"]: shape(p["geometry"]["geometry"]) for p in pack["payloads"]}
        built = [(f, simp[f["title"]], n) for f, g, n in built]
    titles = [f["title"] for f, _, _ in built]
    dup = sorted({t for t in titles if titles.count(t) > 1})
    if dup:
        raise UserFixableError(f"duplicate ROI titles {dup}: CartoScope refuses them; nothing written")
    rois = [roimod.Roi(f["title"], g, {"color": f["color"], "level": f["level"], "parts": n, "catalogId": cat_id,
                                       "zoomLevel": zoom}) for f, g, n in built]
    out = Path(args.out)
    roimod.write_roi_collection(out, rois)
    rows = [{"title": r.name, "level": r.props["level"], "parts": r.props["parts"],
             "area_um2": round(float(r.geom.area), 1)} for r in rois]
    stem = str(out)[:-len(".geojson")] if str(out).endswith(".geojson") else str(out)
    prov = tools.write_provenance(stem, kind="compose",
                                  inputs={"prefix": args.prefix, "tree": str(tp), "region": args.roi or None},
                                  outputs=[str(out)],
                                  params={"base_cut": cut, "expand": expand, "expand_all": args.expand_all,
                                          "max_kb": args.max_kb,
                                          "tolerance_um": pack["tolerance"] if pack else None,
                                          "kb": round(pack["kb"], 1) if pack else None})
    echo(f"{len(rois)} ROIs ({len(titled)} groups at cut {cut:g}, {n_exp} expanded)"
         + (f", {pack['kb']:.0f} KB at tolerance {pack['tolerance']:g} µm" if pack else "") + f" -> {out}")
    return {"base_cut": cut, "n_groups": len(titled), "n_expanded": n_exp, "n_rois": len(rois), "rois": rows,
            "notes": notes, "kb": round(pack["kb"], 2) if pack else None,
            "tolerance_um": pack["tolerance"] if pack else None, "output": str(out),
            "provenance": str(prov) if prov else None}


# ======================================================================== subfloor

def run_subfloor(args):
    from cartoagent import roi_build as RB
    met, fp, df, P, fids = _load_partition(args.prefix)
    want = RB.parse_ks(args.factors) or []
    floor = int(args.floor) if args.floor is not None else met.get("min_hex")
    if "n_mol" in df.columns and pd.to_numeric(df["n_mol"], errors="coerce").notna().all():
        weights = pd.to_numeric(df["n_mol"]).to_numpy(np.float64)
        mol_source, joined = "hexagon count column of the export", None
    elif args.prep:
        weights, joined = D.prep_counts(args.prep, df["x"].to_numpy(float), df["y"].to_numpy(float),
                                        float(met["hex_pitch"]))
        mol_source = f"fit prep {args.prep} (hex.txt centres joined to the nearest partition hexagon)"
    else:
        weights, mol_source, joined = None, "not measured", None
    table, census, n_zero = D.subfloor_table(df, P, fids, want, weights)
    names = met.get("factor_names") or {}
    table.insert(4, "top_factor_name", [names.get(str(k), str(k)) for k in table["top_factor"]])
    out = tools.ensure_parent(args.out)
    tsv = Path(f"{out}.subfloor_domains.tsv")
    write_tsv(table, tsv)
    una = int((df["domain"] == 0).sum())
    n = len(df)
    unit = "molecules" if weights is not None else "hexagons"
    top_by = {}
    for k in want:
        colname = f"f{int(k)}_mass"
        tk = table.sort_values(colname, ascending=False, kind="stable").head(args.top)
        top_by[str(int(k))] = {"name": names.get(str(int(k)), str(int(k))),
                               "unassigned_mass": float(table[colname].sum()),
                               "domains": [{"component": int(r.component), "n_hex": int(r.n_hex),
                                            "mass": float(getattr(r, colname)), "top_factor": int(r.top_factor),
                                            "top_share": float(r.top_share)} for r in tk.itertuples(index=False)]}
    if n_zero:
        log.warning("%d sub-floor hexagon(s) carry no posterior mass (counted as factor %d with zero mass)",
                    n_zero, int(fids[0]))
    prov = tools.write_provenance(out, kind="subfloor", inputs={"prefix": args.prefix, "prep": args.prep},
                                  outputs=[str(tsv)],
                                  params={"factors": want, "floor": floor, "weight": unit, "n_mol": mol_source})
    echo(f"hexagons {n:,}; under the floor {una:,} ({una / max(n, 1):.3f}) in {len(table):,} sub-floor domains "
         f"(floor {floor} hexagons); mass in {unit}; n_mol: {mol_source}")
    echo(f"dominant factors across the unassigned territory ({unit}-weighted):")
    for c in census[:15]:
        echo(f"  {c['factor']:<5} {names.get(str(c['factor']), ''):<24} {c['mass']:>14,.0f}  ({c['share']:.3f})")
    for k, v in top_by.items():
        echo(f"top sub-floor domains by factor {k} {v['name']} mass (unassigned total {v['unassigned_mass']:,.0f}):")
        for r in v["domains"]:
            echo(f"  component {r['component']:>6}  {r['n_hex']:>5} hex  mass {r['mass']:>10,.1f}  dominant "
                 f"{r['top_factor']} ({r['top_share']:.2f})")
    echo("These are candidates for a follow-up (ROI overlap, neighbourhood, marker counts), not findings.")
    echo(f"wrote {tsv}")
    return {"n_hex": n, "n_unassigned": una, "unassigned_frac": round(una / max(n, 1), 4),
            "n_subfloor_domains": len(table), "floor": floor, "weight": unit, "n_mol": mol_source,
            "prep_molecules_joined": joined, "census": census[:15], "top_by_factor": top_by,
            "zero_mass_hexagons": n_zero, "output": str(tsv),
            "caveat": "a dominant factor names a candidate; it certifies nothing",
            "provenance": str(prov) if prov else None}
