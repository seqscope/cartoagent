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
"""

from cartoagent import figures as F, tools
from cartoagent.cli import add_group, echo
from cartoagent.errors import UserFixableError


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

    p = sub.add_parser("label", help="the current label of a figure or panel, e.g. 'Fig. 3B', for scripts",
                       description="Print the current label of a figure, or of one of its panels, from the "
                                   "manifest's order (for example 'Fig. 3B'). Scripts and captions use it so that a "
                                   "renumbering never leaves a stale label.")
    _manifest_args(p)
    p.add_argument("id", metavar="ID", help="figure id, as in the manifest")
    p.add_argument("panel", nargs="?", default="", metavar="PANEL", help="panel letter(s), e.g. B")
    p.set_defaults(func=run_label)


def _load(args):
    return F.load(F.manifest_path(getattr(args, "manifest", None), getattr(args, "runbook", None)))


def run_status(args):
    man = _load(args)
    rows = F.status_rows(man)
    table, doc = F.status_markdown(rows, man["_path"].name)
    echo(table)
    out = None
    if args.write and not tools.is_dry_run():
        out = F.out_dir(man) / "STATUS.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(doc, encoding="utf-8")
        echo(str(out))
    return {"manifest": str(man["_path"]), "figures": rows, "status_md": str(out) if out else None}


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
