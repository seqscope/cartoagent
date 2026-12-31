"""`cartoagent composition`: label mass, fraction and coverage per ROI and layer, from the molecule table.

Output: <out>.composition.tsv with columns
  roi layer K name color mass n_molecules fraction coverage  (+ total_count labeled_mass sample dataset)
mass = sum over molecules of count * P for that K over K1..K3 (--hard: count where K1 == K);
fraction = mass / labeled mass of the (roi, layer); coverage = labeled mass / total count of the ROI.
Every K in 0..n_labels-1 is a row (zero mass included, so ROIs and Samples align); K = -1 (missing) only
enters coverage. n_molecules = molecules whose K1 == K. See cartoagent/summaries.py.

Decode Layers inside ROIs on the pmtiles Route are summed by punkst itself, one `punkst tiles2rois` call per ROI on
the Catalog's genes PMTiles (punkst v0.1.6; summaries.composition_tiles2rois, cached per ROI; no molecule table;
params.method 'punkst tiles2rois'). punkst decides which molecules are inside an ROI: corners and molecules on a
0.01 um grid, the outline included, holes left out. Otherwise (the whole Sample, a '<cell>-cell' Layer, --groups,
--genes, --seg-metrics, --from-molecules, a dry run, a punkst older than v0.1.6) the molecule table is extracted
from the Catalog's genes PMTiles by punkst (`export-pmtiles`, cached per ROI; cartoagent/molecules.py; it cuts an
ROI on a 0.1 um grid by its outer outline only, so for an ROI with a hole it also counts the molecules inside the
hole, and for an ROI without one a few molecules on the outline can differ); '<cell>-cell' layers are joined from the cells
(or boundaries) PMTiles. Python only sums. The `sample` and `dataset` columns let tables of several Samples be concatenated.

--source auto|pmtiles|fic picks the Route (docs/adr/0010): on a local Run directory 'auto' reads its FICTURE2
output (fic) when the files are there; 'pmtiles' reproduces the public numbers. On the fic Route the composition of
decode Layers comes from punkst itself, without a molecule table (summaries.composition_punkst: `tile-op --prob-dot`
marginals of each single-molecule `.bin`, totals from `<s>.tiled`; a whole-Sample '<cell>-cell' Layer from the
Run directory's cluster pseudobulk); n_molecules is then NA. --groups, --hard, --genes, --seg-metrics and
--from-molecules (and a Layer or Run directory it cannot serve: a pixel-mode decode, molecule counts other than 1)
sum the molecule table instead. The provenance records the Route and how the masses were made (params.method).
Ported from the earlier analysis code _run_punkst.

--groups FILE (cartoagent/groups.py): labels are first mapped to their groups in the molecule table (slots
of one molecule that land in the same group are merged, P summed), then the same composition runs on
groups: K = group number (table order), name = group, color = group colour, plus the columns `groups`
(the file), `members` (the layer's K in the group) and `background`. Every group of the file is a row for
every layer (zero mass included, so layers align).

--genes G1,G2|@FILE keeps only those genes: masses, fractions and coverage are then over them alone.

--mask LAYER:K,K, --mask-not LAYER:K,K and --by COLUMN[:CUT,CUT] (summaries.load_parts) read the molecule table. A
mask keeps (leaves out) the molecules whose top label K1 in a layer is one of K. It is always by top label, also when
the table is weighted by probabilities: the sums are the formulas above on the kept molecules, so total_count is
their count and coverage their labelled share. A layer of the masks need not be in --layers. --by splits every region
into parts by a property of the molecule: `roi` = '<region> <part>', and the columns region, by and part follow at the
end; the parts add up to the region. --pool NAME makes one region of all ROIs: punkst's own sums of the ROIs read as one
where they serve (one tiles2rois call), else the molecule table. A molecule in several ROIs counts once, or with
--count-overlaps once per ROI (then punkst sums each ROI and the sums are added). When ROIs overlap a warning and the
Record (notes `overlap`) say so and how it was counted: from the molecule table the number of such molecules, from
punkst's sums the area that lies in more than one ROI. Whenever one of these options reads the molecule table, the
molecules inside a hole of an ROI are taken out of it by the rule of `punkst tiles2rois`, so the numbers agree with punkst's sums up to the few molecules on an outline or on the edge of a PMTiles tile. Without
them (a '-cell' layer, --groups) the table still counts the molecules inside a hole, as said above; with --bbox the
holes of a region are not kept, on any route.

--exclude-labels LAYER:K,K and --within LAYER:K,K add a relative share beside the absolute one: fraction_rel = mass /
the mass of the labels that stay (empty for the labels left out), and fraction_rel_of says what it is a share of.
`fraction` stays the share of all labelled mass. `cartoagent plot composition --relative` draws it.

--samples a,b|all (a Multi-sample dataset): the rows of each Sample, one Sample after the other. For a layer fitted
jointly, or the same external model, every Sample gets a row for every label any Sample has, and a label that one
Sample's Catalog only numbers takes its name from another. --sample-fields adds columns of the Sample sheet.
--pool-samples NAME adds the Samples up instead (mass, n_molecules, total_count and labeled_mass; the shares are
taken again): the composition of all their molecules together, with the ROIs of all Samples as one region; ROIs of one
Sample that overlap are counted as with --pool. All Samples are read by one Route.

--list-min SHARE also writes <out>.lists.tsv (name ks n): the labels whose fraction is at least SHARE, largest first,
as the named lists that `plot crosstab --rows @FILE:NAME` reads.

--top-factors N also writes <out>.summary.tsv, one row per (roi, layer): top_factors = the N labels with the
most mass as 'K:name=pct%' (pct = 100 * fraction, a share of the classified mass, the same number as the
composition table), classified_pct (100 * coverage) and unassigned_pct (the share of the ROI's count the
layer leaves UNASSIGNED), total_count, n_genes; --with-genes [M] adds top_genes, the first M published
marker genes of each of those labels (Dataset.top_genes: the Catalog's info TopGene_pval, else its DE table).

--seg-metrics (needs a '<cell>-cell' layer in --layers) also writes <out>.seg_metrics.tsv: per ROI and cell
layer the rows unsegmented_share (count of molecules in no cell / total count), cells (distinct cell ids
touching the ROI), cells_per_mm2 (cells / ROI area; the Sample's bbox area for the whole Sample), and
unsegmented_share_by_factor for each label K of every decode layer in --layers (share of the count of
molecules whose top pixel factor K1 is K that lies in no cell). Columns roi cell_layer metric layer K name
value count area_um2 note sample dataset; count is the denominator. A square-bin model tiles the tissue, so
its values are NA (note says why); without cell ids in the table (Visium HD) cells are NA and a molecule is in
a cell when the cell layer labels it.

--gene-sets SETS.tsv / --gene-set NAME=G1,G2 (marker shares; cartoagent/markershares.py): instead of the
composition table, writes <out>.marker-shares.tsv: per gene set and layer, the share of the set's marker count
each label receives, with a 'No call' row (K -1) for the unlabelled count, so the fractions sum to 1. Hard K1
labels by default (--soft: posterior-weighted). Rows per ROI or per marker gene (--per) plus the pooled rows
('pooled'). `matching` marks the labels the sets file names as the set's match (the user's decision). Works
with --groups (shares of label groups). Draw it with `cartoagent plot marker-shares`.
"""

