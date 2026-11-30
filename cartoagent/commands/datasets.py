"""`cartoagent datasets`: search the CartoStore index (Datasets, Multi-sample datasets, Collections)."""

import argparse
import math

from cartoagent import cartostore
from cartoagent.cli import add_group, echo, stripped
from cartoagent.dataset import parse_cartoscope_link
from cartoagent.errors import UserFixableError

SEARCH_COLUMNS = ("id", "platform", "tissue", "disease", "organism", "parent")


def register(subparsers):
    sub = add_group(subparsers, "datasets", help="search the CartoStore index of Datasets and Collections",
                    description="Search the CartoStore index (metadb/datasets.parquet and collections.parquet, "
                                "cached for 24 h).")
    p = sub.add_parser("search", help="find Datasets by text and filters",
                       description="Datasets whose fields contain every word of TEXT and match every filter "
                                   "(case-insensitive substrings). A Sample of a Multi-sample dataset shows "
                                   "its parent.")
    p.add_argument("text", nargs="*", help="words to find in id, name, tissue, disease, platform, organism or "
                                           "description; a CartoScope gallery link (.../datasets?collections=NAME "
                                           "or ?platform=P) sets --collection and --platform instead")
    for f in cartostore.FILTERS:
        p.add_argument(f"--{f}", type=stripped, help=f"{f} contains this")
    p.add_argument("--collection", type=stripped, metavar="NAME|ID|LINK",
                   help="member of this Collection or Multi-sample dataset: its id, its display name (exact, case "
                        "and spacing ignored; a near-duplicate such as '(v0)' or several matches exit 3 with the "
                        "choices) or a CartoScope gallery link (its platform= also sets --platform)")
    p.add_argument("--multisample", action=argparse.BooleanOptionalAction, default=None,
                   help="only Samples of Multi-sample datasets (--no-multisample: only the others)")
    p.add_argument("--limit", type=int, default=20, help="at most this many rows (default 20; 0 = all)")
    _refresh_arg(p)
    p.set_defaults(func=run_search)

    p = sub.add_parser("show", help="one index row, its resolved Catalog URL and each model's hexagon file",
                       description="Show the index row of a Dataset, Multi-sample dataset or Collection id and "
                                   "the Catalog it resolves to; for a Dataset also each model's hexagon file with "
                                   "its Catalog key: 'hex', else 'hex_coarse' (older Catalogs: hexagons that do "
                                   "not overlap). A 'hex_fine' file (hexagons that overlap) is never used.")
    p.add_argument("id", type=stripped, help="CartoStore id, or a CartoScope dataset link (?uri=) or collection "
                                             "link (?collections=)")
    _refresh_arg(p)
    p.set_defaults(func=run_show)

    p = sub.add_parser("collections", help="list Collections and Multi-sample datasets",
                       description="List Collections (sets of independent Datasets) and Multi-sample datasets "
                                   "(Samples of one joint fit). Both are rows of the CartoStore "
                                   "collections.parquet; a Multi-sample dataset's row carries the URL of its "
                                   "multi-catalog.yaml.")
    p.add_argument("--multisample", action=argparse.BooleanOptionalAction, default=None,
                   help="only Multi-sample datasets (--no-multisample: only Collections of independent Datasets)")
    _refresh_arg(p)
    p.set_defaults(func=run_collections)


def _refresh_arg(p):
    p.add_argument("--refresh", action="store_true", help="download the index again even if the cache is fresh")


def _jsonable(v):
    """Index cell -> JSON value (numpy arrays and scalars, NaN, nested dicts)."""
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if hasattr(v, "tolist"):
        v = v.tolist()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def _rows(df):
    return [{k: _jsonable(v) for k, v in r.items()} for r in df.to_dict("records")]


def _table(rows, cols):
    if not rows:
        return
    w = {c: min(72, max(len(c), *(len(str(r.get(c) or "")) for r in rows))) for c in cols}
    echo("  ".join(f"{c:<{w[c]}}" for c in cols).rstrip())
    for r in rows:
        echo("  ".join(f"{str(r.get(c) or '-')[:w[c]]:<{w[c]}}" for c in cols).rstrip())


def _gallery(ref):
    """(collection, platform) of a CartoScope gallery link, or None when `ref` is not one."""
    link = parse_cartoscope_link(ref) if ref else None
    if link is None:
        return None
    if link["kind"] != "gallery":
        raise UserFixableError(f"{ref} is a CartoScope {link['kind']} link, not a gallery link "
                               "(.../datasets?collections=NAME or ?platform=P); open it with `cartoagent info`")
    return link.get("collection"), link.get("platform")


