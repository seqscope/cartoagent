"""`cartoagent figures review`: one local HTML page with the images of display items that wait to be accepted.

For the items of the notebook layout. A new item has no kept image until `figures accept`, so its results/ is
empty and the image to look at is in items/<name>/cache/rebuilt/; with several items those are several folders.
This command writes `<Runbook>/review/index.html` with, for each item: the newest rebuild, the kept image
and the difference image when there is one, the print size (mm and dpi), the caption (summary/claims.yaml, else
the caption file beside the image), the state in plain words (new, never accepted / differs from the kept
image / same as the kept image) and the exact `cartoagent figures accept ...` line. `--reference` images go to
the top of the page.

The page is for looking only: local, in review/ (copied with the Runbook folder, never tracked, committed,
promoted or uploaded), not one of the three pages of a Runbook. It shows a new image from a copy in
review/images/, so it does not need the cache. Nothing runs: the states are read from the files on the disk the way `figures
verify` compares them (library: cartoagent/item_review.py), and nothing in results/ or item.json is changed.
Accepting stays a separate step, done only on the user's word.

On a copy of the Runbook that came without its cache (`layout.copy_has_no_cache`) nothing is written: the
command says that the cache was not copied and to do this on the computer that ran the notebooks (exit 4), and
names the review page the copy came with, which still shows the images as they were.
"""

from cartoagent import item_review as R, tools
from cartoagent.cli import echo
from cartoagent.figure_commands import ExampleHelp
from cartoagent.notebook import layout

EPILOG = ("example:\n"
          "  cartoagent figures review --runbook NAME\n"
          "  cartoagent figures review --runbook NAME --items 01-overview,03-dotplot --reference published.png "
          "--open\n\n"
          "The page shows the images as they were when it was written: run the command again after a notebook "
          "ran. To make a new image first: cartoagent figures verify ITEM --runbook NAME. Accept an image "
          "(cartoagent figures accept ITEM --runbook NAME) only when the user said it is the one they mean. An "
          "item that makes several images has the others shown too when they are new or differ: accepting "
          "copies them all.")


def register(sub):
    from cartoagent.commands import figures as G
    p = sub.add_parser(
        "review", help="notebook layout: one local HTML page with every image that waits to be accepted (new "
                       "image, kept image, difference, print size, caption, the accept line)",
        description="Write <Runbook>/review/index.html: for each display item of the notebook layout the "
                    "newest rebuild (cache/rebuilt/), the kept image (results/) and the difference image when "
                    "they differ, the print size in mm and dpi, the caption, the state (new, never accepted / "
                    "differs from the kept image / same as the kept image) and the exact `cartoagent figures "
                    "accept` line. Show this page to the user when `figures add --item` or `figures verify` "
                    "says an image waits. Nothing runs and nothing in results/ or item.json changes; the images "
                    "are compared the way `figures verify` compares them. The page is local and lies in review/: "
                    "it is copied with the Runbook folder, but never committed, promoted or uploaded. Images "
                    "are linked by relative path and each new image is shown from a copy in review/images/, "
                    "so the page shows them while it stays in the Runbook folder, also on a copy that came "
                    "without the cache folder.",
        epilog=EPILOG, formatter_class=ExampleHelp)
    G._manifest_args(p)
    p.add_argument("--items", metavar="ID,...",
                   help="only these display items (comma-separated folder names under items/, with or without the "
                        "two-digit number; default: all)")
    p.add_argument("--reference", metavar="IMG", nargs="+", action="extend", default=[],
                   help="image files to show at the top of the page for comparison, e.g. a published figure "
                        "(PNG, JPEG, GIF, WebP or SVG are shown; any other file is linked). Each is copied into "
                        "review/reference/")
    p.add_argument("--open", action="store_true",
                   help="also open the page in the web browser of this computer")
    p.set_defaults(func=run)


def run(args):
    from cartoagent.commands import figures as G
    manifest, root = G._items_root(args)
    names = [n.strip() for n in (args.items or "").split(",") if n.strip()] or None
    if layout.copy_has_no_cache(root):
        # written here, the page would lose the new images the copy came with; it is left as it is
        page = root / R.REVIEW_PAGE
        raise layout.cache_not_copied(
            root, "figures review",
            why="the newest rebuild of each display item is in it, to compare with the kept image",
            more=(f"The review page that came with this copy shows the images as they were when it was written: "
                  f"{page}" if page.is_file() else None))
    if tools.is_dry_run():
        echo(f"would write {root / R.REVIEW_PAGE}")
        return {"page": str(root / R.REVIEW_PAGE), "items": names, "dry_run": True}
    res = R.write(root, names=names, references=args.reference)
    for r in res["items"]:
        echo(f"{r['name']}: {r['words']}"
             + (f" ({r['pixels_differ']} of {r['pixels_total']} pixels differ)" if r["state"] == "differs"
                and r.get("pixels_differ") is not None else "")
             + (f"; the rebuild is not current ({r['rebuild_problem']})" if r.get("rebuild_problem") else ""))
    echo(res["summary"])
    if res["waiting"]:
        echo(R.ACCEPT_RULE)
    # the Record of the page: which images it shows (inputs as a dict), beside it in review/
    shown = [f for r in res["items"] for f in (r["rebuilt"], r["kept"], r["difference"]) if f]
    prov = tools.write_provenance(
        str(root / R.REVIEW_PAGE)[:-len(".html")], kind="review",
        inputs={"files": [{"file": str(root / f)} for f in shown],
                "references": [{"file": r["source"]} for r in res["references"]]},
        outputs=[res["page"]], params={"items": [r["name"] for r in res["items"]],
                                       "states": {r["name"]: r["state"] for r in res["items"]}},
        notes=["a working page: local only, never committed, promoted or uploaded"], relative_to=root)
    echo(res["page"])
    opened = False
    if args.open:
        import webbrowser
        from pathlib import Path
        opened = bool(webbrowser.open(Path(res["page"]).as_uri()))
    return dict(res, manifest=str(manifest), record=str(prov) if prov else None, opened=opened)