import logging
import math
import time
from types import SimpleNamespace

import pandas as pd

from cartoagent import groups as G, layers as laymod, summaries as S, tools
from cartoagent import figure_commands as FC
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.errors import UserFixableError
from cartoagent.summaries import missing_rois, require_molecules
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")


def register(subparsers):
    p = subparsers.add_parser(
        "composition", help="label mass, fraction and coverage per ROI and layer",
        description="Composition of annotation layers within ROI(s) of one Sample (repeat --roi; the whole "
                    "Sample when omitted), summed from the molecule table extracted from the Dataset's Catalog. "
                    "Writes <out>.composition.tsv (roi layer K name color mass n_molecules fraction coverage "
                    "total_count labeled_mass sample dataset) and its provenance. Coverage = labeled mass / total "
                    "count: report it next to every fraction. On a Multi-sample dataset --samples A,B or all gives the "
                    "rows of several Samples in one table. "
                    "--top-factors N adds <out>.summary.tsv (top labels as 'K:name=pct%', classified and "
                    "UNASSIGNED shares); --seg-metrics adds <out>.seg_metrics.tsv (share of molecules in no "
                    "cell, cells per mm2, per top pixel factor).",
        **FC.help_example("composition"))
    add_dataset_args(p)
    add_output_args(p)
    p.add_argument("--layers", "-l",
                   help="comma list of layers (default: the --model), e.g. t12-f48,xeniumranger,xeniumranger-cell; "
                        "'<model>' is the per-molecule decode, '<cell model>-cell' each molecule's cell cluster")
    S.add_molecule_args(p)
    p.add_argument("--from-molecules", action="store_true",
                   help="when reading a Run directory's FICTURE2 output, add up the molecule table instead of "
                        "using the per-factor totals punkst computes directly from the decode (adds the n_molecules "
                        "column; the masses are the same)")
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="report label groups instead of labels (a groups file; see `cartoagent groups draft`)")
    S.add_part_args(p)
    p.add_argument("--pool", metavar="NAME", type=str.strip,
                   help="put all ROIs together as one region NAME; a molecule in several (overlapping or nested) ROIs is "
                        "counted once (--count-overlaps: once per ROI)")
    p.add_argument("--exclude-labels", action="append", default=[], metavar="LAYER:K,K",
                   help="also give each label's share after leaving these labels of LAYER out: the column fraction_rel "
                        "(mass / mass of the labels that stay; empty for the labels left out), with fraction_rel_of "
                        "saying what it is a share of. `fraction` stays the share of all labelled mass. Repeatable, "
                        "once per layer. K are the layer's own labels; with --groups a group stays or goes whole")
    p.add_argument("--within", action="append", default=[], metavar="LAYER:K,K",
                   help="as --exclude-labels, but keep only these labels: their shares among themselves")
    S.add_samples_args(p)
    p.add_argument("--list-min", type=float, metavar="SHARE",
                   help="also write <out>.lists.tsv: per layer the labels whose fraction is at least SHARE (e.g. 0.005), "
                        "largest first, as a named list that --rows / --cols @FILE:NAME read. SHARE is your choice; "
                        "there is no default")
    p.add_argument("--top-factors", type=int, metavar="N",
                   help="also write <out>.summary.tsv: per ROI and layer the N labels with the most mass as "
                        "'K:name=pct%%' (pct of the classified mass) and the classified / UNASSIGNED shares")
    p.add_argument("--with-genes", nargs="?", type=int, const=5, default=None, metavar="M",
                   help="with --top-factors: add the first M (default 5) published marker genes of each top "
                        "label (the Catalog's info TopGene_pval, else its DE table)")
    p.add_argument("--seg-metrics", action="store_true",
                   help="also write <out>.seg_metrics.tsv for each '<cell>-cell' layer in --layers: share of "
                        "molecules in no cell, cells, cells per mm2, and the share in no cell per top pixel "
                        "factor of each decode layer (NA for square-bin models)")
    g = p.add_argument_group(
        "marker shares",
        "Which label each layer gives to the molecules of known marker genes. With --gene-sets or --gene-set the "
        "command writes <out>.marker-shares.tsv (set layer K name mass fraction coverage roi|gene n_molecules "
        "matching, + color total_mass labeled_mass genes match sample dataset) instead of the composition table. "
        "mass = the set's marker count the label receives; K -1 'No call' = the count no label receives, so the "
        "fractions of a set and layer sum to 1; coverage = 1 - the No call fraction. Rows per ROI or per marker "
        "gene (--per) and pooled over all of them ('pooled'). matching = the label is one the sets file names as "
        "the set's match for that layer (empty when it names none). The share in the matching labels is also "
        "given as a share of the labelled molecules when coverage is below 1. Draw with `cartoagent plot "
        "marker-shares`")
    g.add_argument("--gene-sets", metavar="SETS.tsv",
                   help="gene-sets file: columns set, gene (one gene, or a comma list, per row) and optional match "
                        "(the set's matching labels: items 'LAYER:K,K' or 'LAYER:NAME', or 'NAME' / 'GROUP' for "
                        "every layer, separated by ';'; an item for a model also covers its '-cell' layer). Which "
                        "label matches is the user's decision; the file records it")
    g.add_argument("--gene-set", action="append", default=[], metavar="NAME=G1,G2",
                   help="one gene set on the command line (no match). Repeatable; adds to --gene-sets")
    g.add_argument("--per", choices=("roi", "gene"), default="roi",
                   help="besides the pooled rows, one row block per ROI (default) or per marker gene: the dots of "
                        "`plot marker-shares`")
    g.add_argument("--soft", action="store_true",
                   help="weight each molecule by its posterior P over K1..K3 (default for marker shares: hard, the "
                        "top label K1 with weight = count). With --soft the No call share also holds the "
                        "probability beyond K3")
    p.set_defaults(func=run)


