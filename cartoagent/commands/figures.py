"""`cartoagent figures status|check|build|record|assemble|legends|label`: the figures of a Runbook from one manifest.

The manifest (`<Runbook>/figures.yaml`, every path in it relative to the Runbook) lists the figures by id, never by
number: main figures are numbered in manifest order, a supplementary figure (`kind: supp`, `of: <main id>`) takes
S + its main figure's number (S2a, S2b when one main figure has several), `draft: true` adds a star. Each figure
has its `parts` (the final files, stacked top to bottom on its page): `built` parts carry the command that makes
them and the `inputs` that decide when they are stale; `external` parts are files the owner supplied. `use:
scheme` keeps a rough scheme page on the page until the parts pass the checks and the owner approved them
(`approved`); `hold` stops rebuilds. Legends are Markdown files whose figure references are written {fig:ID} or
{fig:ID:B} and resolved to the current numbers. Outputs go to results/figures/ (build record, STATUS.md, the
assembled PDF, legends.md, proofs). Library: cartoagent/figures.py; the manifest keys: skill display-items,
reference/item-conventions.md.

Display items (`figures add | remove | rename | verify | refresh | items`): the images the user designates, each
with its own tracked folder <Runbook>/items/<name>/ (item.json, <name>.reproduce.md, rebuild.sh, inputs/,
scripts/) so that a person can rebuild it without an agent; listed under `items:` in the manifest. Library:
cartoagent/items.py; format: docs/reference/display-items-format.md.

In a Runbook in the notebook layout an item is made by its own notebook (items/<NN>-<name>/notebooks/): write the
notebook (`cartoagent notebook new --item NAME`), then `figures add --item NAME`. Its folder holds item.json
(format 2), rebuild.sh, notebooks/, scripts/, results/ (the kept image) and cache/ (cache/rebuilt/: the newest
rebuild). `figures verify` runs the notebook in a fresh session and compares; `figures accept` (in _figures/, only
on the user's word) makes the rebuild the kept image; `figures collect` (in _figures/) copies every item's results/
into one folder. The manifest's own outputs then go to summary/results/figures/. An Item folder of the earlier
layout keeps working as before. Library: cartoagent/item_notebook.py.
"""

import os
from pathlib import Path

from cartoagent import figures as F, item_notebook as N, items as I, tools
import logging

from cartoagent.cli import add_group, echo
from cartoagent.errors import AmbiguousError, UsageError, UserFixableError
from cartoagent.notebook import layout
from cartoagent.plugins import register_subcommands

log = logging.getLogger("cartoagent")


def _manifest_args(p):
    g = p.add_argument_group("manifest")
    g.add_argument("--manifest", metavar="FIGURES.yaml",
                   help="the figures manifest (a Runbook's figures.yaml, or its folder); paths in it are relative to "
                        "its folder")
    g.add_argument("--runbook", metavar="NAME",
                   help="use <Runbook>/figures.yaml of this Runbook (a name or a folder; default $CARTOAGENT_RUNBOOK)")


