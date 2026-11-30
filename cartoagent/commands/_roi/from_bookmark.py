"""`cartoagent roi from-bookmark`: the ROIs, layer colours and record of a saved CartoScope Bookmark, read headless.

Opt-in (cartoagent.bookmark): it needs CARTOAGENT_APPSYNC_ENDPOINT and CARTOAGENT_COGNITO_IDENTITY_POOL (or
~/.config/cartoagent/cartoscope.json); without them it exits 4 and names the browser route (cartoscope-roi-geojson
skill) as the fallback. Read only: it never saves, changes or deletes a Bookmark.

Outputs (-o PREFIX):
 - <out>.rois.geojson: the selected ROIs as one FeatureCollection, geometry exactly as CartoScope stored it,
   properties title, name (same value) and color;
 - <out>.<title>.geojson: one CartoScope ROI file per title (catalogId from the Bookmark), the copy punkst and
   pmpoint read (holes dropped, coordinates rounded to 1e-4 µm); ROIs that share a title go into one file;
 - <out>.bookmark.json: the Bookmark record without its personal fields (owner, ownerEmail, authorId,
   authorName);
 - <out>.<layer>.colors.tsv: `layer K name hex alias` for each factor layer of the saved view (pass it as
   --colors LAYER:TSV);
 - <out>.rois.provenance.json.

Any ROI asset without geometry (lost geometry: the stored asset schema moved) exits 5 and writes nothing.
"""

import hashlib
import json
import time

import pandas as pd
from shapely.geometry import shape
from shapely.ops import unary_union

from cartoagent import bookmark as B, roi as roimod, tools
from cartoagent.cli import add_output_args, echo, stripped
from cartoagent.errors import ToolFailure, UsageError, UserFixableError
from cartoagent.molecules import safe_name
from cartoagent.tsv import write_tsv


def register(sub):
    p = sub.add_parser(
        "from-bookmark", help="ROIs, layer colours and record of a saved CartoScope Bookmark (opt-in, read only)",
        description="Read a saved CartoScope Bookmark without a browser and write its ROIs: <out>.rois.geojson "
                    "(geometry as stored), one CartoScope ROI file per title (<out>.<title>.geojson), the record "
                    "without personal fields (<out>.bookmark.json) and the colours of each factor layer "
                    "(<out>.<layer>.colors.tsv). Opt-in: needs CARTOAGENT_APPSYNC_ENDPOINT and "
                    "CARTOAGENT_COGNITO_IDENTITY_POOL (or ~/.config/cartoagent/cartoscope.json); without them it "
                    "exits 4, and the browser route (cartoscope-roi-geojson skill) is the fallback. ROI assets without "
                    "geometry exit 5 and nothing is written. Bookmarks are never changed. For a Bookmark file use "
                    "`cartoagent bookmark read`.")
    p.add_argument("bookmark", metavar="BOOKMARK_ID|URL", type=stripped,
                   help="the Bookmark id, or the CartoScope link that carries it (…/dataset?bookmark=<id>)")
    sel = p.add_mutually_exclusive_group()
    sel.add_argument("--titles", type=stripped, default=None, metavar="T1,T2",
                     help="keep only these ROI titles (comma list); an unknown title exits 4")
    sel.add_argument("--title-prefix", type=stripped, default=None, metavar="P",
                     help="keep only ROIs whose title starts with P")
    add_output_args(p)
    p.set_defaults(func=run)


def _select(features, titles, prefix):
    if titles is not None:
        want = [t.strip() for t in titles.split(",") if t.strip()]
        if not want:
            raise UsageError("--titles needs at least one title")
        have = {f["properties"]["title"] for f in features}
        unknown = [t for t in want if t not in have]
        if unknown:
            avail = sorted(have)
            raise UserFixableError(f"ROI title(s) not in the Bookmark: {', '.join(unknown)} (it has "
                                   f"{len(avail)}: {', '.join(avail[:20])}{' …' if len(avail) > 20 else ''})")
        return [f for f in features if f["properties"]["title"] in set(want)]
    if prefix is not None:
        kept = [f for f in features if str(f["properties"]["title"]).startswith(prefix)]
        if not kept:
            raise UserFixableError(f"no ROI title of the Bookmark starts with {prefix!r}")
        return kept
    return features


def _dataset_uri(ds):
    """The Bookmark's Dataset as a Catalog folder URL (s3:// or https://), else the stored value."""
    uri = (ds or {}).get("uri")
    if not uri:
        return None
    from cartoagent.dataset import cartoscope_uri_to_url   # lazy: the Dataset layer is only needed here
    try:
        return cartoscope_uri_to_url(uri)
    except UserFixableError:
        return str(uri)


def _zoom(z):
    """The ROI asset's zoomLevel as an int, else None (the ROI file then gets the default)."""
    try:
        return int(z) if z is not None and not isinstance(z, bool) else None
    except (TypeError, ValueError):
        return None


def _file_names(titles):
    """{title: file-safe name}, unique (a clash after making names file-safe gets _2, _3, …)."""
    out, used = {}, set()
    for t in titles:
        base = safe_name(t)
        name, i = base, 1
        while name.lower() in used:
            i += 1
            name = f"{base}_{i}"
        used.add(name.lower())
        out[t] = name
    return out


