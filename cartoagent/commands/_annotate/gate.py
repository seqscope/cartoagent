"""`cartoagent annotate gate check | run`: the anatomy gate over the region and domain labels of a Labels store.

    cartoagent annotate gate check --anatomy ANAT.tsv --ref REF.tsv [STORE]
        [--regions [LAYER=]PARTITION.geojson|TISSUE_RUN] [--sections SECTIONS.geojson]
    cartoagent annotate gate run STORE --anatomy ANAT.tsv --ref REF.tsv --regions [LAYER=]PARTITION.geojson|TISSUE_RUN
        --pass N [--sections SECTIONS.geojson] [--adjacency --touch-um D] [--persist 2] [--dry-run] [-o GATE.json]

A label whose term (or a parent term) the Anatomy reference lists absent in every Tissue section its region covers
becomes "unknown", with an independent check recorded; every other label is "not contradicted", never confirmed
(cartoagent.annotate.gate). The gate reads no Catalog.
"""

from pathlib import Path

from cartoagent import cli, params, tools
from cartoagent.annotate import gate as G, markerref as M
from cartoagent.cli import echo, stripped


def _parts(specs):
    # the gate reads ids, sections and geometry, never the regions' genes
    return [M.read_partition(path, layer, genes=False) for layer, path in (M.parse_regions_arg(s) for s in specs or [])]


def cmd_check(args):
    parts = _parts(args.regions)
    res = G.check(args.anatomy, args.ref, store=args.store, parts=parts, sections=args.sections)
    msg = (f"ANATOMY_OK {res['sections']} sections, absent {res['absent']}, not in field {res['not_in_field']}, "
           f"adjacency pairs {res['adjacency_pairs']}")
    if parts:
        msg += f"; sections match the {res['regions']} regions and domains ({res['section_mode']})"
    echo(msg)
    return res


def cmd_run(args):
    P = params.from_args(args)
    persist = P.get("gate", "persist_passes", flag="--persist", default=G.PERSIST, provenance=G.PERSIST_PROVENANCE)
    touch = (P.get("gate", "touch_um", flag="--touch-um") if args.adjacency
             else None)                              # no default: depends on the partition's geometry
    parts = _parts(args.regions)
    dry = bool(args.gate_dry_run or tools.is_dry_run())
    rep = G.run(args.store, args.anatomy, args.ref, args.pass_n, parts=parts, sections=args.sections, out=args.out,
                adjacency=args.adjacency, touch_um=touch, persist=persist, dry_run=dry, by=args.by)
    for it in rep["items"]:
        if it["status"] == "contradicted":
            echo(f"CONTRADICTED {it['kind']} {it['id']} {it['label']!r} ({it['term']}): {it['reason']}")
        for w in it.get("warnings", []):
            echo(f"WARN {it['kind']} {it['id']} {it['label']!r}: {w}")
    n = rep["counts"]
    echo(f"ANATOMY_GATE {rep['name']} build={rep['build']} pass={args.pass_n} checked={len(rep['items'])} "
         f"contradicted={n['contradicted']} not_contradicted={n['not_contradicted']} unresolved={n['unresolved']} "
         f"warnings={n['warnings']} skipped={n['skipped']}" + (" DRY-RUN (no label written)" if dry else "")
         + (f" -> {args.out}" if args.out else ""))
    for r in rep["recommendations"]:
        echo(r)
    if args.out:
        out = str(args.out)
        tools.write_provenance(out[:-len(".json")] if out.endswith(".json") else out,
                               inputs={"store": str(Path(args.store).resolve()), "anatomy": rep["anatomy"]["path"],
                                       "anatomy_sha256": rep["anatomy"]["sha256"],
                                       "marker_reference": rep["marker_reference"]["path"],
                                       "marker_reference_sha256": rep["marker_reference"]["sha256"],
                                       "partitions": rep["partitions"], "sections": args.sections},
                               outputs=[args.out], params={"pass": args.pass_n, "dry_run": dry,
                                                           "adjacency": args.adjacency, "gates": P.report()})
    return {"report": args.out, "store": rep["store"], "pass": args.pass_n, "dry_run": rep["dry_run"],
            "counts": rep["counts"], "persistent": rep["persistent"], "recommendations": rep["recommendations"],
            "section_mode": rep["section_mode"], "gates": P.report(),
            "items": [{k: it.get(k) for k in ("kind", "id", "label", "term", "status", "sections", "warnings")}
                      for it in rep["items"]]}


