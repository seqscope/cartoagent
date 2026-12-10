"""`cartoagent roi from-hex`: one ROI per label of a hexagon layer, outlined exactly on the hexagon lattice.

Labels: the top factor of each hexagon of a model (molecules.load_hexes on the Catalog's hexagon PMTiles; optional
--min-prob on its posterior and --factors to keep some factors only), or a label column of a table of hexagon
centres (--labels, columns x y and --label-col, µm in the Catalog frame; --sections-col fits the lattice per Tissue
section). Outlines: cartoagent.hexgrid.layer_outlines; every hexagon centre of a label lies inside its outline.

Region: the whole Sample, or -r / --bbox. A region is loaded padded by one hexagon pitch and then filtered by hexagon
centre (the padding dates from the pmpoint route, where a hexagon cut at the region's edge came back with a moved
centre; hexagons are now read once each, at their stored centre, and the padding changes nothing).

Holes: pmpoint and punkst do not take interior rings, so each ROI is written with its exterior rings only; in
<out>.rois.geojson every hole is also written as a separate feature with properties role: hole and parent: <title>
(for display; commands reading that file see them as ROIs too, so pass the per-label files to analyses).

Outputs: <out>.rois.geojson, <out>.<title>.geojson per label, <out>.labels.tsv (title label label_name hexagons
hexagons_kept pieces pieces_dropped holes area), <out>.rois.provenance.json.
"""

import time

import numpy as np
import pandas as pd

from cartoagent import hexgrid, molecules as M, roi as roimod, roi_build as RB, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.summaries import add_source_arg, dataset_record
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_header, read_tsv, write_tsv


def register(sub):
    p = sub.add_parser(
        "from-hex", help="one ROI per hexagon label (top factor, or a label table), outlined on the lattice",
        description="Outline every label of a hexagon layer exactly on the hexagon lattice and write one CartoScope "
                    "ROI per label: the top factor of the model's hexagons (Catalog hexagon PMTiles), or a label "
                    "column of a hexagon table (--labels). Whole Sample, or -r / --bbox (hexagons by centre). "
                    "Holes are dropped from the ROIs (pmpoint and punkst do not take them) and written as separate "
                    "'role: hole' features of <out>.rois.geojson for display. Outputs: <out>.rois.geojson, "
                    "<out>.<title>.geojson per label, <out>.labels.tsv.")
    add_dataset_args(p, roi=True, positional=True)
    add_output_args(p)
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm: only hexagons whose centre lies in this box")
    add_source_arg(p, "hexagon Route of the model's hexagons: auto (a Run directory's <s>.<m>.results.tsv.gz when it "
                      "has one, else the hexagon PMTiles), pmtiles (the Catalog route; reproduces the public "
                      "numbers), fic (the run's results only; exit 4 when unavailable). The Route taken is in the "
                      "provenance [auto]")
    p.add_argument("--factors", "-k", help="keep only these labels (comma list of K, or label values with --labels)")
    p.add_argument("--min-prob", type=float, default=None, metavar="P",
                   help="leave out hexagons whose top-factor posterior is below P (default: keep all)")
    p.add_argument("--labels", metavar="TSV",
                   help="table of hexagon centres (columns x, y in µm and --label-col) to outline instead of the "
                        "model's top factor; '-', 'NA' or empty means unlabelled")
    p.add_argument("--label-col", help="with --labels: the label column")
    p.add_argument("--sections-col", help="with --labels: a Tissue section id column; the lattice is fitted per "
                                          "section (sections may sit on lattices offset from each other)")
    p.add_argument("--simplify", type=float, default=0.0, metavar="PITCHES",
                   help="simplify every ring at this many hexagon pitches (Douglas-Peucker; 1 cuts vertices about "
                        "5-10x, edge hexagons may then fall either side; default 0: exact)")
    p.add_argument("--min-hex", type=int, default=1, metavar="N",
                   help="drop connected pieces of a label with fewer than N hexagons (default 1: keep all)")
    p.add_argument("--prefix", help="ROI title prefix: <prefix>_<label> (default: the model id, or --label-col)")
    p.add_argument("--color", default=None, help="ROI outline colour (default: the factor colours of the model, "
                                                  f"else {roimod.DEFAULT_COLOR})")
    p.add_argument("--catalog-id", default=None,
                   help="CartoScope catalogId written into the files (default: the Catalog id)")
    p.set_defaults(func=run)


def _region(rois, bbox):
    if rois and bbox is not None:
        raise UserFixableError("give the region as -r ROI or as --bbox, not both")
    if rois:
        return rois[0] if len(rois) == 1 else roimod.union(rois, name="region")
    if bbox is not None:
        return roimod.Roi("bbox", roimod.rect(*bbox))
    return None


