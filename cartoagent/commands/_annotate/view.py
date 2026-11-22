"""`cartoagent annotate view build STORE -o VIEW_DIR` and `cartoagent annotate view serve VIEW_DIR`.

build writes one self-contained local review page of a Layer's labels (cartoagent.annotate.view): a queue ordered
by doubt and one card per label (the verdict, the annotator's and the Verifier's sentences quoted, gene tables with
lift-only genes flagged, neighbours as links, maps, CartoScope links, local probes) with accept / rename / flag
decisions kept as notes. serve opens it on 127.0.0.1 only and saves the notes into VIEW_DIR/notes.json, which
`cartoagent names merge STORE --labels VIEW_DIR/notes.json --pass N` turns into a pass. With --regions the page also
shows the regions of `domains partition` and `tissue-domains run` outputs (map, region evidence, label history,
lights, compare and alluvial views); `handoff` queues one region's outline as a local GeoJSON for `cartoscope stage`
(what the page's button does) and `handoff-done` records the Bookmark saved for it. Nothing is uploaded.
"""

import time
from pathlib import Path

from cartoagent import cli, tools
from cartoagent.annotate import view as VW
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError


def cmd_build(args):
    t0 = time.time()
    if tools.is_dry_run():
        echo(f"dry run: would build {Path(args.out) / VW.PAGE_NAME} from {args.store}"
             + (f", {args.evidence}" if args.evidence else "") + (f", {args.verdicts}" if args.verdicts else "")
             + "; nothing written")
        return {"dry_run": True, "store": args.store, "out": args.out}
    res = VW.build(args.store, args.out, evidence=args.evidence, verdicts=args.verdicts, probes=args.probes,
                   maps=args.maps, cartoscope=args.cartoscope_url, max_embed_mb=args.max_embed_mb,
                   regions=args.regions, packets=args.packets, allu_order=args.allu_order)
    nxt = (f"open the page with `cartoagent annotate view serve {args.out}` (notes then save into "
           f"{Path(args.out) / VW.NOTES_NAME}); afterwards `cartoagent names merge {args.store} --labels "
           f"{Path(args.out) / VW.NOTES_NAME} --pass N` records the noted names as a pass (still DRAFT in the Names "
           "table until the user approves them)")
    prov = tools.write_provenance(
        str(Path(args.out) / "annotate"), kind=None, inputs=res["inputs"], outputs=res["outputs"],
        params={"max_embed_mb": args.max_embed_mb, "cartoscope_url": args.cartoscope_url, "regions": args.regions,
                "elapsed_s": round(time.time() - t0, 2)},
        notes={"labels": res["labels"], "tiers": res["tiers"], "verified": res["verified"], "maps": res["maps"],
               "probes": res["probes"], "name": res["name"], "build": res["build"], "next": nxt,
               **({"regions": res["regions"], "region_layers": res["region_layers"],
                   "fine_domains": res["fine_domains"], "store_registered": res["store_registered"],
                   "factor_genes": res["factor_genes"]} if "regions" in res else {})})
    t = res["tiers"]
    echo(f"{res['labels']} labels ({res['verified']} verified); queue tiers " + ", ".join(f"{k}: {v}" for k, v in
                                                                                           t.items())
         + f"; maps {res['maps']['embedded']} embedded, {res['maps']['linked']} linked; probes {res['probes']}"
         + ("; notes.json loaded" if res["notes_loaded"] else ""))
    if "regions" in res:
        echo("regions: " + ", ".join(f"{k} {v}" for k, v in res["regions"].items())
             + f"; {res['fine_domains']} fine domains; factor genes: {res['factor_genes']}"
             + ("; region and domain ids recorded in the Labels store" if res["store_registered"] else ""))
        for r in res["region_layers"]:
            echo(f"  layer {r['layer']} ({r['kind']}): region genes {r['genes']}")
    for o in res["outputs"] + ([str(prov)] if prov else []):
        echo(f"  {o}")
    echo(f"next: {nxt}")
    res["provenance"] = str(prov) if prov else None
    res["next"] = nxt
    return res


def cmd_serve(args):
    srv = VW.serve(args.view_dir, port=args.port, host=args.host, log_fn=echo)
    host, port = srv.server_address[0], srv.server_address[1]
    shown = f"[{host}]" if ":" in str(host) else host
    url = f"http://{shown}:{port}/{VW.PAGE_NAME}"
    echo(f"serving {Path(args.view_dir).resolve()} on {url} (loopback only; notes save into "
         f"{Path(args.view_dir).resolve() / VW.NOTES_NAME}); Ctrl-C stops")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return {"url": url, "view_dir": str(Path(args.view_dir).resolve()), "notes": str(Path(args.view_dir).resolve()
                                                                                     / VW.NOTES_NAME)}