def _common(p):
    p.add_argument("--anatomy", required=True, help="the Anatomy reference (.tsv or .json): one row per Tissue "
                                                    "section with present, absent, not_in_field, not_identified, "
                                                    "adjacent, stage")
    p.add_argument("--ref", required=True, help="the Marker reference (.tsv or .json)")
    p.add_argument("--regions", action="append", default=[], metavar="[LAYER=]PARTITION.geojson|TISSUE_RUN",
                   help="the partition each region_<LAYER> kind of the store was cut from (as given to `annotate "
                        "packets`): a partition GeoJSON, or a finished `tissue-domains run` (its folder or "
                        "config.json; its Tissue section ids are the run's, 0, 1, ..., and a one-section run is one "
                        "section); its domains are the domain kind. Repeatable")
    p.add_argument("--sections", help="a Tissue sections GeoJSON (id = `section` property or title): a region's "
                                      "sections are those its polygon overlaps. Default: the regions' own sections "
                                      "(a partition's sections property, a tissue run's section ids), else the "
                                      "Sample is one section")


def register(sub):
    g = cli.add_group(sub, "gate", help="the anatomy gate: which region and domain names the Anatomy reference "
                                        "contradicts",
                      description="The anatomy gate tests region and domain labels against the user's Anatomy "
                                  "reference (per Tissue section: present, absent, not in field, not identified, "
                                  "expected neighbours, stage). It never confirms a name: a label is contradicted "
                                  "(it becomes 'unknown') only when its term or a parent term is absent in every "
                                  "section its region covers; everything else is 'not contradicted'.")
    p = g.add_parser("check", help="validate an Anatomy reference (and its sections against the regions)",
                     description="Validate an Anatomy reference against the Marker reference; every error is "
                                 "reported together (exit 4). With --regions, also check that every section holding "
                                 "a region has a row and every row names a known section; with STORE, that the "
                                 "partitions are the ones the store recorded. Writes nothing.")
    p.add_argument("store", nargs="?", metavar="STORE", help="the Labels store (optional)")
    _common(p)
    p.set_defaults(func=cmd_check)

    p = g.add_parser(
        "run", help="gate the region and domain labels of a Labels store",
        description="Judge every region and domain label of the store: contradicted (its term or a parent term is "
                    "absent in every section its region covers) labels become 'unknown' with an independent check "
                    "'anatomy_gate:contradicted'; the others get a check 'anatomy_gate:not_contradicted' with "
                    "warnings (partly absent, not in field, stage outside the window, no expected neighbour "
                    "touches). Factor labels are not gated. A term contradicted in --persist distinct passes earns a "
                    "'RECOMMEND revisit lambda / K' line: a report line only, nothing is changed.")
    p.add_argument("store", metavar="STORE", help="the Labels store (names/<alias>[.<sample>].<model>.labels.json)")
    _common(p)
    p.add_argument("--pass", dest="pass_n", type=int, required=True, help="the pass number its checks and labels "
                                                                          "carry (must increase)")
    p.add_argument("--out", "-o", help="write the JSON report here")
    p.add_argument("--adjacency", action="store_true", help="warn on labels touching no region of an expected "
                                                            "neighbour (needs --touch-um)")
    p.add_argument("--touch-um", type=float, default=None,
                   help="two regions touch when their polygons lie within this many µm and share a section (no "
                        "default: it depends on the partition's geometry, e.g. about one hexagon pitch for a "
                        "Domain partition; or gate.touch_um in --params)")
    p.add_argument("--persist", type=int, default=None,
                   help="passes a term must fail in to earn the revisit line (default 2, INHERITED from the carto-ops "
                        "pup / MOSTA profiles; or gate.persist_passes in --params)")
    p.add_argument("--dry-run", dest="gate_dry_run", action="store_true",
                   help="report only; write no label (the global `cartoagent --dry-run` does the same)")
    p.add_argument("--by", type=stripped, help="who ran the gate (recorded)")
    params.add_params_arg(p)
    p.set_defaults(func=cmd_run)
