"""`cartoagent marker-ceiling`: the upper bound that one-label-per-unit annotations (cells or square bins) put on
the share of marker molecules in the matching class, next to a Layer's actual per-molecule share.

    cartoagent marker-ceiling DATASET -r ROI.geojson --gene-sets SETS.tsv --layer t12-f48 -o OUT

Writes OUT.ceiling.tsv (class unit unit_area_um2 share n_molecules matched kind n_units outside_share layer
sample dataset), OUT.ceiling.by-class.tsv (class sets genes match n_molecules, the share per unit, actual) and
OUT.ceiling.provenance.json. Definitions: cartoagent/ceiling.py. Draw with `cartoagent plot ceiling`.

Units: segmented cells when the molecules carry cell ids (cell area: the median polygon area of the cells
holding marker molecules, from the boundaries of --cell-model); without cell ids (Visium HD) cells come only from
a point-in-polygon join on a cell model's boundaries, else only square bins are used. Square bins of each side in
--bins (µm, expansion-corrected) on the Catalog's coordinate grid.
"""

import json
import logging
import time

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FC
from cartoagent import ceiling as CE, groups as G, layers as laymod, markershares as MS, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

DEFINITION = (
    "The ceiling is an upper bound for any one-label-per-unit annotation, given the marker classes: each unit (a "
    "segmented cell, or a square bin) gets the marker class that holds most of its marker molecules, and the "
    "ceiling of a class is the share of its marker molecules that then lie in units of that class. No clustering "
    "of the same units, at any resolution, can put more marker molecules in the matching class. The Layer's "
    "actual share (its hard top label K1 per molecule, matched when K1 is one of the class's matching labels) is "
    "reported alongside.")


def register(subparsers):
    p = subparsers.add_parser(
        "marker-ceiling",
        help="upper bound on marker molecules in the matching class for one-label-per-cell or per-bin annotations",
        description=DEFINITION + " Marker classes come from a gene-sets file (columns set, gene, match; sets that "
                                 "match the same labels of --layer form one class, a `class` column overrides). "
                                 "Writes OUT.ceiling.tsv (class unit unit_area_um2 share n_molecules matched kind "
                                 "n_units outside_share layer sample dataset; class 'all marker classes' pools "
                                 "them; kind oracle|actual; outside_share = marker count in no unit, or with no "
                                 "label for the Layer) and OUT.ceiling.by-class.tsv. Units: cells from the "
                                 "molecules' cell_id; on a platform without cell ids (Visium HD) cells only from "
                                 "a point-in-polygon join on a cell model's boundaries, else square bins only. "
                                 "Draw with `cartoagent plot ceiling`.",
        **FC.help_example("marker-ceiling"))
    add_dataset_args(p, positional=True)
    add_output_args(p)
    p.add_argument("--gene-sets", required=True, metavar="SETS.tsv",
                   help="gene-sets file (set, gene, match[, class]); every set needs a match for --layer (its "
                        "matching labels: 'LAYER:K,K', label or group names)")
    p.add_argument("--layer", "-l", required=True,
                   help="the Layer whose actual per-molecule share is reported and whose labels the match names "
                        "(e.g. a pixel-level LDA fit)")
    p.add_argument("--bins", default=",".join(f"{b:g}" for b in CE.DEFAULT_BINS), metavar="S,S",
                   help="sides of the square bins in tissue µm (default 2,4,6,8,10,12); bins lie on the "
                        "Catalog's coordinate grid. An empty value uses no bins")
    p.add_argument("--no-cells", action="store_true", help="square bins only, even when cells are available")
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="label groups file, so the match may name groups of --layer (a group = its member K)")
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm (clips the ROIs, or replaces them)")
    p.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    p.set_defaults(func=run)


def _bins(spec):
    try:
        out = [float(s) for s in str(spec or "").split(",") if s.strip()]
    except ValueError:
        raise UserFixableError(f"--bins needs sides in µm such as 2,4,6, got '{spec}'")
    if any(b <= 0 for b in out):
        raise UserFixableError("--bins sides must be positive")
    return list(dict.fromkeys(out))