def run_search(args):
    if args.refresh:
        cartostore.datasets(refresh=True)
    text, collection, platform = list(args.text), args.collection, args.platform
    links = [t for t in text if _gallery(t) is not None]
    gal = [_gallery(t) for t in links] + ([_gallery(collection)] if _gallery(collection) else [])
    text = [t for t in text if t not in links]
    if gal:
        if len(gal) > 1:
            raise UserFixableError("give one CartoScope gallery link")
        collection = gal[0][0]
        platform = platform or gal[0][1]
    coll_id = cartostore.collection_id(collection) if collection else None
    df = cartostore.search(" ".join(text) or None, tissue=args.tissue, platform=platform,
                           organism=args.organism, disease=args.disease, collection=coll_id,
                           multisample=args.multisample)
    total = len(df)
    if args.limit:
        df = df.head(args.limit)
    rows = _rows(df)
    _table(rows, SEARCH_COLUMNS)
    where = (f" in {coll_id}" if coll_id else "") + (f" on platform '{platform}'" if platform else "")
    echo(f"{total} Dataset(s){where}" + (f"; showing {len(rows)} (--limit 0 for all)" if total > len(rows) else ""))
    return {"n_matches": total, "rows": rows, "collection": coll_id, "platform": platform}


def run_show(args):
    if args.refresh:
        cartostore.datasets(refresh=True)
    link = parse_cartoscope_link(args.id)
    if link is not None:   # a CartoScope link: the index row it names
        if link["kind"] == "uri":
            hit = cartostore.lookup_uri(link["url"])
            if hit is None:
                raise UserFixableError(f"{link['url']} is not in the CartoStore index (open it with `cartoagent info`)")
            args.id = str(hit[1]["id"])
        elif link["kind"] == "gallery" and link.get("collection"):
            args.id = cartostore.collection_id(link["collection"])
        else:
            raise UserFixableError(f"{args.id}: give a CartoScope dataset or collection link, or an id")
    hit = cartostore.lookup(args.id)
    if hit is None:
        close = cartostore.close_matches(args.id)
        raise UserFixableError(f"'{args.id}' is not in the CartoStore index"
                               + (f" (did you mean {', '.join(close)}?)" if close else ""))
    kind, row = hit
    row = {k: _jsonable(v) for k, v in row.items()}
    out = {"id": args.id, "kind": kind, "catalog": cartostore.catalog_url(args.id), "row": row}
    if kind == "dataset":
        out["parent"] = cartostore.parent_multisample(row)
    else:
        out["members"] = row.get("datasets") or []
    label = {"dataset": "Dataset", "multisample": "Multi-sample dataset", "collection": "Collection"}[kind]
    echo(f"{label}  {args.id}")
    echo(f"name      {row.get('name') or '-'}")
    if kind == "dataset":
        echo(f"platform  {row.get('platform') or '-'}   tissue {row.get('tissue') or '-'}   "
             f"disease {row.get('disease') or '-'}   organism {row.get('organism') or '-'}")
        n = row.get("N") or {}
        echo(f"size      {n.get('n_genes', '?')} genes, {int(float(n.get('n_count') or 0)):,} molecules")
        if out["parent"]:
            echo(f"sample    '{out['parent']['sample']}' of Multi-sample dataset {out['parent']['id']}")
    else:
        echo(f"members   {', '.join(out['members']) or '-'}")
    if row.get("description"):
        echo(f"about     {row['description']}")
    echo(f"catalog   {out['catalog'] or '- (a Collection has no Catalog; open one of its members)'}")
    if kind == "dataset" and out["catalog"]:
        out["models"] = _hexagon_files(out["catalog"])
    return out


def _hexagon_files(url):
    """[{id, hexagons, hexagons_not_used}] of a Dataset's Catalog, printed as a table: each model's hexagon file with
    its Catalog key ('hex', else 'hex_coarse'; never 'hex_fine': cartoagent-lite's rule, ADR 0022). A Catalog that
    cannot be read gives one line and None."""
    from cartoagent import lite
    from cartoagent.dataset import _factor_list, canonical_model_id, load_yaml
    L = lite.load("datasets", needs=("hexagon_info", "hexagon_cell"))
    try:
        cat = load_yaml(url)
    except (UserFixableError, OSError) as e:
        echo(f"models    - (the Catalog could not be read: {e})")
        return None
    rows, seen = [], set()
    for f in _factor_list(cat if isinstance(cat, dict) else {}):
        mid = canonical_model_id(f.get("id") or f.get("model_id"))
        if mid and mid not in seen:
            seen.add(mid)
            rows.append({"id": mid, **L.hexagon_info(f, mid)})
    if rows:
        echo("")
        _table([{"model": r["id"], "hexagons": L.hexagon_cell(r)} for r in rows], ("model", "hexagons"))
    return rows


def run_collections(args):
    df = cartostore.collections(refresh=args.refresh)
    if args.multisample is not None:
        df = df[(df["multisample"] != "") == args.multisample]
    rows = _rows(df)
    for r in rows:
        r["kind"] = "multisample" if r.get("multisample") else "collection"
    _table(rows, ("id", "kind", "N_datasets", "platform", "tissue", "name"))
    n_multi = sum(r["kind"] == "multisample" for r in rows)
    echo(f"{len(rows) - n_multi} Collection(s), {n_multi} Multi-sample dataset(s)")
    return {"rows": rows}