def cmd_handoff(args):
    if tools.is_dry_run():
        echo(f"dry run: would write {Path(args.view_dir) / VW.HANDOFF_DIR}/{args.layer}.{args.region}.geojson and "
             f"queue it in {Path(args.view_dir) / VW.HANDOFF_NAME}; nothing written")
        return {"dry_run": True}
    e = VW.handoff(args.view_dir, args.layer, args.region)
    echo(f"{e['id']}: {e['status']} ({e['bytes']:,} bytes, {e['hexagons']:,} hexagons) -> "
         f"{Path(args.view_dir) / e['file']}")
    if e["status"] == "too_big":
        echo(f"  over {VW.HANDOFF_MAX_BYTES:,} bytes, one CartoScope Bookmark item: split the region or simplify it")
    echo("next: `cartoagent cartoscope stage --dataset <ds> --roi <file>` prepares the upload; uploading and saving a "
         "Bookmark follow the browser consent rules (each Bookmark save approved on its own, always Unlisted)")
    return e


def cmd_handoff_done(args):
    if tools.is_dry_run():
        echo(f"dry run: would record {args.bookmark} for {args.id}; nothing written")
        return {"dry_run": True}
    e = VW.handoff_done(args.view_dir, args.id, args.bookmark)
    echo(f"{e['id']}: done, Bookmark {e['bookmark']} (record it in the Runbook, in a note of the notebook that uses it)")
    return e


def _mb(v):
    try:
        x = float(v)
    except ValueError:
        raise UserFixableError(f"--max-embed-mb {v!r}: a number of megabytes") from None
    return x