def _expansion(ds):
    try:
        e = ds.expansion
        e = e() if callable(e) else e
        return float(e or 1.0)
    except Exception:   # noqa: BLE001 - a Dataset without the property: 1x
        return 1.0


def _roi_objs(args):
    from cartoagent import molecules as M
    regs = M.regions(args.roi, S.parse_bbox(args.bbox))
    return [r.roi for r in regs if r.roi is not None] or None


def _boundaries(ds, args, cid):
    from cartoagent import molecules as M
    return M.load_boundaries(ds, rois=_roi_objs(args), cell_model=cid, bbox=S.parse_bbox(args.bbox),
                             refresh=args.refresh)


def _median_area(bnd, ids, exp):
    """Median polygon area (tissue µm²) of the cells `ids`."""
    if bnd is None or not len(bnd):
        return np.nan
    b = bnd.drop_duplicates("cell_id")
    a = pd.Series(b["area"].to_numpy(dtype=float), index=b["cell_id"].astype(str).to_numpy())
    a = a.reindex(sorted(set(map(str, ids)))).dropna()
    return float(a.median()) / exp ** 2 if len(a) else np.nan


def cell_units(ds, mk, args, exp):
    """{unit, codes, area, how} for segmented cells, or None (with the reason logged)."""
    from cartoagent import molecules as M
    if args.no_cells:
        return None, "--no-cells"
    has = S.has_cell_id(mk)
    if has.any():
        ids = mk["cell_id"].astype(str).where(has, None).to_numpy(dtype=object)
        codes = CE.id_codes(ids)
        area, src = np.nan, None
        try:
            cid = ds.cell_entry(getattr(args, "cell_model", None))["id"]
            if ds.family(cid) == "square":
                raise UserFixableError(f"{cid} is a square-bin model")
            bnd = _boundaries(ds, args, cid)
            area, src = _median_area(bnd, set(ids[has]), exp), cid
        except (UserFixableError, AmbiguousError) as e:
            log.warning("cell areas unknown (%s): unit_area_um2 of cells is empty; pass --cell-model to choose the "
                        "boundaries", e)
        return {"unit": CE.CELLS, "codes": codes, "area": area, "how": "cell_id", "boundaries": src}, None
    try:
        cid = ds.cell_entry(getattr(args, "cell_model", None))["id"]
    except UserFixableError as e:
        return None, f"no cell ids and no cell model ({e})"
    fam = ds.family(cid)
    if fam == "square":
        return None, f"no cell ids and {cid} is a square-bin model"
    bnd = _boundaries(ds, args, cid)
    if bnd is None or not len(bnd):
        return None, f"no cell ids and no {cid} boundaries in the region"
    bnd = bnd.drop_duplicates("cell_id").reset_index(drop=True)
    rings = [json.loads(v) for v in bnd["vertices"]]
    _, idx, _ = M.assign_polygons(mk["x"].to_numpy(float), mk["y"].to_numpy(float), rings, np.arange(len(bnd)))
    ids = np.where(idx >= 0, bnd["cell_id"].astype(str).to_numpy()[np.clip(idx, 0, None)], None).astype(object)
    codes = CE.id_codes(ids)
    area = _median_area(bnd, set(ids[idx >= 0]), exp)
    log.info("cells from a point-in-polygon join on %s boundaries: %d of %d marker molecules in a cell", cid,
             int((idx >= 0).sum()), len(mk))
    return {"unit": CE.CELLS, "codes": codes, "area": area, "how": f"point in polygon ({cid} boundaries)",
            "boundaries": cid}, None