def register(subparsers):
    sub = add_group(subparsers, "figures",
                    help="a Runbook's figures from one manifest: numbering, builds, print checks, one assembled PDF, "
                         "legends",
                    description="Manage the figures of a Runbook from its manifest (figures.yaml): number them by "
                                "manifest order, run their build commands, check every part at print size (at most "
                                "180 x 243 mm, vector text >= 5 pt, images >= 300 dpi; measured with pypdf), "
                                "assemble one PDF page per figure and collect the legends with {fig:ID} references "
                                "resolved. Needs the optional pypdf (pip install 'cartoagent[figures]') for check "
                                "and assemble.")

    p = sub.add_parser("status", help="one row per figure: number, what the page shows, build freshness, print check",
                       description="Print one row per figure of the manifest, in manifest order: its number, what its "
                                   "page shows, whether its built parts are current (their recorded input and output "
                                   "hashes match) and the last print check. --write also saves the table as "
                                   "results/figures/STATUS.md.")
    _manifest_args(p)
    p.add_argument("--write", action="store_true", help="also write results/figures/STATUS.md")
    p.set_defaults(func=run_status)

    p = sub.add_parser("check", help="print-size checks of every part (exit 4 on any FAIL)",
                       description="Check each part at the size its page places it: within max_width_mm x "
                                   "max_height_mm (default 180 x 243 mm), editable vector text present and every "
                                   "span >= min_pt (default 5 pt), fonts Arial (a WARN, a FAIL with limits."
                                   "require_arial), every image >= min_dpi (default 300), and the declared "
                                   "raster_text_pt of text drawn into pixels. Figure waivers (text_waiver, dpi_waiver) "
                                   "lower a floor with the owner's note.")
    _manifest_args(p)
    p.add_argument("ids", nargs="*", metavar="ID", help="figure ids (default: all)")
    p.add_argument("--use", choices=("scheme", "parts"), default="parts",
                   help="check the final parts (default) or the rough scheme pages")
    p.set_defaults(func=run_check)

    p = sub.add_parser("build", help="run the build commands of built parts and record them",
                       description="Run each built part's build command(s) from the manifest's folder (one program and "
                                   "its arguments per command, no shell syntax; use `bash script.sh` for more) and "
                                   "record the hashes of its inputs and output. A figure on hold is skipped.")
    _manifest_args(p)
    p.add_argument("ids", nargs="*", metavar="ID", help="figure ids")
    p.add_argument("--stale", action="store_true", help="every figure whose built parts are stale or unrecorded")
    p.add_argument("--force", action="store_true", help="also rebuild figures on hold (only when the owner said so)")
    p.set_defaults(func=run_build)

    p = sub.add_parser("record", help="record already-built parts as current (no rebuild)",
                       description="Record the hashes of the inputs and output of each built part of the named "
                                   "figures as they are now, without running their build commands. Use it after you "
                                   "built the parts by hand; `figures status` then shows them as current.")
    _manifest_args(p)
    p.add_argument("ids", nargs="+", metavar="ID", help="figure ids")
    p.set_defaults(func=run_record)

    p = sub.add_parser("assemble", help="one PDF page per figure, in manifest order, with 'Figure N' headers",
                       description="Assemble every figure's page into one PDF (pypdf; the same bytes on every run): "
                                   "the parts stacked under the header, scaled down only when they do not fit (the "
                                   "check then warns). --proof writes one PNG per page from the parts' PNGs to look "
                                   "at.")
    _manifest_args(p)
    p.add_argument("--out", "-o", help="output PDF (default results/figures/figures.pdf in the manifest's folder)")
    p.add_argument("--scheme-all", action="store_true", help="every page from the rough scheme (for comparison)")
    p.add_argument("--proof", metavar="DIR", nargs="?", const="",
                   help="also write page_NN.png proofs here (default results/figures/proof/), built from each "
                        "part's PNG (for a PDF part: the PNG of the same name beside it)")
    p.add_argument("--proof-dpi", type=int, default=150, help="proof resolution (default 150)")
    p.set_defaults(func=run_assemble)

    p = sub.add_parser("legends", help="every legend in figure order, {fig:ID} references resolved",
                       description="Collect every figure's legend in figure order into one Markdown file, with "
                                   "{fig:ID} references resolved to the current numbers. A figure without `legend` "
                                   "uses each part's caption: its file name without .pdf/.png plus .caption.md, else "
                                   "the item prefix without the plot kind (overview.panel.pdf -> "
                                   "overview.panel.caption.md, else overview.caption.md).")
    _manifest_args(p)
    p.add_argument("--out", "-o", help="output Markdown (default results/figures/legends.md)")
    p.set_defaults(func=run_legends)

    _register_items(sub)

    p = sub.add_parser("label", help="the current label of a figure or panel, e.g. 'Fig. 3B', for scripts",
                       description="Print the current label of a figure, or of one of its panels, from the "
                                   "manifest's order (for example 'Fig. 3B'). Scripts and captions use it so that a "
                                   "renumbering never leaves a stale label.")
    _manifest_args(p)
    p.add_argument("id", metavar="ID", help="figure id, as in the manifest")
    p.add_argument("panel", nargs="?", default="", metavar="PANEL", help="panel letter(s), e.g. B")
    p.set_defaults(func=run_label)

    register_subcommands(sub, "cartoagent.commands._figures")      # accept, collect, compose


def _load(args):
    return F.load(F.manifest_path(getattr(args, "manifest", None), getattr(args, "runbook", None)))


def run_status(args):
    man = _load(args)
    rows = F.status_rows(man)
    table, doc = F.status_markdown(rows, man["_path"].name)
    echo(table)
    item_rows = I.status_rows(man["_root"], F.numbers(man))
    if item_rows:
        echo("")
        echo(_items_table(item_rows))
    out = None
    if args.write and not tools.is_dry_run():
        out = F.out_dir(man) / "STATUS.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(doc, encoding="utf-8")
        echo(str(out))
    return {"manifest": str(man["_path"]), "figures": rows, "items": item_rows,
            "status_md": str(out) if out else None}