def num(x, nd=6):
    """JSON-safe float (NaN -> None)."""
    x = float(x)
    return None if math.isnan(x) or math.isinf(x) else round(x, nd)


def warn_stored_names(ds, layer_ids):
    """One warning line when a table is written with the stored Catalog names although the Runbook has a Names
    table with draft rows for one of its layers (no --draft-names, no --names for that layer): the figures drawn
    with --draft-names then show other names than the table. Nothing written changes. Returns the message, or
    None."""
    from cartoagent import names as nmod   # lazy: data layer
    if ds is None or getattr(ds, "draft_names", False):
        return None
    given = set(getattr(ds, "name_overrides", None) or {})
    hit = []
    for lid in layer_ids:
        try:
            if nmod._model_of(lid) in given:
                continue
            path = nmod.runbook_table(ds, lid)
            if path is not None and len(nmod.applied_rows(path, draft=True)) > len(nmod.applied_rows(path)):
                hit.append(str(lid))
        except Exception:   # noqa: BLE001 - no readable Names table for this layer: nothing to warn about
            continue
    if not hit:
        return None
    msg = (f"the Runbook has draft names for {', '.join(hit)}, but this table is written with the names stored in "
           "the Catalog, so it will not match figures drawn with draft names. Add --draft-names to this command to "
           "write the draft names")
    log.warning("%s", msg)
    return msg


def summarize(comp, top=3):
    """[{roi, layer, coverage, labeled_mass, total_count, top: [{K, name, fraction}]}] per (roi, layer)."""
    out = []
    for (roi, lid), g in comp.groupby(["roi", "layer"], sort=False):
        t = g.nlargest(top, "mass")
        out.append({"roi": str(roi), "layer": lid, "coverage": num(g["coverage"].iloc[0]),
                    "labeled_mass": num(g["labeled_mass"].iloc[0]), "total_count": num(g["total_count"].iloc[0]),
                    "top": [{"K": int(r.K), "name": str(r.name), "fraction": num(r.fraction)}
                            for r in t.itertuples()]})
    return out


