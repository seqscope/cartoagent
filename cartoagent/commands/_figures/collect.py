"""`cartoagent figures collect -o DIR [--flat]`: copies of the kept files of every display item in one folder.

For the items of the notebook layout: each item's results/ is copied to DIR/<item>/ (with --flat: into DIR
itself, each file with the item name in front), and DIR/items.tsv lists name, figure, state, out of date and the
files. Local only: nothing is uploaded. The items themselves are not changed.
"""

from cartoagent import item_notebook as N, tools
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError


def register(sub):
    from cartoagent.commands import figures as G
    p = sub.add_parser(
        "collect", help="notebook layout: copy every display item's results/ into one folder, with a table",
        description="Copy the kept files (results/) of every display item of the notebook layout into DIR/<item>/ "
                    "and write DIR/items.tsv (name, figure, state, out of date, files). Local only.")
    G._manifest_args(p)
    p.add_argument("--out", "-o", required=True, metavar="DIR", help="the folder to copy into")
    p.add_argument("--flat", action="store_true",
                   help="no folder per item: every file goes into DIR with the item name in front")
    p.set_defaults(func=run)


def run(args):
    from cartoagent.commands import figures as G
    manifest, root = G._items_root(args)
    items = N.list_items(root)
    if not items:
        raise UserFixableError(f"no display items of the notebook layout in {root / 'items'} (make one with "
                               "`cartoagent notebook new --item NAME`, then `cartoagent figures add --item NAME`)")
    if tools.is_dry_run():
        echo(f"would copy the results/ of {len(items)} item(s) into {args.out}")
        return {"out": args.out, "items": [i["name"] for i in items], "dry_run": True}
    res = N.collect(root, args.out, flat=args.flat)
    for r in res["items"]:
        echo(f"{r['name']}: {len(r['files'])} file(s), {r['status']}" + (", out of date" if r["out_of_date"] else ""))
    echo(f"wrote {res['out']}/items.tsv")
    return dict(res, manifest=str(manifest))