def run(args):
    t0 = time.time()
    bid, host = B.parse_bookmark_ref(args.bookmark)
    cfg = B.load_config()
    source = B.config_source()
    book = B.get_bookmark(bid, cfg)
    fc, rep = B.convert_rois(book)
    if rep["lost"]:
        lost = ", ".join(str(t) for t in rep["lost_titles"][:10])
        raise ToolFailure(f"Bookmark {bid}: kept {rep['kept']}/{rep['roi_assets']} ROI asset(s); {rep['lost']} had no "
                          f"geometry ({lost}). The stored asset schema may have changed; nothing written. Use the "
                          "browser route (cartoscope-roi-geojson skill) for this Bookmark")
    if not fc["features"]:
        raise UserFixableError(f"Bookmark {bid} holds no ROIs; nothing written")
    feats = _select(fc["features"], args.titles, args.title_prefix)
    titles = list(dict.fromkeys(f["properties"]["title"] for f in feats))
    dups = {t: n for t, n in rep["duplicates"].items() if t in titles}
    warnings = []
    if dups:
        warnings.append(f"duplicate ROI title(s) {dups}: cartoagent merges ROIs that share a title into one region "
                        "(one file per title here); rename them in CartoScope to keep them apart")
    if rep["untitled"]:
        warnings.append(f"{len(rep['untitled'])} ROI(s) without a title named {', '.join(rep['untitled'][:5])}"
                        f"{' …' if len(rep['untitled']) > 5 else ''}")
    meta = book.get("dataset") or {}
    cat_id = str(meta.get("catalogId") or "")
    uri = _dataset_uri(meta)
    catalog = f"{uri.rstrip('/')}/{meta['yaml']}" if uri and meta.get("yaml") else None

    # Every per-title geometry is made tool-safe before anything is written, so a refusal writes nothing.
    rois = []
    for t in titles:
        parts = [f for f in feats if f["properties"]["title"] == t]
        geoms = []
        for f in parts:
            try:
                geoms.append(shape(f["geometry"]))
            except Exception as e:   # noqa: BLE001 - a malformed stored geometry is the user's to fix
                raise UserFixableError(f"ROI {t}: geometry not readable ({e}); nothing written") from e
        geom = geoms[0] if len(geoms) == 1 else unary_union(geoms)
        try:
            geom = roimod.tool_safe(geom, t)
        except UserFixableError as e:
            raise UserFixableError(f"{e}; nothing written") from e
        color = parts[0]["properties"].get("color") or roimod.DEFAULT_COLOR
        rois.append(roimod.Roi(t, geom, {"color": color}))
    colors = B.layer_colors(book)
    names = _file_names(titles)
    lnames = _file_names(list(colors))
    rows = [{"title": r.name, "color": r.color, "parts": len(roimod.polygons(r.geom)),
             "area": round(float(r.area), 2), "file": f"{args.out}.{names[r.name]}.geojson"} for r in rois]
    summary = B.bookmark_summary(book)
    result = {"bookmark": bid, "host": host, "title": book.get("title"), "dataset": uri, "catalog": catalog,
              "catalog_id": cat_id or None, "roi_assets": rep["roi_assets"], "n_rois": len(rois), "rois": rows,
              "layers": list(colors), "summary": summary, "warnings": warnings}
    for w in warnings:
        echo(f"warning: {w}")
    if tools.is_dry_run():
        echo(f"dry-run: would write {len(rois)} ROI file(s), {len(colors)} colour table(s) and the record at "
             f"{args.out}.*")
        return dict(result, dry_run=True, outputs=[])

    out = tools.ensure_parent(args.out)
    outputs = []
    sel = {"type": "FeatureCollection", "features": feats}
    p = f"{out}.rois.geojson"
    with open(p, "w") as fh:
        fh.write(json.dumps(sel, indent=1) + "\n")
    outputs.append(p)
    for r in rois:
        outputs.append(str(roimod.write_roi(f"{out}.{names[r.name]}.geojson", r.geom, r.name, r.color,
                                            catalog_id=cat_id, zoom=_zoom(rep["zoom"].get(r.name)),
                                            bookmark=bid)))
    text = json.dumps(B.sanitize(book), indent=1) + "\n"
    p = f"{out}.bookmark.json"
    with open(p, "w") as fh:
        fh.write(text)
    outputs.append(p)
    for layer, crow in colors.items():
        outputs.append(str(write_tsv(pd.DataFrame(crow, columns=["layer", "K", "name", "hex", "alias"]),
                                     f"{out}.{lnames[layer]}.colors.tsv")))
    inputs = {"bookmark": bid, "link": args.bookmark if host else None, "host": host, "dataset": uri,
              "catalog": catalog, "catalog_id": cat_id or None,
              "bookmark_updated": book.get("updatedAt"),
              "bookmark_json_sha256": hashlib.sha256(text.encode()).hexdigest(),
              "api": f"CartoScope AppSync getBookmark, guest read (configuration from {source}; values not recorded)"}
    params = {"titles": args.titles, "title_prefix": args.title_prefix, "elapsed_s": round(time.time() - t0, 2)}
    notes = {"roi_assets": rep["roi_assets"], "selected_features": len(feats), "rois_written": len(rois),
             "untitled": rep["untitled"], "duplicates": dups, "warnings": warnings}
    prov = tools.write_provenance(out, kind="rois", inputs=inputs, outputs=outputs, params=params, notes=notes)

    echo(f"Bookmark {bid}: {book.get('title') or '(untitled)'}; Dataset {uri or '?'}")
    echo(f"{len(feats)} of {rep['roi_assets']} ROI feature(s) kept -> {len(rois)} ROI file(s); "
         f"{len(colors)} layer colour table(s)")
    for r in rows:
        echo(f"{r['title']:<20} {r['color']:<9} parts {r['parts']:>3}  area {r['area']:>14,.0f} µm²")
    echo(f"{out}.rois.geojson  {out}.bookmark.json")
    for layer in colors:
        echo(f"use: --colors {layer}:{out}.{lnames[layer]}.colors.tsv")
    if prov:
        echo(str(prov))
    return dict(result, outputs=outputs, rois_geojson=f"{out}.rois.geojson", bookmark_json=f"{out}.bookmark.json",
                provenance=str(prov) if prov else None)