def _echo_rows(summary):
    for s in summary:
        cov = "NA" if s["coverage"] is None else f"{s['coverage']:.3f}"
        echo(f"  {s['roi']:<12} {s['layer']:<20} coverage {cov}  top: "
             + ", ".join(f"{t['K']}:{t['name']} {t['fraction']:.1%}" for t in s["top"] if t["fraction"] is not None))


def _areas(ds, inputs):
    """{roi: area in µm²}: each ROI's own area; the whole Sample ('all') its bbox area (None if unknown)."""
    out = {}
    for r in inputs.get("rois", []):
        area = r.get("area_um2")
        if area is None:
            try:
                bb = ds.bbox()
                area = (bb[2] - bb[0]) * (bb[3] - bb[1]) if bb else None
            except Exception:   # noqa: BLE001  no bbox: density is NA
                area = None
        out[r["name"]] = area
    return out


def _top_genes(ds, layers, n):
    """{layer id: {K: [genes]}} from the Catalog's published tables (empty for a model without them)."""
    out = {}
    for lid in layers:
        mid = lid[:-len("-cell")] if lid.endswith("-cell") else lid
        try:
            out[lid] = ds.top_genes(mid, n=n)
        except UserFixableError as e:
            log.warning("%s: no published marker genes (%s)", lid, e)
            out[lid] = {}
        if not out[lid]:
            log.warning("%s: the Catalog publishes no top genes for its labels; top_genes is empty", lid)
    return out


def seg_metrics(ds, df, inputs):
    """summaries.seg_metrics for every '-cell' layer of the table, with the table's decode layers as the
    pixel factors. UserFixableError when the table has no '-cell' layer."""
    lays = laymod.resolve_many(ds, df.attrs["layers"])
    cells = [ly for ly in lays if ly.kind == "cell"]
    if not cells:
        avail = [lid for lid in ds.layer_ids() if lid.endswith("-cell")]
        raise UserFixableError("--seg-metrics needs a '<cell>-cell' layer in --layers"
                               + (f" (this Sample has {', '.join(avail)})" if avail else
                                  " (this Sample has no cell layer)"))
    decodes = [ly for ly in lays if ly.kind == "decode"]
    areas = _areas(ds, inputs)
    return pd.concat([S.seg_metrics(ds, df, c, decodes, areas=areas, family=ds.family(c.id)) for c in cells],
                     ignore_index=True)


def run_marker_shares(args, t0, out):
    """--gene-sets / --gene-set: <out>.marker-shares.tsv (cartoagent/markershares.py)."""
    from cartoagent import markershares as MS
    bad = [f for f, on in (("--top-factors", args.top_factors), ("--with-genes", args.with_genes is not None),
                           ("--seg-metrics", args.seg_metrics), ("--genes", args.genes),
                           ("--hard with --soft", args.hard and args.soft), ("--pool", args.pool),
                           ("--exclude-labels", args.exclude_labels), ("--within", args.within),
                           ("--list-min", args.list_min is not None), ("--count-overlaps", args.count_overlaps)) if on]
    bad += S.selection_options(args) + S.sample_options(args)
    if bad:
        raise UserFixableError(f"{', '.join(bad)} cannot be combined with --gene-sets / --gene-set (marker shares "
                               "are hard by default; --soft weights by P; the genes are those of the sets)")
    sets = MS.combine(MS.read_gene_sets(args.gene_sets) if args.gene_sets else [],
                      MS.parse_gene_set_args(args.gene_set))
    genes = MS.all_genes(sets)
    args.genes = ",".join(genes)   # load only the marker genes (unknown genes exit 4)
    hard = not args.soft
    ds, df, inputs = S.load_for(args, args.layers)
    if df is None:
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
    require_molecules(ds, df, inputs)
    lays = laymod.resolve_many(ds, df.attrs["layers"])
    maps = groups = None
    if args.groups:
        groups = G.load_groups(args.groups)
        df, lays, maps = G.remap_table(df, lays, groups)
    tab = MS.shares(df, lays, sets, hard=hard, per=args.per,
                    identity={"sample": getattr(ds, "sample", None), "dataset": getattr(ds, "name", None)})
    if groups is not None:
        tab = G.annotate_composition(tab, groups, maps)
    miss = missing_rois(inputs, df["roi"].unique() if len(df) else [])
    path = write_tsv(tab, f"{out}.marker-shares.tsv")
    summ = MS.match_summary(tab)
    pooled = summ[summ[args.per] == MS.POOLED]
    echo(f"marker shares  {ds.name}  sample {ds.sample}  ({'hard K1' if hard else 'posterior-weighted over K1..K3'}"
         + (f", groups {args.groups}" if args.groups else "") + f"; rows per {args.per} + pooled)")
    result_rows = []
    for r in pooled.itertuples(index=False):
        sub = tab[(tab["set"] == r.set) & (tab["layer"] == r.layer) & (tab[args.per] == MS.POOLED)
                  & (tab["K"] >= 0)].nlargest(3, "mass")
        top = ", ".join(f"{int(t.K)}:{t.name} {t.fraction:.1%}" for t in sub.itertuples() if t.mass > 0)
        line = f"  {r.set:<16} {r.layer:<20} n {r.total_mass:,.0f}  coverage {r.coverage:.3f}"
        if pd.notna(r.match_share):
            line += f"  in matching label {r.match_share:.1%}"
            if pd.notna(r.match_share_of_labelled):
                line += f" ({r.match_share_of_labelled:.1%} of labelled)"
        echo(line + f"  top: {top}")
        result_rows.append({"set": r.set, "layer": r.layer, "n": num(r.total_mass), "coverage": num(r.coverage),
                            "match_share": num(r.match_share),
                            "match_share_of_labelled": num(r.match_share_of_labelled),
                            "matching_labels": r.matching_labels})
    params = {"layers": df.attrs["layers"], "hard": hard, "per": args.per, "bbox": args.bbox, "groups": args.groups,
              "gene_sets": args.gene_sets, "gene_set": args.gene_set,
              "sets": {gs.name: {"genes": gs.genes, "match": gs.match_text} for gs in sets},
              "weights": "count where K1 == K" if hard else "count*P over K1..K3",
              "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(f"{out}.marker-shares", inputs=inputs, outputs=[path], params=params,
                                  notes={"joins": df.attrs.get("joins"), "group_map": maps, "empty_rois": miss})
    echo(str(path))
    return {"dataset": ds.name, "sample": ds.sample, "layers": df.attrs["layers"], "hard": hard, "per": args.per,
            "groups": args.groups, "outputs": [str(path)], "provenance": str(prov) if prov else None,
            "empty_rois": miss, "marker_shares": result_rows}