def register(sub):
    g = cli.add_group(
        sub, "view", help="a local review page of a Layer's labels (queue by doubt, cards, probes, notes; "
                          "region mode with --regions) and a hand-off queue for `cartoscope stage`",
        description="build writes one self-contained local HTML page from the outputs of the annotation loop "
                    "(the Labels store, `annotate evidence` and `annotate verify`), with local maps and probes; "
                    "with --regions (region mode) it also maps the regions of `domains partition` and "
                    "`tissue-domains run` outputs with their evidence. serve opens it on 127.0.0.1 and saves a "
                    "person's decisions into VIEW_DIR/notes.json. handoff queues one region's outline as a local "
                    "GeoJSON for `cartoscope stage` (VIEW_DIR/handoff.json) and handoff-done records the Bookmark "
                    "saved for it. Nothing is uploaded.")
    b = g.add_parser(
        "build", help="write VIEW_DIR/annotate.html: the review queue and one card per label",
        description="Write one self-contained review page (VIEW_DIR/annotate.html, every value embedded, no "
                    "external URL fetched) and VIEW_DIR/view.json. The queue is ordered by doubt: tier 0 "
                    "verifier-corrected, class disagreement, a name shared with another label, or an audit "
                    "disagreement; 1 a former Unresolved label; 2 low confidence; 3 the rest. Each card puts the "
                    "decision first (verdict, the Verifier's issue and the annotator's rationale quoted as "
                    "written), then the evidence (neighbours as links, cross-model stability, territory and marker "
                    "genes with lift-only genes flagged, maps, local probes), then context, labelled as context. "
                    "Decisions (accept / rename / flag) are notes: `annotate view serve` saves them into "
                    "VIEW_DIR/notes.json, and the page's Download decisions button saves notes.json and "
                    "review_state.tsv. `cartoagent names merge STORE --labels VIEW_DIR/notes.json --pass N` "
                    "records the noted names as a pass. With --regions the page also maps the regions of "
                    "`domains partition` and `tissue-domains run` outputs on the hexagons (one layer per source), "
                    "with per region its factor and program mix, specific genes, fine domains, Marker reference "
                    "hits (--packets), label history, independent checks and home-check lights, a compare mode, "
                    "alluvials across layers and a CartoScope hand-off button (served pages only). The build "
                    "records each layer's region ids and the domain ids in the Labels store so the page's notes "
                    "and `names merge` accept them.")
    b.add_argument("store", metavar="STORE",
                   help="the Labels store, names/<alias>.<model>.labels.json (its name, build, label ids and history)")
    b.add_argument("--evidence", metavar="OUT",
                   help="OUT of `cartoagent annotate evidence` (OUT.evidence.json; the annotator's "
                        "OUT[.batchNN].annotations.json and OUT.verdicts.tsv are read from beside it)")
    b.add_argument("--verdicts", metavar="OUT.verdicts.tsv",
                   help="a verdicts table of `annotate verify` or `annotate ingest` (default: OUT.verdicts.tsv of "
                        "--evidence when it exists)")
    b.add_argument("--probes", metavar="DIR",
                   help="local probes: <p>.composition.tsv of `cartoagent composition` with an optional "
                        "<p>.markers.tsv of `cartoagent markers --roi` (for a table of several ROIs: one "
                        "<p>.<roi>.markers.tsv per ROI, or a roi column); probes.tsv (probe K note) says which labels "
                        f"a probe is about, else it shows on the cards of the labels in its top {VW.PROBE_TOP}")
    b.add_argument("--maps", metavar="DIR",
                   help="PNG maps (`roi show -k K`, `draw factors --channels K`): maps.tsv (file K caption) says "
                        "which label a map shows, else a whole K<id> or factor<id> token in its file name naming an "
                        "exact label id (a lower-case k<n> is a Model's K and is not read); other "
                        "images are overview maps; <item>.caption.md is a map's caption")
    b.add_argument("--cartoscope-url", action="append", default=[], metavar="URL|K=URL",
                   help="a CartoScope link (a Bookmark or a dataset link) for every card, or K=URL for one label "
                        "(repeatable)")
    b.add_argument("--max-embed-mb", type=_mb, default=VW.MAX_EMBED_MB,
                   help=f"embed maps (lossless WebP) up to this many MB in all; the rest are written to "
                        f"VIEW_DIR/maps/ and linked [{VW.MAX_EMBED_MB:g}]")
    b.add_argument("--regions", action="append", default=[], metavar="[LAYER=]PARTITION.geojson|TISSUE_RUN",
                   help="region layer (repeatable, order kept): a `domains partition` GeoJSON with its "
                        "PREFIX.assignments.tsv.gz beside it (LAYER defaults to the file name before its first '.', "
                        "as in `annotate packets`), or a finished `tissue-domains run` (its output folder or its "
                        "config.json; LAYER defaults to the run's name). Every source must sit on the hexagons of "
                        "the first one")
    b.add_argument("--packets", metavar="PACKETS.json",
                   help="packets of `annotate packets` for this store: the top and specific genes per factor, the "
                        "regions' genes, Marker reference hits and home rows the page shows (with --regions)")
    b.add_argument("--allu-order", metavar="FILE",
                   help='a precomputed alluvial ordering {"layers": [...], "order": {layer: [region ids]}, '
                        '"method": text}, written by an alluvial-ordering tool such as wompwomp; checked against '
                        'the layers (with --regions)')
    b.add_argument("-o", "--out", required=True, metavar="VIEW_DIR", help="the folder of the page (created)")
    b.set_defaults(func=cmd_build)
    h = g.add_parser(
        "handoff", help="queue one region's outline as a local GeoJSON for `cartoscope stage` (the page's button)",
        description="Write VIEW_DIR/handoff/<layer>.<region>.geojson (the region's in-tissue hexagons outlined, "
                    "simplified at one hexagon pitch, Catalog coordinates, CartoScope ROI format) and its entry in "
                    "VIEW_DIR/handoff.json (queued, or too_big over 400 KB, one Bookmark item). Nothing is "
                    "uploaded: `cartoagent cartoscope stage --roi FILE` prepares the upload.")
    h.add_argument("view_dir", metavar="VIEW_DIR", help="a folder `annotate view build --regions` wrote")
    h.add_argument("--layer", required=True, help="the region layer")
    h.add_argument("--region", required=True, help="the region id (a class token or a bed number)")
    h.set_defaults(func=cmd_handoff)
    hd = g.add_parser(
        "handoff-done", help="record the CartoScope Bookmark saved for a queued region",
        description="Mark a queued region done and record its Bookmark URL (https://...cartoscope.app/...). Save "
                    "Bookmarks only on the user's approval of each one, always Unlisted.")
    hd.add_argument("view_dir", metavar="VIEW_DIR", help="the view folder")
    hd.add_argument("--id", required=True, help="<layer>.<region>, as in VIEW_DIR/handoff.json")
    hd.add_argument("--bookmark", required=True, help="the Bookmark URL")
    hd.set_defaults(func=cmd_handoff_done)
    s = g.add_parser(
        "serve", help="open a built page on 127.0.0.1; save its notes (PUT /notes.json) and queue hand-offs "
                      "(POST /handoff.json)",
        description="Serve VIEW_DIR on a loopback address only and accept PUT /notes.json from the page: the notes "
                    "are merged per label (the later edit wins) after the Labels store's checks (same name and "
                    "build, known ids). A page built with --regions may also POST /handoff.json (the page's queue "
                    "for CartoScope button): the server writes the region's outline to VIEW_DIR/handoff/ and "
                    "queues it in VIEW_DIR/handoff.json, as `annotate view handoff` does; nothing is uploaded. A "
                    "host that is not a loopback address refuses (exit 4), and requests whose Host header is not a "
                    "loopback name get 403. Ctrl-C stops.")
    s.add_argument("view_dir", metavar="VIEW_DIR", help="the folder `annotate view build` wrote")
    s.add_argument("--port", type=int, default=VW.DEFAULT_PORT, help=f"port (0 = any free port) [{VW.DEFAULT_PORT}]")
    s.add_argument("--host", default="127.0.0.1", help="a loopback address (others refuse) [127.0.0.1]")
    s.set_defaults(func=cmd_serve)