def run(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    if not args.roi and not args.bbox:
        raise UserFixableError("marker-ceiling needs the region: give -r ROI.geojson (repeatable) or --bbox")
    bins = _bins(args.bins)
    sets = MS.read_gene_sets(args.gene_sets)
    args.genes = ",".join(MS.all_genes(sets))
    ds, df, inputs = S.load_for(args, args.layer)
    if df is None:
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
    S.require_molecules(ds, df, inputs)
    lay = laymod.resolve(ds, args.layer)
    n = lay.n_labels or 0
    k1 = df[f"{lay.id}_K1"].to_numpy().astype(np.int64)
    n = max(n, int(k1.max()) + 1 if len(k1) else 0)
    lnames = {int(k): v for k, v in (lay.names or {}).items()}
    names = {k: lnames.get(k, str(k)) for k in range(n)}
    gmap = None
    if args.groups:
        groups = G.load_groups(args.groups)
        _, mp = groups.lookup(lay.id, names)
        gmap = {}
        for k, g in mp.items():
            gmap.setdefault(g, []).append(int(k))
    classes = CE.build_classes(sets, lay.id, names, groups=gmap)
    of_gene = {g: i for i, c in enumerate(classes) for g in c.genes}
    mk = CE.dedupe_rois(df[df["gene"].astype(str).isin(of_gene).to_numpy()]).reset_index(drop=True)
    cls = mk["gene"].astype(str).map(of_gene).to_numpy().astype(np.int64)
    cnt = mk["count"].to_numpy(dtype=float)
    exp = _expansion(ds)
    units, why = [], None
    cu, why = cell_units(ds, mk, args, exp)
    if cu is not None:
        units.append(cu)
    else:
        log.info("no cell units: %s; square bins only", why)
    x, y = mk["x"].to_numpy(float), mk["y"].to_numpy(float)
    for s in bins:
        units.append({"unit": CE.bin_unit(s), "codes": CE.bin_codes(x, y, s * exp), "area": s * s, "how": "grid"})
    if not units:
        raise UserFixableError(f"no units to compute the ceiling on ({why}); give --bins")
    tab = CE.ceiling_table(cls, cnt, classes, units, lay.id, mk[f"{lay.id}_K1"].to_numpy())
    tab["sample"], tab["dataset"] = ds.sample, ds.name
    wide = CE.by_class(tab, classes)
    p1 = write_tsv(tab, f"{out}.ceiling.tsv")
    p2 = write_tsv(wide, f"{out}.ceiling.by-class.tsv")
    echo(f"marker ceiling  {ds.name}  sample {ds.sample}  layer {lay.id}  ({len(classes)} classes, "
         f"{cnt.sum():,.0f} marker molecules)")
    show = [u["unit"] for u in units][:3]
    echo(f"  {'class':<28} " + " ".join(f"{u:>8}" for u in show) + f" {'actual':>8}")
    for d in wide.to_dict("records"):
        echo(f"  {d['class']:<28} " + " ".join(f"{d.get(u, np.nan) * 100:7.1f}%" for u in show)
             + f" {d['actual'] * 100:7.1f}%")
    params = {"layer": lay.id, "bins_um": bins, "expansion": exp, "gene_sets": args.gene_sets, "groups": args.groups,
              "units": [{k: v for k, v in u.items() if k != "codes"} for u in units], "no_cells_reason": why,
              "classes": [{"class": c.name, "sets": c.sets, "genes": c.genes, "match": sorted(c.ks)} for c in classes],
              "labels": "hard K1 for the Layer", "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(f"{out}.ceiling", inputs=inputs, outputs=[p1, p2], params=params,
                                  notes={"definition": DEFINITION, "joins": df.attrs.get("joins")})
    echo(str(p1))
    echo(str(p2))
    res = {"dataset": ds.name, "sample": ds.sample, "layer": lay.id, "outputs": [str(p1), str(p2)],
           "provenance": str(prov) if prov else None, "units": [u["unit"] for u in units],
           "classes": [c.name for c in classes]}
    res["by_class"] = [{k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in row.items()}
                       for row in pd.DataFrame(wide).to_dict("records")]
    return res