PROBDOT = "punkst tile-op --prob-dot marginals"
MOLECULES = "molecule table"


def _punkst_composition(args, ds=None, pool=None):
    """(ds, comp, inputs, method) of the fic Route through summaries.composition_punkst, or (ds, None, None, method)
    when the molecule table is summed instead (method['punkst_skipped'] says why; ds None when no Dataset was
    opened). Off with --groups, --hard, --genes, --seg-metrics, --from-molecules, --mask, --mask-not, --by and in a
    dry run. pool: merge the ROIs into one region of that name (the pmtiles Route only). Ported from the earlier analysis
    commands/composition.py _run_punkst."""
    off = [o for o, on in (("--groups", args.groups), ("--genes", args.genes),
                           ("--seg-metrics", args.seg_metrics), ("--from-molecules", args.from_molecules),
                           ("--dry-run", tools.is_dry_run())) if on] + S.selection_options(args)
    if off:
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": f"{', '.join(off)} given"}
    from cartoagent import molecules as M   # lazy: data layer
    from cartoagent.dataset import open_from_args
    ds = ds if ds is not None else open_from_args(args)
    lays = laymod.resolve_many(ds, args.layers)
    if args.hard and M.choose_source(ds, lays, args.source) == "fic":   # prob-dot marginals are weighted sums
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": "--hard given"}
    route = M.choose_source(ds, lays, args.source)   # exit 4 when --source fic cannot be met
    # with --pool the molecules inside a hole are left out on every route
    rois = S.load_rois(args.roi, "left_out" if pool else "counted")
    regs = M.regions(rois, S.parse_bbox(args.bbox))
    if route != "fic":
        ds, comp, inputs, method = _tiles2rois_composition(args, ds, lays, regs, route, pool)
        if pool and comp is not None:
            holed = S.holed_rois(rois, args.bbox)
            if holed:
                log.info("%s: the molecules inside a hole are left out", ", ".join(r.name for r in holed))
        return ds, comp, inputs, method
    if pool:
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": "the ROIs are pooled molecule by molecule"}
    why = S.punkst_composition_unavailable(ds, lays, regs)
    if why:
        log.info("composition from the molecule table: %s", why)
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": why}
    comp = S.composition_punkst(ds, lays, regs, refresh=args.refresh)
    attrs = dict(comp.attrs)
    empty = {str(r) for r, g in comp.groupby("roi", sort=False) if not (g["total_count"] > 0).any()}
    if empty:   # an ROI without molecules has no rows (as in the molecule table)
        comp = comp[~comp["roi"].astype(str).isin(empty)].reset_index(drop=True)
    comp.attrs.update(attrs, layers=[ly.id for ly in lays])
    inputs = S.dataset_inputs(ds, "fic", regs, files=attrs.get("files"))
    if not len(comp):
        S.require_molecules(ds, comp, inputs)
    return ds, comp, inputs, {"method": PROBDOT}