def run_check(args):
    man = _load(args)
    nums = F.numbers(man)
    for fid in args.ids:
        F.figure(man, fid)
    out, fails = [], 0
    for f in man["figures"]:
        if args.ids and f["id"] not in args.ids:
            continue
        res = F.check_figure(man, f, args.use)
        echo(f"Fig {nums[f['id']]} ({f['id']}):" + ("" if res else " no parts"))
        parts = []
        for p, iss, met in res:
            name = p.get("file") or f"scheme p{p.get('page')}"
            echo(f"  {name}: " + ", ".join(f"{k} {v}" for k, v in met.items()))
            for lv, msg in iss:
                echo(f"    {lv}: {msg}")
                fails += lv == "FAIL"
            parts.append({"file": p.get("file"), "source": p.get("source", "built"), "metrics": met,
                          "issues": [{"level": lv, "message": msg} for lv, msg in iss]})
        out.append({"id": f["id"], "number": nums[f["id"]], "verdict": F.verdict(res) if res else "-",
                    "parts": parts})
    result = {"manifest": str(man["_path"]), "use": args.use, "figures": out, "fails": fails,
              "limits": man["limits"]}
    if fails:
        err = UserFixableError(f"{fails} print check(s) FAIL; fix them in the figure's own build (not by "
                               "shrinking it on the page)")
        err.result = result
        raise err
    return result


def run_build(args):
    if not args.ids and not args.stale:
        raise UserFixableError("give figure ids or --stale")
    man = _load(args)
    done = F.build(man, args.ids, stale_only=args.stale, force=args.force)
    for d in done:
        echo(f"{d['figure']}: {d['status']}" + (f" {d['file']}" if d.get("file") else ""))
    rec = F.record_path(man)
    return {"manifest": str(man["_path"]), "built": done, "record": str(rec), "dry_run": tools.is_dry_run()}


def run_record(args):
    man = _load(args)
    keys = F.record(man, args.ids)
    echo(f"recorded {len(keys)} part(s) in {F.record_path(man)}")
    return {"manifest": str(man["_path"]), "recorded": keys, "record": str(F.record_path(man))}


def run_assemble(args):
    man = _load(args)
    out = args.out or str(F.out_dir(man) / "figures.pdf")
    proof = None
    if args.proof is not None:
        proof = args.proof or str(F.out_dir(man) / "proof")
    if tools.is_dry_run():
        echo(f"dry-run: would write {out}")
        return {"pdf": out, "dry_run": True}
    res = F.assemble(man, out, scheme_all=args.scheme_all, proof_dir=proof, proof_dpi=args.proof_dpi)
    prefix = out[:-4] if out.lower().endswith(".pdf") else out
    prov = tools.write_provenance(prefix, kind="assemble", inputs={"manifest": str(man["_path"])},
                                  outputs=[res["pdf"]] + res["proofs"],
                                  params={"scheme_all": args.scheme_all, "page": man["page"],
                                          "font": F.font_record(F.mpl_family())},
                                  notes={"pages": res["pages"]})
    echo(f"wrote {res['pdf']} ({len(res['pages'])} pages)")
    for p in res["proofs"]:
        echo(p)
    return dict(res, provenance=str(prov) if prov else None)


def run_legends(args):
    man = _load(args)
    text = F.legends(man)
    out = args.out or str(F.out_dir(man) / "legends.md")
    if not tools.is_dry_run():
        from pathlib import Path
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
        echo(f"wrote {out}")
    return {"manifest": str(man["_path"]), "legends": out, "figures": len(man["figures"])}


def run_label(args):
    man = _load(args)
    label = F.fig_label(args.id, args.panel, man)
    echo(label)
    return {"id": args.id, "panel": args.panel, "label": label}


# ---------------------------------------------------------------- display items

_ITEMS_DESC = ("A display item is an image the user designates (a figure or a panel of one) that a person must be "
               "able to rebuild without an AI agent. Each has its folder <Runbook>/items/<name>/: the image as made "
               "(<name>.png, + .pdf/.svg), item.json (the complete record), <name>.reproduce.md (the note for "
               "people) and rebuild.sh (the same commands), inputs/ (the saved data piece when the item's data is "
               "under 20 MB, ROI outlines, Names, colour and group tables) and scripts/. The manifest's `items:` list "
               "names them. Format: docs/reference/display-items-format.md.")