def _from_labels(args, region):
    """(x, y, labels, names, sections, prefix) from a --labels table."""
    if not args.label_col:
        raise UserFixableError("--labels needs --label-col COL")
    hdr = read_header(args.labels)
    need = ["x", "y", args.label_col] + ([args.sections_col] if args.sections_col else [])
    miss = [c for c in need if c not in hdr]
    if miss:
        raise UserFixableError(f"{args.labels}: missing column(s) {', '.join(miss)} (columns: {', '.join(hdr)})")
    df = read_tsv(args.labels, dtype={args.label_col: str}, keep_default_na=False)
    if region is not None:
        df = df[roimod.contains_xy(region, df["x"].to_numpy(float), df["y"].to_numpy(float))].reset_index(drop=True)
    codes, names = RB.label_codes(df[args.label_col])
    if args.factors:
        keep = {t.strip() for t in str(args.factors).split(",") if t.strip()}
        drop = [c for c, t in names.items() if t not in keep]
        codes[np.isin(codes, drop)] = -1
    sec = df[args.sections_col].astype(str).to_numpy() if args.sections_col else None
    if sec is not None:
        _, sec = np.unique(sec, return_inverse=True)
    return (df["x"].to_numpy(float), df["y"].to_numpy(float), codes, names, sec, args.prefix or args.label_col,
            {"labels": str(args.labels), "label_col": args.label_col, "sections_col": args.sections_col,
             "n_hexagons": len(df)})


def _from_model(args, ds, region, bbox):
    """(x, y, labels, names, sections, prefix, inputs) from the model's hexagons (--source Route)."""
    mid = ds.entry(args.model)["id"]
    src = getattr(args, "source", "auto")
    if region is None:
        df = M.load_hexes(ds, model=mid, source=src)
        pitch = None
    else:
        first = M.load_hexes(ds, rois=[region], model=mid, source=src)        # its pitch sets the padding
        if tools.is_dry_run() or len(first) < 2:
            df, pitch = first, None
        else:
            pitch = hexgrid.sample_pitch(first[["x", "y"]].to_numpy(float))
            padded = roimod.buffer(region, pitch, name=f"{region.name}_pad")
            df = M.load_hexes(ds, rois=[padded], model=mid, source=src)
            att = dict(df.attrs)
            df = df[roimod.contains_xy(region, df["x"].to_numpy(float), df["y"].to_numpy(float))]
            df = df.reset_index(drop=True)
            df.attrs.update(att)
    if tools.is_dry_run():
        return None
    codes = df["topK"].to_numpy(np.int64).copy() if len(df) else np.zeros(0, np.int64)
    if args.min_prob is not None and len(df):
        codes[df["topP"].to_numpy(float) < args.min_prob] = -1
    ks = RB.parse_ks(args.factors)
    if ks is not None:
        codes[~np.isin(codes, ks)] = -1
    fnames = ds.factor_names(mid)
    names = {int(k): str(int(k)) for k in np.unique(codes) if k >= 0}
    return (df["x"].to_numpy(float), df["y"].to_numpy(float), codes, names, None, args.prefix or mid,
            {"model": mid, "hexagons": str(df.attrs.get("source")), "route": df.attrs.get("route"),
             "n_hexagons": len(df),
             "pad_pitch_um": pitch, "factor_names": {k: fnames.get(k, str(k)) for k in names}})


def _colors(ds, model, labels, default):
    """{label code: colour}: --color for all, else the model's factor colours, else the default ROI colour."""
    if default:
        return {k: default for k in labels}
    if model is None:
        return {k: roimod.DEFAULT_COLOR for k in labels}
    try:
        tab = ds.colors(model)
        cols = {int(k): str(h) for k, h in zip(tab["K"], tab["hex"])}
    except Exception as e:   # noqa: BLE001 - colours are cosmetic
        RB.log.debug("factor colours of %s unavailable: %s", model, e)
        cols = {}
    return {k: cols.get(int(k), roimod.DEFAULT_COLOR) for k in labels}