def _tiles2rois_composition(args, ds, lays, regs, route, pool=None):
    """(ds, comp, inputs, method) of the pmtiles Route through summaries.composition_tiles2rois (one `punkst
    tiles2rois` call per ROI, no molecule table), or (ds, None, None, method) when the molecule table is summed
    instead: the whole Sample, a '-cell' Layer, a punkst older than v0.1.6 (method['punkst_skipped'] says why).
    --hard is served (hard counts are punkst's too). pool: one call for the ROIs as one region, named `pool`
    (summaries.pooled_region), or with --count-overlaps a call per ROI and the sums added; the inputs still list the
    ROIs given, and attrs['overlap'] of comp holds what say_overlap said."""
    why = S.roi_sums_unavailable(ds, lays, regs, route)
    if why:
        log.info("composition from the molecule table: %s", why)
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": why}
    each = bool(pool) and args.count_overlaps
    summed = [S.pooled_region(regs, pool)] if pool and not each else regs
    comp = S.composition_tiles2rois(ds, lays, summed, hard=args.hard, refresh=args.refresh,
                                    add_as=pool if each else None)
    inputs = S.dataset_inputs(ds, route, regs)
    if not len(comp):
        S.require_molecules(ds, comp, inputs)
    if pool:
        comp.attrs["overlap"] = S.say_overlap(args, area=S.shared_area(regs))
    return ds, comp, inputs, {"method": S.TILES2ROIS}


def _table(args, ds=None, pool=None):
    """The composition of one Sample as a namespace: ds, comp (the table, None in dry-run), df (the molecule table, None
    when punkst summed the ROIs itself), inputs, method, layers (ids), groups and maps (--groups) and miss (the ROIs
    without molecules). pool: merge the ROIs into one region of that name. The molecule table is
    summaries.load_parts' with --mask, --mask-not, --by or pool, else load_for's."""
    ds, comp, inputs, method = _punkst_composition(args, ds, pool)
    if comp is not None:   # punkst's own sums (fic: prob-dot; pmtiles with ROIs: tiles2rois), no molecule table
        miss = [] if pool else missing_rois(inputs, comp["roi"].unique() if len(comp) else [])
        return SimpleNamespace(ds=ds, comp=comp, df=None, inputs=inputs, method=method,
                               layers=list(comp.attrs["layers"]), groups=None, maps=None, miss=miss)
    chosen = S.selecting(args) or bool(pool)
    if chosen:
        ds, df, inputs = S.load_parts(args, args.layers, ds=ds, pool=pool)
    else:
        ds, df, inputs = S.load_for(args, args.layers, ds=ds)
    if df is None:   # --dry-run: the extraction commands were printed
        return SimpleNamespace(ds=ds, comp=None, df=None, inputs=inputs, method=method)
    require_molecules(ds, df, inputs)
    groups = maps = None
    if args.groups:
        groups = G.load_groups(args.groups)
        gdf, glays, maps = G.remap_table(df, laymod.resolve_many(ds, df.attrs["layers"]), groups)
        comp = G.annotate_composition(S.composition(ds, gdf, glays, hard=args.hard), groups, maps)
    else:
        comp = S.composition(ds, df, df.attrs["layers"], hard=args.hard)
    miss = df.attrs["empty_rois"] if chosen else missing_rois(inputs, comp["roi"].unique() if len(comp) else [])
    return SimpleNamespace(ds=ds, comp=comp, df=df, inputs=inputs, method=method, layers=df.attrs["layers"],
                           groups=groups, maps=maps, miss=miss)


def _finish(comp, t, relative, parts):
    """The columns the new options add at the end of a composition table: fraction_rel and fraction_rel_of
    (--exclude-labels / --within), then region, by and part (--by). t: a namespace of _table."""
    attrs = dict(comp.attrs)
    comp = S.add_parts(S.add_relative(comp, relative, t.groups, t.maps), parts)
    comp.attrs = attrs
    return comp


def _notes(t):
    """The Record notes of a namespace of _table: summaries.selection_notes of the molecule table, or of punkst's own
    sums (which hold the overlap of pooled ROIs)."""
    return S.selection_notes(t.df if t.df is not None else t.comp)


def _new_params(args):
    """The Record params of the options that choose, pool or relate: only those given."""
    out = {**S.selection_params(args), **S.sample_params(args)}
    for k in ("pool", "exclude_labels", "within", "list_min"):
        if getattr(args, k) not in (None, []):
            out[k] = getattr(args, k)
    return out


def _write_lists(comp, args, out):
    """--list-min: <out>.lists.tsv, the named lists of labels that --rows / --cols @FILE:NAME read."""
    lists = S._comp.label_lists(comp, args.list_min)
    for r in lists.itertuples():
        echo(f"  list {r.name}: {r.n} label(s) with a fraction of at least {args.list_min:g}")
    return write_tsv(lists, f"{out}.lists.tsv")