def _register_items(sub):
    p = sub.add_parser("add", help="make an image a display item: trace it back to its data, copy what it needs "
                                   "into items/<name>/, write item.json, the note and rebuild.sh",
                       description=_ITEMS_DESC + " `add` follows the records (*.provenance.json) from the image back "
                                   "to the data (image <- panel <- maps <- ROIs <- data), copies the image, its "
                                   "caption and message, the hand-made inputs and the scripts, saves the data piece "
                                   "each map read (when all pieces together are under --max-data-mb), checks that "
                                   "every input is there with the checksum its record gives, and marks the item "
                                   "unchecked. It refuses, listing what is missing, when a step has no record (e.g. "
                                   "an image made by `python -c` or by hand). A custom step must be a saved script "
                                   "that calls cartoagent.record.write. In a Runbook in the notebook layout use "
                                   "--item NAME instead: the Item folder items/NAME/ and its notebook are already "
                                   "there (`cartoagent notebook new --item`); the notebook is run in a fresh "
                                   "session, and the item is kept when the run reproduces the image in its "
                                   "results/ with no pixel different. With no image in results/ yet, the item "
                                   "is written as unchecked and the command exits 3: the first image is taken "
                                   "with `figures accept NAME`, on the user's word.")
    _manifest_args(p)
    p.add_argument("image", metavar="IMAGE", nargs="?",
                   help="the image (its .png; a .pdf/.svg of the same name is kept too)")
    p.add_argument("--item", metavar="NAME",
                   help="notebook layout: make the Item folder items/NAME/ (written with `notebook new --item`) a "
                        "display item, instead of giving IMAGE")
    p.add_argument("--name", help="item name (default: from the image name, e.g. glom_05.panel.png -> "
                                  "glom_05-panel); letters, digits, '.', '-', '_'")
    p.add_argument("--figure", metavar="ID", help="the manifest figure this item belongs to (its current number "
                                                  "is shown beside the item)")
    p.add_argument("--max-data-mb", type=float, default=None, metavar="MB",
                   help=f"keep the data pieces in inputs/ when together they are at most MB (default "
                        f"{I.DATA_LIMIT_MB:g}); otherwise the rebuild reads the original data")
    p.set_defaults(func=run_add)

    p = sub.add_parser("remove", help="stop treating an image as a display item: delete its items/<name>/ folder",
                       description="Take the item off the manifest's list and delete its folder items/<name>/. In "
                                   "the notebook layout the whole Item folder goes: its notebook, the kept image in "
                                   "results/, item.json and rebuild.sh; make a copy first with `cartoagent notebook "
                                   "backup items/<name>`. In the earlier layout the folder holds copies (with "
                                   "item.json, the note and rebuild.sh), and the image and scripts where you made "
                                   "them stay. With --dry-run it says what would be deleted and deletes nothing.")
    _manifest_args(p)
    p.add_argument("name", metavar="NAME")
    p.set_defaults(func=run_remove)

    p = sub.add_parser("rename", help="rename a display item (its folder, files and list entry)",
                       description="Rename a display item and its entry in the manifest's list. Notebook layout: "
                                   "the Item folder, its notebook and run file when they are named after the item, "
                                   "item.json and rebuild.sh; the files in results/ keep their names, so the item "
                                   "stays as it was checked. Earlier layout: the folder, the files named after the "
                                   "item, item.json, the note and rebuild.sh.")
    _manifest_args(p)
    p.add_argument("old", metavar="OLD")
    p.add_argument("new", metavar="NEW")
    p.set_defaults(func=run_rename)

    p = sub.add_parser("verify", help="rebuild display items with the current code and compare with the originals",
                       description="Copy each item's folder to a scratch folder, run its rebuild.sh there with the "
                                   "cartoagent you have installed, and compare the rebuilt image with the image as "
                                   "made, pixel by pixel: identical -> verified; otherwise differs, with the number "
                                   "of pixels that differ and <name>.differences.png (original | rebuilt | "
                                   "difference) in the item folder (in review/ of the Runbook for an item of the notebook layout); a rebuild that stops -> failed. The result and "
                                   "its date go into item.json (status, checks) and the note. Warns, never blocks. "
                                   "An item of the notebook layout is checked by a clean run of its notebook: the "
                                   "new image goes to its cache/rebuilt/ and is compared with the kept image in "
                                   "results/, which is never changed (a difference image goes to review/ in the Runbook). When "
                                   "something the item needs must be made again first, nothing runs and the "
                                   "message names the notebooks to run (--from-source runs them first). For such "
                                   "items the command exits 4 when one is not verified and 3 when a step needs a "
                                   "decision; --recompute and --keep do not apply to them.")
    _manifest_args(p)
    p.add_argument("names", nargs="*", metavar="NAME", help="items (default: all)")
    p.add_argument("--from-source", action="store_true",
                   help="read the original data instead of the saved data pieces (also checks that the source has "
                        "not changed); notebook layout: first run the notebooks the item needs, clean")
    p.add_argument("--recompute", action="store_true",
                   help="also rerun the steps that made saved choices (ROI detection, colour matching, groups) and "
                        "say whether they come out the same; the rebuild still uses the saved choices")
    p.add_argument("--keep", metavar="DIR", help="rebuild in DIR and keep it (default: a temporary folder)")
    p.set_defaults(func=run_verify)

    p = sub.add_parser("refresh", help="write rebuild.sh again (earlier layout: also the note, from item.json)",
                       description="Notebook layout: write rebuild.sh again and read the item's image and kept "
                                   "files again from its notebook; the kept files themselves are not changed. "
                                   "Earlier layout: regenerate <name>.reproduce.md and rebuild.sh from item.json, "
                                   "e.g. after you edited a step's command or added a comment in item.json.")
    _manifest_args(p)
    p.add_argument("names", nargs="*", metavar="NAME", help="items (default: all)")
    p.set_defaults(func=run_refresh)

    p = sub.add_parser("items", help="one row per display item: figure number, state (verified / unchecked / "
                                     "differs / failed), last check",
                       description="List the display items of the Runbook with the current number of their figure, "
                                   "their state and the date of the last check. Items not verified are warned "
                                   "about.")
    _manifest_args(p)
    p.set_defaults(func=run_items)