def run(args):
    t0 = time.time()
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    if (args.label_col or args.sections_col) and not args.labels:
        raise UserFixableError("--label-col and --sections-col need --labels TSV")
    if args.labels and args.min_prob is not None:
        raise UserFixableError("--min-prob applies to the model's top factor, not to --labels")
    if args.min_hex < 1:
        raise UserFixableError("--min-hex must be >= 1")
    if args.simplify < 0:
        raise UserFixableError("--simplify must be >= 0 pitches")
    bbox = roimod.parse_bbox(args.bbox)
    rois = [r for p in args.roi for r in roimod.load_rois(p)]
    region = _region(rois, bbox)
    got = _from_labels(args, region) if args.labels else _from_model(args, ds, region, bbox)
    if got is None:
        echo("dry-run: would export the model's hexagons and outline each label")
        return {"dry_run": True, "commands": tools.commands_run()}
    x, y, codes, names, sec, prefix, inputs = got
    if len(x) < 2:
        raise UserFixableError("fewer than 2 hexagons in the region: nothing to outline")
    if not (codes >= 0).any():
        raise UserFixableError("no hexagon carries a kept label (check --factors / --min-prob / the region)")
    pitch = hexgrid.sample_pitch(np.column_stack([x, y]))
    items = RB.hex_rois(x, y, codes, pitch, names=names, prefix=prefix, tol_pitch=args.simplify,
                        min_hex=args.min_hex, sections=sec)
    if not items:
        raise UserFixableError(f"every label has only pieces smaller than --min-hex {args.min_hex}")
    cat_id, zoom = RB.catalog_meta(ds, args.catalog_id)
    colors = _colors(ds, inputs.get("model"), [it["label"] for it in items], args.color)
    fnames = inputs.get("factor_names") or {}
    rois_out, outputs, rows = [], [], []
    n_holes = 0
    for it in items:
        props = {"color": colors[it["label"]], "label": it["label_name"], "hexagons": it["hexagons"],
                 "hexagons_kept": it["hexagons_kept"], "pieces": it["pieces"],
                 "simplified_pitch": it["simplified_pitch"], "pitch_um": round(it["pitch"], 4)}
        if it["label"] in fnames:
            props.update(K=int(it["label"]), factor_name=fnames[it["label"]])
        geom = roimod.tool_safe(it["geom"], it["title"])
        r = roimod.Roi(it["title"], geom, props)
        rois_out.append(r)
        for j, h in enumerate(it["holes"], 1):
            rois_out.append(roimod.Roi(f"{it['title']}.hole{j}", h, {"color": props["color"], "role": "hole",
                                                                     "parent": it["title"]}))
        n_holes += len(it["holes"])
        outputs.append(roimod.write_roi(f"{out}.{M.safe_name(it['title'])}.geojson", geom, it["title"],
                                        props["color"], cat_id, zoom,
                                        **{k: v for k, v in props.items() if k != "color"}))
        rows.append({"title": it["title"], "label": it["label_name"], "hexagons": it["hexagons"],
                     "hexagons_kept": it["hexagons_kept"], "pieces": it["pieces"],
                     "pieces_dropped": it["pieces_dropped"], "holes": len(it["holes"]),
                     "area": round(float(geom.area), 2)})
    if n_holes:
        RB.log.warning("%d hole(s) dropped from the ROIs (pmpoint and punkst do not take holes); written as "
                       "'role: hole' display features of %s.rois.geojson", n_holes, out)
    outputs.insert(0, roimod.write_roi_collection(f"{out}.rois.geojson", rois_out))
    outputs.append(write_tsv(pd.DataFrame(rows), f"{out}.labels.tsv"))
    outputs = [str(o) for o in outputs]
    params = {"pitch_um": pitch, "simplify_pitches": args.simplify, "min_hex": args.min_hex,
              "min_prob": args.min_prob, "factors": args.factors, "prefix": prefix, "catalog_id": cat_id,
              "zoom": zoom, "region": [str(p) for p in args.roi] or None, "bbox": bbox,
              "elapsed_s": round(time.time() - t0, 2)}
    inputs.update(dataset=dataset_record(ds, inputs.get("route")), sample=ds.sample)
    prov = tools.write_provenance(out, kind="rois", inputs=inputs, outputs=outputs, params=params,
                                  notes={"holes_dropped": n_holes})
    for r in rows:
        echo(f"{r['title']:<24} hexagons {r['hexagons']:>7,}  pieces {r['pieces']:>4}"
             + (f" (+{r['pieces_dropped']} dropped)" if r["pieces_dropped"] else "")
             + (f"  holes {r['holes']}" if r["holes"] else "") + f"  area {r['area']:>14,.0f} µm²")
    echo(f"{len(rows)} label ROI(s), pitch {pitch:.3g} µm: {out}.rois.geojson, {out}.labels.tsv")
    if prov:
        echo(str(prov))
    return {"dataset": ds.name, "sample": ds.sample, "pitch_um": pitch, "labels": rows, "holes_dropped": n_holes,
            "outputs": outputs, "rois_geojson": f"{out}.rois.geojson", "provenance": str(prov) if prov else None}