def run_samples(args, t0, out):
    """composition of several Samples (--samples): one table with the rows of each Sample, one after the other, or with
    --pool-samples the Samples added up."""
    from cartoagent.commands.crosstab import each_sample, open_samples, read_rois, samples_inputs   # lazy: imports us
    many = open_samples(args, args.layers, bool(args.pool_samples), "composition")
    dss, keys, scopes = many.dss, many.keys, many.scopes
    ds = dss[0]
    fields = S.sample_fields(ds, keys, args.sample_fields, args.sample_sheet) if args.sample_fields else None
    relative = S.relative_spec(ds, args, many.lays[0])
    pool = args.pool
    if args.pool_samples:
        many.rois, pool = read_rois(many.rois, keys, "left_out")
    got = each_sample(args, many, lambda one, d: _table(one, ds=d, pool=pool if one.roi or args.pool else None))
    if tools.is_dry_run():
        return {"dry_run": True, "dataset": ds.name, "samples": keys}
    first = next(iter(got.values()))
    parts = S.merge_parts(args, [t.df.attrs.get("parts") or {} for t in got.values() if t.df is not None])
    shared = [lid for lid in first.layers if scopes[lid]]
    comps = [t.comp for t in got.values()]
    comp = S.pool_samples(comps, args.pool_samples, shared, list(parts) or None) if args.pool_samples else \
        S.stack_samples(comps, shared)
    comp = S.add_sample_fields(_finish(comp, first, relative, parts), fields)
    outputs = [write_tsv(comp, f"{out}.composition.tsv")]
    names_warning = None if args.groups else warn_stored_names(ds, first.layers)
    summ = None
    if args.top_factors:           # only with --pool-samples
        genes = _top_genes(ds, first.layers, args.with_genes) if args.with_genes else None
        summ = S.composition_summary(comp, None, top=args.top_factors, genes=genes, n_genes=args.with_genes or 5)
        outputs.append(write_tsv(summ, f"{out}.summary.tsv"))
    how = f"pooled as {args.pool_samples}" if args.pool_samples else "one after the other"
    echo(f"composition  {ds.name}  Samples {', '.join(keys)} ({how})  ("
         f"{'hard K1' if args.hard else 'decode layers posterior-weighted over K1..K3'}"
         + (f", groups {args.groups}" if args.groups else "") + f"; route {many.route})")
    summary = []
    for smp, g in comp.groupby("sample", sort=False):
        rows = summarize(g)
        echo(f"  Sample {smp}")
        _echo_rows(rows)
        summary += [{"sample": str(smp), **r} for r in rows]
    if args.list_min is not None:
        outputs.append(_write_lists(comp, args, out))
    notes = {k: {**t.method, "empty_rois": t.miss, "layer_sources": t.comp.attrs.get("sources"), "group_map": t.maps,
                 "joins": t.df.attrs.get("joins") if t.df is not None else None,
                 **({"pool_duplicates_dropped": t.df.attrs["pool_duplicates_dropped"]}
                    if t.df is not None and t.df.attrs.get("pooled_rois") else {}), **_notes(t)}
             for k, t in got.items()}
    inputs = {k: t.inputs for k, t in got.items()}
    params = {"layers": first.layers, "hard": args.hard, "groups": args.groups, "samples": keys,
              **({"pool_samples": args.pool_samples} if args.pool_samples else {}), "layer_scope": scopes,
              "genes": next(iter(inputs.values())).get("genes"), "top_factors": args.top_factors,
              "with_genes": args.with_genes, "source": args.source, "route": many.route,
              "weights": "count" if args.hard else "count*P over K1..K3", **_new_params(args),
              "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(out, kind="composition", inputs=samples_inputs(ds, dss, keys, many.route, inputs),
                                  outputs=outputs, params=params, notes={"per_sample": notes})
    for o in outputs:
        echo(str(o))
    per = [{"sample": k, "total_count": num(t.comp.drop_duplicates("roi")["total_count"].sum()),
            "coverage": {lid: num(g["labeled_mass"].sum() / max(g["total_count"].sum(), 1e-300)) for lid, g in
                         t.comp.drop_duplicates(["roi", "layer"]).groupby("layer", sort=False)}} for k, t in got.items()]
    return {"dataset": ds.name, "samples": keys, "layers": first.layers, "hard": args.hard, "groups": args.groups,
            "route": many.route, "layer_scope": scopes, "pool_samples": args.pool_samples,
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
            "samples_without_rows": [k for k in keys if k not in got],
            "empty_rois": {k: t.miss for k, t in got.items() if t.miss}, "per_sample": per, "summary": summary,
            "names_warning": names_warning, **_new_params(args)}


def _check_options(args):
    """The stops for options that do not go together, before anything is read."""
    S.check_sample_args(args, args.pool)
    S.check_part_args(args)
    S._lite_user(S._comp.parse_relative, args.exclude_labels, args.within)
    given = S.selection_options(args) + S.sample_options(args) + (["--pool"] if args.pool else [])
    if args.seg_metrics and given:
        raise UserFixableError(f"--seg-metrics cannot be combined with {', '.join(given)}: it measures every molecule of "
                               "an ROI")
    if args.samples and not args.pool_samples:
        bad = [o for o, on in (("--top-factors", args.top_factors), ("--list-min", args.list_min is not None)) if on]
        if bad:
            raise UserFixableError(f"{', '.join(bad)} cannot be combined with --samples alone: they are lists of one "
                                   "table; add --pool-samples NAME, or run them on one Sample")
    if args.list_min is not None and not 0 <= args.list_min <= 1:
        raise UserFixableError("--list-min is a share between 0 and 1")