def _items_root(args, near=None):
    """(manifest path, Runbook folder): --manifest / --runbook / $CARTOAGENT_RUNBOOK, else the Runbook `near`
    (an image path) lies in, else the Runbook the current folder lies in (e.g. an item folder)."""
    if getattr(args, "manifest", None) or getattr(args, "runbook", None) or os.environ.get("CARTOAGENT_RUNBOOK"):
        mp = F.manifest_path(getattr(args, "manifest", None), getattr(args, "runbook", None))
        return mp, mp.parent.resolve()
    for start in [near, Path.cwd()] if near else [Path.cwd()]:
        for d in [Path(start).resolve()] + list(Path(start).resolve().parents):
            if (d / "runbook.yaml").is_file():
                return d / F.MANIFEST_NAME, d
    raise UserFixableError("give --runbook NAME (or --manifest RUNBOOK/figures.yaml), or run it inside the Runbook")


def _numbers(manifest):
    try:
        return F.numbers(F.load(manifest)) if Path(manifest).is_file() else {}
    except UserFixableError:
        return {}


def _items_table(rows):
    late = any("out_of_date" in r for r in rows)          # a column only items of the notebook layout have
    lines = ["| item | figure | state | last check | image |" + (" out of date |" if late else ""),
             "|---|---|---|---|---|" + ("---|" if late else "")]
    for r in rows:
        fig = (f"Fig {r['number']} (`{r['figure']}`)" if r.get("number") else
               (f"`{r['figure']}`" if r.get("figure") else ""))
        st = r["status"] + (f" ({r['pixels_differ']} px)" if r["status"] == "differs" and r.get("pixels_differ")
                            is not None else "")
        lines.append(f"| {r['name']} | {fig} | {st} | {r.get('checked') or ''} | {r.get('image') or ''} |"
                     + ((f" {r.get('out_of_date_reason') or 'yes'} |" if r.get("out_of_date") else " |")
                        if late else ""))
    return "\n".join(lines)


