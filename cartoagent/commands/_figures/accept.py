"""`cartoagent figures accept NAME`: the newest rebuild of a display item becomes its kept image.

Only on the user's word. For an item of the notebook layout (items/<NN>-<name>/ with its own notebook): the
files the last clean run of the notebook wrote to cache/rebuilt/ are copied over results/, and item.json gets the
new image, its other files, what it was made from, the Record of the step that wrote it, one more `accepted`
entry (by: user) and the state `verified`. It is also how the first image of a new item enters results/ (after
`figures add --item NAME` stopped with exit 3).

Refused (exit 4) unless the rebuild in cache/rebuilt/ came from a clean run of the notebook as it is now and from
the inputs as they are now; the message says `rebuild first: cartoagent figures verify NAME`. On a copy of the
Runbook that came without its cache (`layout.copy_has_no_cache`) the rebuild is not there: the message says that
the cache was not copied and to accept on the computer that ran the notebooks (exit 4).
"""

from cartoagent import figures as F, item_notebook as N, items as I, tools
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout


def register(sub):
    from cartoagent.commands import figures as G
    p = sub.add_parser(
        "accept", help="notebook layout: make the newest rebuild of a display item its kept image (only on the "
                       "user's word)",
        description="Copy the files of the item's newest rebuild (cache/rebuilt/) over its results/ and record "
                    "them in item.json as the kept image (state verified, one more `accepted` entry). Run it only "
                    "when the user said the rebuilt image is the one they mean. Refused unless the rebuild came "
                    "from a clean run of the item notebook as it is now and from the inputs as they are now: "
                    "rebuild first with `cartoagent figures verify NAME`. For items of the notebook layout.")
    G._manifest_args(p)
    p.add_argument("name", metavar="NAME", help="the display item (the name of its folder under items/)")
    p.set_defaults(func=run)


def run(args):
    from cartoagent.commands import figures as G
    manifest, root = G._items_root(args)
    name = I.check_name(args.name)
    folder = I.item_dir(root, name)
    if not N.is_v2(folder):
        raise UserFixableError(
            f"figures accept is for a display item of the notebook layout; {I.ITEMS_DIR}/{name} "
            + ("is an Item folder of the earlier layout (its image is taken with `figures add IMAGE`)"
               if (folder / I.ITEM_JSON).is_file() else
               f"is not a display item yet (cartoagent figures add --item {name})"))
    if layout.copy_has_no_cache(root):
        raise layout.cache_not_copied(
            root, f"figures accept {name}",
            why="the image to accept is the newest rebuild, which is kept there until it is accepted")
    if tools.is_dry_run():
        echo(f"would copy {I.ITEMS_DIR}/{name}/{N.REBUILT}/ over {I.ITEMS_DIR}/{name}/{N.RESULTS}/")
        return {"name": name, "dry_run": True}
    res = N.accept(root, name)
    lst = F.manifest_items(manifest)
    entry = next((i for i in lst if i.get("name") == name), None)
    if entry is None or entry.get("image") != res["image"]:
        if entry is None:
            lst.append({"name": name, "image": res["image"], "figure": None})
        else:
            entry["image"] = res["image"]
        F.write_manifest_items(manifest, lst)
    echo(f"accepted {name}: {res['image']} is now the kept image"
         + ("" if res["changed"] else " (the same pixels as before)"))
    for f in res["copied"]:
        echo(f"  {f}")
    return dict(res, manifest=str(manifest))
