"""`cartoagent roi concordance`: how existing labelled regions (anchors) cover the regions of a partition.

For each region of --regions and each --anchors layer: the fraction of the region's area covered by the layer
(covered_frac), the anchor title covering most of it (majority_title, majority_frac) and the runner-up. A region
covered less than --min-cover gets majority_title '-' (low coverage, not discordance). Anchors outrank fresh
proposals when naming regions: hand-drawn ROIs, a reviewed partition, collaborators' annotations.

Two-level partition GeoJSON (features with a `level` property): only `level == "class"` features take part, in
the anchors and (by default, --region-level) in the regions. 'role: hole' display features never take part.
--rename maps anchor titles through a two-column TSV (old<TAB>new); the lookup strips a `DOM.` prefix and a
`/D###` suffix and tries the unpadded and zero-padded number, so C1, C01, DOM.C01 and DOM.C01/D012 match one key.

Output: OUT.tsv (region region_area anchor_layer majority_title majority_frac covered_frac second_title
second_frac n_labels) and OUT.provenance.json.
"""

from pathlib import Path

import pandas as pd

from cartoagent import params as parmod, roi as roimod, roi_build as RB, tools
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv


def register(sub):
    p = sub.add_parser(
        "concordance", help="how anchor layers (labelled ROIs) cover each region of a partition",
        description="For each region of --regions and each --anchors layer, the area fraction covered by the layer "
                    "and the anchor title covering most of the region (shapely area overlap). A region covered less "
                    "than --min-cover gets '-'. Two-level partitions vote with their level=class features only. "
                    "Writes OUT.tsv.")
    p.add_argument("--regions", required=True, metavar="PARTITION.geojson", help="the regions to label (any ROI file)")
    p.add_argument("--anchors", action="append", required=True, metavar="ANCHORS.geojson",
                   help="labelled ROIs (title or name property); repeatable, one layer each")
    p.add_argument("--rename", metavar="MAP.tsv", help="TSV old_title<TAB>new_title applied to every anchor title")
    p.add_argument("--min-cover", type=float, default=None,
                   help="least covered fraction of a region for an anchor layer to name it (default 0.5, a majority "
                        "of the region; the earlier analysis used a draft 0.05 set by its author; or "
                        "anchor_concordance.min_cover in --params)")
    p.add_argument("--region-level", default="class",
                   help="in a two-level --regions file, the level whose features are the regions (default "
                        "%(default)s; 'all' for every feature)")
    parmod.add_params_arg(p)
    p.add_argument("--out", "-o", required=True, help="output TSV path (parent dirs are created)")
    p.set_defaults(func=run)


def _prefix(out):
    s = str(out)
    return s[:-4] if s.endswith(".tsv") else s


def run(args):
    P = parmod.from_args(args)
    min_cover = float(P.get("anchor_concordance", "min_cover", flag="--min-cover", default=0.5,
                            provenance="CONVENTION: an anchor layer names a region only when it covers a majority "
                                       "of it"))
    if not 0.0 <= min_cover <= 1.0:
        raise UserFixableError(f"--min-cover must be within 0..1, got {min_cover:g}")
    rename, n_bad = RB.read_rename(args.rename) if args.rename else ({}, 0)
    regions = RB.voting_features(roimod.load_rois(args.regions), args.region_level, what=str(args.regions))
    if not regions:
        raise UserFixableError(f"{args.regions}: no region at level {args.region_level!r}")
    layers, matched, names = [], set(), []
    for path in args.anchors:
        name = Path(path).name
        if name in names:
            name = str(path)
        names.append(name)
        rois = RB.voting_features(roimod.load_rois(path), "class", what=name)
        if not rois:
            raise UserFixableError(f"{path}: no anchor feature to vote with")
        layers.append((name, RB.anchor_layer(rois, rename, matched)))
    unused = sorted(set(rename) - matched)
    if unused:
        RB.log.warning("%s: %d rename key(s) matched no anchor title: %s", args.rename, len(unused), ", ".join(unused))
    rows = RB.concordance(regions, layers, min_cover)
    out = Path(args.out)
    tools.ensure_parent(out)
    cols = ["region", "region_area", "anchor_layer", "majority_title", "majority_frac", "covered_frac",
            "second_title", "second_frac", "n_labels"]
    table = pd.DataFrame(rows, columns=cols)
    novote = {n: int(((table["anchor_layer"] == n) & (table["majority_title"] == "-")).sum()) for n, _ in layers}
    gates = P.report()
    if tools.is_dry_run():
        return {"dry_run": True, "rows": rows, "gates": gates}
    write_tsv(table, out)
    prov = tools.write_provenance(_prefix(out), kind="concordance",
                                  inputs={"regions": str(args.regions), "anchors": [str(a) for a in args.anchors],
                                          "rename": str(args.rename) if args.rename else None},
                                  outputs=[out], params={"min_cover": min_cover, "region_level": args.region_level,
                                                         "gates": gates},
                                  notes={"unused_rename_keys": unused, "rename_lines_skipped": n_bad,
                                         "regions_without_vote": novote})
    for r in rows:
        echo(f"{r['region']:<24} {r['anchor_layer']:<28} {r['majority_title']:<24} majority {r['majority_frac']:.2f}"
             f"  covered {r['covered_frac']:.2f}")
    for n, k in novote.items():
        echo(f"{n}: {k} of {len(regions)} region(s) without a vote (covered < {min_cover:g}; low coverage, not "
             "discordance)")
    echo(str(out))
    return {"n_regions": len(regions), "anchor_layers": [n for n, _ in layers], "min_cover": min_cover,
            "rows": rows, "regions_without_vote": novote, "unused_rename_keys": unused, "gates": gates,
            "out": str(out), "provenance": str(prov) if prov else None}