def _add_notebook_item(args, manifest, root):
    """`figures add --item NAME`: see cartoagent.item_notebook.add_item."""
    if args.max_data_mb is not None:
        raise UserFixableError(N.MAX_DATA_LINE)
    if args.name:
        raise UsageError("--name goes with IMAGE; with --item the item is named after its folder")
    if tools.is_dry_run():
        folder = N.find_folder(root, args.item)
        echo(f"would run {N.notebook_of(folder).relative_to(root)} and make {folder.name} a display item")
        return {"name": folder.name, "folder": str(folder), "dry_run": True}
    res = N.add_item(root, args.item, figure=args.figure)
    lst = [i for i in F.manifest_items(manifest) if i.get("name") != res["name"]]
    lst.append({"name": res["name"], "image": res["image"], "figure": args.figure})
    F.write_manifest_items(manifest, lst)
    res["manifest"] = str(manifest)
    echo(f"display item {res['name']}: {res['folder']}")
    for w in res["warnings"]:
        echo(f"  warning: {w}")
    if res.get("ask"):
        from cartoagent import item_review, runbook as rbmod
        shown, review = root / res["rebuilt"], f"cartoagent figures review{rbmod.option(root)}"
        echo(f"  state: unchecked; there is no kept image yet. The rebuilt image: {res['rebuilt']}")
        err = AmbiguousError(
            f"{res['name']} has no kept image yet: {res['image']} is not there, so there is nothing to compare "
            f"the rebuilt image ({res['rebuilt']}) with. Show it to the user: the image file is {shown}; `{review}` "
            f"writes one local page ({item_review.REVIEW_PAGE} in the Runbook folder) with every image that "
            f"waits. When they say it is the image they mean, run the choice.", choices=res["choices"])
        res.update(image_to_show=str(shown), review=review)
        err.result = {k: v for k, v in res.items() if k != "ask"}
        raise err
    echo(f"  state: verified (0 of {res['pixels_total']} pixels differ from {res['image']})")
    return res


def _add_notebook_image(args, manifest, root):
    """`figures add IMAGE` in the notebook layout: see cartoagent.item_notebook.add_image."""
    if args.max_data_mb is not None:
        raise UserFixableError(N.MAX_DATA_LINE)
    res = N.add_image(root, args.image, name=args.name, figure=args.figure, dry_run=tools.is_dry_run())
    if res.get("dry_run"):
        echo(f"would make {res['name']} from {len(res['steps'])} recorded step(s): " + ", ".join(res["steps"]))
        return res
    lst = [i for i in F.manifest_items(manifest) if i.get("name") != res["name"]]
    lst.append({"name": res["name"], "image": res["image"], "figure": args.figure})
    F.write_manifest_items(manifest, lst)
    res["manifest"] = str(manifest)
    echo(f"display item {res['name']}: {res['folder']} (its notebook was written from "
         f"{len(res['written_from'])} recorded step(s))")
    for w in res["warnings"]:
        echo(f"  warning: {w}")
    echo(f"  state: verified (0 of {res['pixels_total']} pixels differ from {res['image']})")
    return res


def run_add(args):
    if bool(args.item) == bool(args.image):
        raise UsageError("give IMAGE, or --item NAME (notebook layout), not both")
    manifest, root = _items_root(args, near=args.image)
    if args.figure:
        man = F.load(manifest) if Path(manifest).is_file() else {"figures": []}
        ids = [f.get("id") for f in man.get("figures") or []]
        if args.figure not in ids:
            raise UserFixableError(f"--figure {args.figure}: no such figure in {manifest} (ids: "
                                   f"{', '.join(map(str, ids)) or 'none'})")
    if args.item:
        return _add_notebook_item(args, manifest, root)
    if layout.is_notebook_layout(root) and not N.has_old_items(root):
        return _add_notebook_image(args, manifest, root)
    item = I.add(root, args.image, name=args.name, figure=args.figure,
                 data_limit_mb=I.DATA_LIMIT_MB if args.max_data_mb is None else args.max_data_mb,
                 dry_run=tools.is_dry_run())
    if item.get("dry_run"):
        echo(f"would make {item['name']} from {len(item['steps'])} step(s): " + ", ".join(item["steps"]))
        return item
    lst = [i for i in F.manifest_items(manifest) if i.get("name") != item["name"]]
    lst.append({"name": item["name"], "image": item["source"]["image"], "figure": args.figure})
    F.write_manifest_items(manifest, lst)
    folder = Path(item["folder"])
    data = item.get("data") or {}
    echo(f"display item {item['name']}: {folder}")
    echo(f"  {len(item['steps'])} step(s), {len(item['inputs'])} input(s)"
         + (f", data saved ({data.get('total_mb')} MB)" if data.get("saved") else ", data read from the source"))
    for s in item["steps"]:
        echo(f"  {s['id']} {s['role']:<6} {s['what']}")
    qc = item.get("quick_check") or {}
    echo("  quick check: " + ("ok" if qc.get("ok") else "; ".join(qc.get("problems") or [])))
    echo(f"  state: unchecked (run `{I._cmd('verify', item)}`)")
    for g in item.get("good_to_know") or []:
        echo(f"  note: {g}")
    for w in item.get("size_warnings") or []:
        log.warning("%s", w)
    return {"name": item["name"], "folder": str(folder), "manifest": str(manifest), "status": item["status"],
            "steps": item["steps"], "inputs": item["inputs"], "data": data, "quick_check": qc,
            "good_to_know": item.get("good_to_know"), "size_warnings": item.get("size_warnings") or []}