def run(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    if args.gene_sets or args.gene_set:
        return run_marker_shares(args, t0, out)
    if args.soft:
        raise UserFixableError("--soft applies to marker shares (--gene-sets / --gene-set); composition is "
                               "posterior-weighted by default (--hard for K1 only)")
    if args.with_genes is not None and not args.top_factors:
        raise UserFixableError("--with-genes adds genes to the --top-factors summary: add --top-factors N")
    if args.top_factors is not None and args.top_factors < 1:
        raise UserFixableError("--top-factors must be at least 1")
    if args.with_genes is not None and args.groups:
        raise UserFixableError("--with-genes names the marker genes of labels, not of label groups; drop one")
    _check_options(args)
    if args.samples:
        return run_samples(args, t0, out)
    ds, relative = None, {}
    if args.exclude_labels or args.within:      # their layers are checked before anything is read
        from cartoagent.dataset import open_from_args   # lazy: data layer
        ds = open_from_args(args)
        relative = S.relative_spec(ds, args, laymod.resolve_many(ds, args.layers))
    t = _table(args, ds, args.pool)
    ds, comp, df, inputs, method = t.ds, t.comp, t.df, t.inputs, t.method
    if comp is None:   # --dry-run
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
    layer_ids, maps, miss = t.layers, t.maps, t.miss
    if relative or S.selecting(args):
        comp = _finish(comp, t, relative, df.attrs.get("parts") if df is not None else None)
    path = write_tsv(comp, f"{out}.composition.tsv")
    names_warning = None if args.groups else warn_stored_names(ds, layer_ids)
    outputs = [path]
    seg, summ = None, None
    if args.seg_metrics:
        seg = seg_metrics(ds, df, inputs)
        outputs.append(write_tsv(seg, f"{out}.seg_metrics.tsv"))
    if args.top_factors:
        genes = _top_genes(ds, layer_ids, args.with_genes) if args.with_genes else None
        summ = S.composition_summary(comp, df, top=args.top_factors, genes=genes, n_genes=args.with_genes or 5,
                                     roi_genes=comp.attrs.get("n_genes"))
        outputs.append(write_tsv(summ, f"{out}.summary.tsv"))
    summary = summarize(comp)
    echo(f"composition  {ds.name}  sample {ds.sample}  ({'hard K1' if args.hard else 'decode layers posterior-weighted over K1..K3'}"
         + (f", groups {args.groups}" if args.groups else "") + f"; route {inputs['route']}, {method['method']})")
    _echo_rows(summary)
    for r in (summ.itertuples() if summ is not None else []):
        echo(f"  summary {r.roi:<12} {r.layer:<20} classified {r.classified_pct:.1f}%  UNASSIGNED "
             f"{r.unassigned_pct:.1f}%  {r.top_factors}")
    for r in (seg[seg["metric"] != "unsegmented_share_by_factor"].itertuples() if seg is not None else []):
        echo(f"  seg {r.roi:<12} {r.cell_layer:<20} {r.metric:<18} "
             + ("NA" if pd.isna(r.value) else f"{r.value:.4g}") + (f"  ({r.note})" if r.note else ""))
    params = {"layers": layer_ids, "hard": args.hard, "bbox": args.bbox, "groups": args.groups,
              "genes": inputs.get("genes"), "top_factors": args.top_factors, "with_genes": args.with_genes,
              "seg_metrics": args.seg_metrics, "source": args.source, "route": inputs["route"], **method,
              "weights": "count" if args.hard else "count*P over K1..K3", "elapsed_s": round(time.time() - t0, 2),
              **_new_params(args)}
    more = _notes(t)
    if args.pool and df is not None:
        more["pool_duplicates_dropped"] = df.attrs["pool_duplicates_dropped"]
    if args.list_min is not None:
        outputs.append(_write_lists(comp, args, out))
    prov = tools.write_provenance(out, kind="composition", inputs=inputs, outputs=outputs, params=params,
                                  notes={"joins": df.attrs.get("joins") if df is not None else None,
                                         "layer_sources": comp.attrs.get("sources"), "group_map": maps,
                                         "empty_rois": miss, **more})
    for o in outputs:
        echo(str(o))
    res = {"dataset": ds.name, "sample": ds.sample, "layers": layer_ids, "hard": args.hard,
           "groups": args.groups, "route": inputs["route"], "method": method["method"],
           "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
           "empty_rois": miss, "summary": summary, "names_warning": names_warning, **_new_params(args), **more}
    if summ is not None:
        res["top_factors"] = [{k: (num(v) if isinstance(v, float) else v) for k, v in r.items()}
                              for r in summ.to_dict("records")]
    if seg is not None:
        res["seg_metrics"] = [{"roi": str(r.roi), "cell_layer": r.cell_layer, "metric": r.metric,
                               "value": num(r.value)} for r in seg[seg["metric"] != "unsegmented_share_by_factor"]
                              .itertuples()]
    return res