def run_remove(args):
    manifest, root = _items_root(args)
    if tools.is_dry_run():
        folder = I.item_dir(root, I.check_name(args.name))
        if not folder.is_dir():
            raise UserFixableError(f"no display item '{args.name}' in {root / I.ITEMS_DIR}")
        whole = N.is_v2(folder)
        echo(f"dry-run: would delete {folder}"
             + (" with its notebook and the kept image in results/" if whole else
                " (the image and scripts where you made them stay)")
             + f" and take {args.name} off the list in {Path(manifest).name}; nothing is deleted")
        return {"name": args.name, "would_remove": str(folder), "notebook_layout": whole, "dry_run": True}
    res = I.remove(root, args.name)
    if Path(manifest).is_file():
        F.write_manifest_items(manifest, [i for i in F.manifest_items(manifest) if i.get("name") != args.name])
    echo(f"removed display item {args.name} ({res['removed']})"
         + (f"; the image stays at {res['image_kept']}" if res.get("image_kept") else ""))
    return dict(res, manifest=str(manifest))


def run_rename(args):
    manifest, root = _items_root(args)
    if tools.is_dry_run():
        folder = I.item_dir(root, I.check_name(args.old))
        if not folder.is_dir():
            raise UserFixableError(f"no display item '{args.old}' in {root / I.ITEMS_DIR}")
        dest = I.item_dir(root, I.check_name(args.new))
        if dest.exists():
            raise UserFixableError(f"display item '{args.new}' exists")
        echo(f"dry-run: would rename {args.old} -> {args.new}: {dest}; nothing is changed")
        return {"old": args.old, "new": args.new, "folder": str(dest), "dry_run": True}
    item = I.rename(root, args.old, args.new)
    if Path(manifest).is_file():
        lst = F.manifest_items(manifest)
        for i in lst:
            if i.get("name") == args.old:
                i["name"] = args.new
                pre = f"{I.ITEMS_DIR}/{args.old}/"         # notebook layout: the kept image is inside the folder
                if str(i.get("image") or "").startswith(pre):
                    i["image"] = f"{I.ITEMS_DIR}/{args.new}/" + i["image"][len(pre):]
        F.write_manifest_items(manifest, lst)
    echo(f"renamed {args.old} -> {args.new}: {item['folder']}")
    return {"old": args.old, "new": args.new, "folder": item["folder"], "manifest": str(manifest)}


def _names(root, names):
    return names or [i["name"] for i in I.list_items(root)]


def _review_hint(root, rows):
    """For the message of `figures verify`: when a new image differs or was never accepted, where to see it."""
    if not any(r.get("result") in ("differs", "unchecked") for r in rows):
        return ""
    from cartoagent import item_review, runbook as rbmod
    return (f" To show the user the new image(s) beside the kept one(s) on one local page "
            f"({item_review.REVIEW_PAGE} in the Runbook folder): cartoagent figures review{rbmod.option(root)}")


def run_verify(args):
    manifest, root = _items_root(args)
    names = _names(root, args.names)
    if not names:
        raise UserFixableError(f"no display items in {root / I.ITEMS_DIR} (add one with `cartoagent figures add`)")
    if names and all(N.is_v2(I.item_dir(root, I.check_name(n))) for n in names):
        if args.recompute:
            raise UserFixableError(N.RECOMPUTE_LINE)
        if args.keep:
            raise UserFixableError(N.KEEP_LINE)
    out, session, notebook_items = [], {}, set()
    for n in names:
        if tools.is_dry_run():
            out.append({"name": n, "dry_run": True})
            continue
        try:
            if N.is_v2(I.item_dir(root, I.check_name(n))):       # notebook layout
                notebook_items.add(n)
                res = N.verify(root, n, from_source=args.from_source, recompute=args.recompute, keep=args.keep,
                               session=session)
            else:
                res = I.verify(root, n, from_source=args.from_source, recompute=args.recompute,
                               keep=str(Path(args.keep) / "verify") if args.keep else None)
        except UserFixableError as e:      # one item that cannot be rebuilt does not stop the others
            echo(f"{n}: cannot be checked: {e}")
            log.warning("display item %s: cannot be checked: %s", n, e)
            row = {"name": n, "result": "failed", "message": str(e)}
            if n in notebook_items and isinstance(getattr(e, "result", None), dict) and "rerun" in e.result:
                row.update(result="not-run", rerun=e.result["rerun"], problems=e.result["problems"])
            out.append(row)
            continue
        line = f"{n}: {res['result']}"
        if res["result"] == "verified":
            line += f" (0 of {res.get('pixels_total')} pixels differ)"
            if res.get("same_as"):
                line += f"; the same as the check of {res['same_as']}, so item.json was left as it is"
        elif res["result"] == "differs":
            line += (f", {res['pixels_differ']} of {res['pixels_total']} pixels differ"
                     if res.get("pixels_differ") is not None else f", {res.get('message')}")
            side = Path(root) / N.difference_path(n, res["side_by_side"]) if n in notebook_items else \
                Path(res["folder"]) / res["side_by_side"]
            line += f"; side by side: {side}"
        elif res["result"] == "failed":
            line += f" ({res.get('message')}); " + " | ".join(res.get("log_tail") or [])[-400:]
        elif res["result"] in ("stopped", "unchecked", "kept-changed"):
            line += f" ({res.get('message')})"
        if res.get("out_of_date"):
            line += f"; out of date: {res.get('out_of_date_reason')}"
        if res.get("inputs_changed"):
            line += "; since it was added: " + ", ".join(res["inputs_changed"])
        if args.recompute and "choices_same" in res:
            if res["choices_same"] is None:
                failed = [e for e in res.get("recompute_results") or [] if not e.get("ok")]
                line += ("; saved choices could not all be made again (step " + ", ".join(e["step"] for e in failed)
                         + ": " + " ".join((failed[0].get("message") or [""])[-1:])[-300:] + ")")
            else:
                line += "; saved choices " + ("come out the same" if res["choices_same"] else "come out DIFFERENT")
        echo(line)
        if res["result"] != "verified":
            log.warning("display item %s: %s", n, res["result"])
        out.append({k: v for k, v in res.items() if k not in ("python", "tools")})
    result = {"manifest": str(manifest), "items": out}
    # items of the notebook layout: a step that needs a decision is passed on (exit 3); one not verified is exit 4
    mine = [r for r in out if r["name"] in notebook_items]
    stopped = next((r for r in mine if r.get("result") == "stopped"), None)
    bad = [r for r in mine if r.get("result") != "verified"]
    if stopped:
        err = AmbiguousError(f"{stopped['name']}: {stopped.get('message')}", choices=stopped.get("choices"))
    elif bad:
        err = UserFixableError(f"{len(bad)} display item(s) not verified: "
                               + "; ".join(f"{r['name']} ({r.get('result')})" for r in bad)
                               + ". This command changed nothing in results/."
                               + _review_hint(root, bad))
    else:
        return result
    err.result = result
    raise err


def run_refresh(args):
    manifest, root = _items_root(args)
    done = []
    for n in _names(root, args.names):
        if tools.is_dry_run():
            echo(f"dry-run: would write {I.item_dir(root, I.check_name(n)) / I.REBUILD_SH} again")
            continue
        it = I.refresh(root, n)
        echo(f"{n}: " + ("" if it.get("format_version") == 2 else f"{Path(it['folder']) / (n + '.reproduce.md')}, ")
             + f"{Path(it['folder']) / I.REBUILD_SH}")
        done.append(n)
    return {"manifest": str(manifest), "refreshed": done, "dry_run": tools.is_dry_run()}


def run_items(args):
    manifest, root = _items_root(args)
    rows = I.status_rows(root, _numbers(manifest))
    listed = {i.get("name") for i in F.manifest_items(manifest)}
    echo(_items_table(rows) if rows else f"no display items in {root / I.ITEMS_DIR}")
    warns = I.warnings(root)
    for r in rows:
        if r["name"] not in listed:
            warns.append(f"display item {r['name']}: not in the `items:` list of {Path(manifest).name}")
    for w in warns:
        log.warning("%s", w)
    return {"manifest": str(manifest), "items": rows, "warnings": warns}
