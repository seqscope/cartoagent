"""Per-ROI summaries of the molecule table: composition, crosstab, pseudobulk (+ punkst/spatula checks).

All functions take the table from `molecules.load_molecules` (molecules extracted from a Catalog's
PMTiles: columns `count roi gene` and `<layer>_K1.._P3`; hard layers K1/P1 only; missing = K -1 / P 0).
`layers` arguments accept layer ids (resolved with `layers.resolve_many`) or Layer objects.

Weights per molecule and label slot i (i = 1..3, or 1 only with hard=True):
- soft (default): w_i = count * P_i for K_i >= 0 and P_i > 0
- hard:           w_1 = count for K1 >= 0 (P ignored)

- composition: mass(K) = sum of w_i over slots with K_i = K; fraction = mass / labeled mass;
  coverage = labeled mass / total count of the ROI.
- crosstab: joint(k, l) = sum over molecules of count * P_a(k) * P_b(l) over the top-k slots of both
  layers (hard: count * [K1_a = k][K1_b = l]). Only molecules labeled in both layers contribute.
  Row/column sums and the total are taken from the joint table itself (= punkst prob-dot),
  expected = rowsum * colsum / total, log2oe = log2((joint + 0.5) / (expected + 0.5)).
  log10p (-log10 p of punkst's 1-df chi-square on the 2x2 table [joint, row-joint; col-joint, rest])
  comes from `punkst tile-op --prob-dot` on an indexed TSV written from the same molecules
  (see `probdot_cross`), which works for every layer kind (decode, -cell, extra). The test is
  two-sided: log10p says how far the cell is from independence, log2oe gives the direction
  (> 0 enriched, < 0 depleted).
- composition and crosstab rows also carry `sample` and `dataset` (after the contract columns), so
  tables of several samples (whole-sample runs all name their ROI 'all') can be concatenated.
- pseudobulk: gene x K table of sum w_i (punkst/spatula `Feature 0..K-1` layout).
- pseudobulk_long: the same counts as rows roi K gene count, sorted by roi, K, count descending, gene
  (CartoScope Compare > Conditional order); with hard=True also p1_sum = sum count * P1 over the same
  molecules (the posterior-weighted variant, which does NOT reproduce CartoScope's roi1Count; see
  skills/compare-conditions/reference/cartoagent/cartoscope-conditional.md). Requested factors without molecules
  stay as one explicit row (gene '', count 0).
- pool_crosstab: crosstab tables of several Samples pooled: joints summed per (roi, K_a, K_b), then
  expected, log2oe (pseudocount 0.5), frac_of_a/b recomputed on the pooled joint (= a crosstab of the
  concatenated molecules); log10p and both_coverage are left NA for the caller.
- seg_metrics: segmentation measured per ROI from a '<cell>-cell' layer: unsegmented_share (count in no
  cell / total count), cells (distinct cell ids touching the ROI), cells_per_mm2, and the unsegmented share
  per top pixel factor (K1) of each decode layer. NA for square-bin models.
- composition_summary: one row per (roi, layer): the top labels as 'K:name=pct%' (pct = 100 * fraction of
  the classified mass), the classified and UNASSIGNED shares of the total count, and optionally the top
  genes of those labels (Dataset.top_genes).
- composition_punkst: the same composition table on the fic Route (a local Run directory, docs/adr/0010)
  without a molecule table: per decode Layer the marginals of `punkst tile-op --prob-dot` on its
  single-molecule `.bin` (an ROI: on its `--extract-region-geojson` extract), the total count from `<s>.tiled`
  (an ROI: its extract; the whole Sample: `<s>.tiled.features.tsv`). Decode Layers only, and only when every
  molecule has count 1 (molecules.unit_counts: a `.bin` record carries no count) and the `.bin` keeps at most
  the table's 3 slots; otherwise None and the caller sums the molecule table. A '<cell>-cell' Layer always
  needs the molecule table: the Run directory's cluster pseudobulk counts other molecules (on bull2024 rep1
  3,036,020 vs the 3,226,500 the leiden table labels), so the earlier analysis's whole-Sample shortcut is not ported.

Molecule tables come from either Route (molecules.choose_source): the Catalog's PMTiles or a Run directory's
FICTURE2 output. load_for takes --source (add_molecule_args) and records the concrete Route in the provenance
(dataset_inputs: Dataset.provenance_record under inputs.dataset).

Chosen molecules, parts and several Samples (composition, crosstab, pseudobulk): add_part_args and load_parts
(--mask, --mask-not, --by, on the molecule table, the molecules inside a hole of an ROI left out), add_samples_args,
for_sample and sample_fields (--samples, --pool-samples, --sample-fields), and relative_spec / add_relative
(composition --exclude-labels, --within). The steps on the tables are cartoagent-lite's (`cartoagent_lite.molecules`
restrict, split, outside_holes, pool_regions; `cartoagent_lite.composition` stack, pool_samples, share_names,
add_relative). Which Samples go together is checked by commands.crosstab.open_samples.

Reads that take the molecules inside a hole out load the ROI files with holes="left_out" (load_rois), so that the
warning that these molecules are counted is not printed.

Regions put together (--pool, --pool-samples): merge_rois counts a molecule in several ROIs of one Sample once, or with
--count-overlaps once per ROI, and says how many there are, in a warning and in the Record (notes `overlap`:
molecules_in_several_regions, counted). punkst's own sums of pooled ROIs do not tell that number; there say_overlap
gives the area in more than one ROI (shared_area_um2). Nothing is said when no ROIs overlap.

The hard counts of pseudobulk (each molecule counted once, for its top label) are `cartoagent_lite.region_counts.
counts`, the weights (slots), the composition table and its summary are `cartoagent_lite.composition`, and the
joint mass and the crosstab table (joint_matrix, crosstab) are `cartoagent_lite.crosstab`, kept once in
cartoagent-lite (docs/adr/0022-cartoagent-lite-is-the-base.md).
"""

import logging
import shutil
import struct
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import lite as _lite, tools
from cartoagent.errors import UserFixableError

_rc = _lite.load("region_counts", needs=("counts",))
_lm = _lite.load("molecules", needs=("parse_masks", "parse_by", "outside_holes", "restrict", "split", "merge_parts",
                                     "add_parts", "pool_regions", "overlap_text"))
_comp = _lite.load("composition", needs=("slots", "composition", "summary", "in_cell", "gene_mass", "add_relative",
                                         "stack", "pool_samples", "label_lists", "add_regions"))
_xt = _lite.load("crosstab", needs=("joint_matrix", "crosstab", "PSEUDO", "CROSSTAB_COLS", "read_prob_dot",
                                    "crosstab_from_prob_dot", "old_columns"))
_rs = _lite.load("roi_sums", needs=("read", "region_file", "Sums", "source_args"))
_pr = _lite.load("punkst_run", needs=("tiles2rois_args", "prob_dot_paired_args", "has_v016"))

log = logging.getLogger("cartoagent")

PSEUDO = _xt.PSEUDO               # log2oe pseudocount (0.5)
INDEX_MAGIC = b"XITSKNUP"         # punkst index header magic (tile_io.hpp IndexHeader)
TILE = 500


# ---------------------------------------------------------------- weights

def slots(df, lid, hard=False):
    """[(K int array, w float array)] per label slot of a layer (see module doc); w = 0 where missing. The sum is
    cartoagent-lite's (composition.slots)."""
    try:
        return _comp.slots(df, lid, hard)
    except _comp.CompositionError as e:
        raise UserFixableError(str(e)) from None


class _LiteLayer:
    """A Layer as cartoagent-lite's composition reads it: id, n_labels, names {K: name}, colors {K: hex}; each
    is looked up only when lite asks for it."""

    def __init__(self, lay):
        self._lay, self.id = lay, lay.id

    @property
    def n_labels(self):
        return self._lay.n_labels

    @property
    def names(self):
        return self._lay.names

    @property
    def colors(self):
        try:
            return dict(zip(self._lay.colors["K"].astype(int), self._lay.colors["hex"]))
        except Exception:   # noqa: BLE001  colors are cosmetic; never fail a table on them
            return {}


def _n_labels(lay, ks):
    """Label count of a layer: its declared n_labels, widened to the largest K seen."""
    n = lay.n_labels or 0
    kmax = max((int(k.max()) for k in ks if len(k)), default=-1)
    if kmax >= n:
        log.warning("%s: label %d >= n_labels %d; widening", lay.id, kmax, n)
        n = kmax + 1
    return n


def _names_colors(lay, n):
    names = lay.names or {}
    try:
        col = dict(zip(lay.colors["K"].astype(int), lay.colors["hex"]))
    except Exception:   # noqa: BLE001  colors are cosmetic; never fail a table on them
        col = {}
    return ([names.get(k, str(k)) for k in range(n)], [col.get(k, "#808080") for k in range(n)])


def _layers(ds, df, spec):
    """Layer objects for `spec` (ids or Layer objects; default: the table's layers), checked against df."""
    spec = spec if spec is not None else df.attrs.get("layers")
    if isinstance(spec, (list, tuple)) and spec and all(hasattr(s, "id") and hasattr(s, "kind") for s in spec):
        lays = list(spec)                      # already resolved (e.g. groups.group_layer)
    else:
        from cartoagent import layers as laymod   # lazy: data layer
        lays = laymod.resolve_many(ds, spec)
    for ly in lays:
        if f"{ly.id}_K1" not in df.columns:
            raise UserFixableError(f"molecule table has no columns for layer '{ly.id}'")
    return lays


def _identity(ds):
    """Sample identity columns of composition/crosstab rows."""
    return {"sample": getattr(ds, "sample", None), "dataset": getattr(ds, "name", None)}


# ---------------------------------------------------------------- composition

COMPOSITION_COLS = ["roi", "layer", "K", "name", "color", "mass", "n_molecules", "fraction", "coverage"]


def composition(ds, df, layers=None, hard=False):
    """Long table roi layer K name color mass n_molecules fraction coverage (+ total_count labeled_mass).
    One row per K in 0..n_labels-1 (zero mass included, so ROIs align); n_molecules = rows with K1 == K.
    The sums are cartoagent-lite's (composition.composition), for every kind of Layer."""
    lays = _layers(ds, df, layers)
    try:
        return _comp.composition(df, [_LiteLayer(ly) for ly in lays], hard=hard, identity=_identity(ds),
                                 note=log.warning)
    except _comp.CompositionError as e:
        raise UserFixableError(str(e)) from None


SUMMARY_COLS = _comp.SUMMARY_COLS


def composition_summary(comp, df=None, top=3, genes=None, n_genes=5, roi_genes=None):
    """One row per (roi, layer) of a composition table: top_factors = the `top` labels by mass as
    'K:name=pct%' joined by ' | ' (pct = 100 * fraction, i.e. of the classified mass; zero-mass labels left
    out), classified_pct = 100 * coverage and unassigned_pct = 100 - classified_pct (shares of the ROI's
    total count; UNASSIGNED = molecules the layer does not label), total_count, n_genes (distinct genes of
    the ROI in df, when given; else roi_genes {roi: n}, e.g. composition_punkst's attrs['n_genes']).
    genes: {layer: {K: [genes]}} (Dataset.top_genes) adds top_genes = 'K: g1,g2 | K: ..' for the same labels,
    n_genes genes each. cartoagent-lite's composition.summary."""
    return _comp.summary(comp, df, top=top, genes=genes, n_genes=n_genes, roi_genes=roi_genes)


# ---------------------------------------------------------------- composition on the fic Route (punkst prob-dot)

SLOTS = 3   # label slots of a molecule table (layers.k_cols): a .bin keeping more would weigh more mass


def _bin_topk(prefix):
    """Label slots per record of a punkst index (IndexHeader.topK, extern/punkst src/tile_io.hpp: offset 24; the
    high bit marks the packed 'n sets x t' form), or None when unreadable."""
    try:
        with open(f"{prefix}.index", "rb") as fh:
            b = fh.read(28)
    except OSError:
        return None
    if len(b) < 28 or b[:8] != INDEX_MAGIC:
        return None
    t, = struct.unpack("<I", b[24:28])
    return int(t & 0xFFFF) if t & (1 << 31) else int(t)


def punkst_composition_unavailable(ds, layers, regs):
    """None when composition_punkst can build the composition of these Layers (resolved) over these Regions
    (molecules.regions), else why not (text). Checks only: nothing is recorded for provenance."""
    from cartoagent import fic as ficmod, molecules as M   # lazy: data layer
    why = M.fic_unavailable(ds, [ly for ly in layers if ly.kind == "decode"])
    if why:
        return why
    if not M.unit_counts(ds):
        return "the tiled molecules do not all have count 1 (a .bin record carries no count)"
    for ly in layers:
        if ly.kind == "decode":
            pre = ds.pixel_decode(ly.model, record=False)
            if not ficmod.is_single_molecule(pre):
                return f"{ly.id}: the .bin is a pixel-mode decode (one record per pixel, not per molecule)"
            top = _bin_topk(pre)
            if top is None or top > SLOTS:
                return f"{ly.id}: the .bin keeps {top} labels per molecule (the molecule table keeps {SLOTS})"
        else:   # the cluster pseudobulk is not the '-cell' layer's molecules (module doc)
            return f"{ly.id}: a {ly.kind} Layer needs the molecule table"
    if ds.fic.features() is None:
        return f"no {ds.fic_sample}.tiled.features.tsv in {ds.fic.sdir}"
    return None


def _probdot_marginal(ds, reg, pre, did, refresh=False):
    """{K: mass} from `punkst tile-op --prob-dot` on a single-molecule decode `.bin` (the sum of its top-k
    posteriors per K), cached as fic.probdot.<decode id>.marginal.tsv in the region's cache folder. {} in dry-run.
    Ported from the earlier analysis code _probdot_marginal."""
    from cartoagent import molecules as M
    from cartoagent.tsv import read_tsv
    prefix = reg.dir(ds) / f"fic.probdot.{M.safe_name(did)}"

    def cmd(out):
        return ["punkst", "tile-op", "--prob-dot", "--in", pre, "--binary", "--out", out, "--prob-digits", 10,
                "--threads", tools.threads()]

    if not M._cached_run(cmd, prefix, exts=(".marginal.tsv", ".joint.tsv"), refresh=refresh, sources=[pre]):
        return {}
    m = read_tsv(f"{prefix}.marginal.tsv")
    if not len(m):
        return {}
    return dict(zip(m.iloc[:, 0].astype(int), m.iloc[:, 1].astype(float)))


def _features_total(path):
    """(total count, genes with count > 0) of a `<s>.tiled.features.tsv` (gene, count; no header)."""
    total, genes = 0.0, 0
    for ln in Path(path).read_text().splitlines():
        parts = ln.split("\t")
        try:
            c = float(parts[1])
        except (IndexError, ValueError):   # a header line
            continue
        total += c
        genes += c > 0
    return total, genes


def composition_punkst(ds, layers, regs, refresh=False):
    """Composition (COMPOSITION_COLS + total_count labeled_mass sample dataset) of decode Layers from `punkst tile-op
    --prob-dot` marginals on the fic Route, without a molecule table; None when punkst_composition_unavailable says
    why not. Whole Sample: prob-dot on each decode `.bin`, total = summed `<s>.tiled.features.tsv`. ROI: prob-dot on
    the `.bin`'s `--extract-region-geojson` extract, total from the `<s>.tiled` extract (the same cached extracts the
    molecule table of the fic Route uses). n_molecules is NA (a marginal is a mass; --from-molecules counts them).
    attrs: n_genes {roi: genes with molecules}, files (Run directory files read without a Dataset hook, for
    provenance_record), sources {layer: 'punkst prob-dot'}. Reads are recorded through the Dataset hooks. Ported
    from the earlier analysis code composition_punkst (without its cluster-pseudobulk '-cell' shortcut)."""
    from cartoagent import molecules as M
    if punkst_composition_unavailable(ds, layers, regs) is not None:
        return None
    whole = len(regs) == 1 and regs[0].roi is None
    tiled = ds.tiled_prefix()
    feats = ds.fic.features()
    files, sources, ngen, rows = [str(feats)] if whole else [], {}, {}, []
    for reg in regs:
        if whole:
            total, ngen[reg.name] = _features_total(feats)
        else:
            tx = M._tileop_extract(ds, reg, tiled, "fic.tiled", binary=False, refresh=refresh)
            if tx is None:   # dry-run
                continue
            t = M.read_table(f"{tx}.tsv", columns=["gene", "count"])
            total = float(t["count"].sum())
            ngen[reg.name] = int(t.loc[t["count"] > 0, "gene"].nunique())
        for ly in layers:
            pre = ds.pixel_decode(ly.model)
            src = M._tileop_extract(ds, reg, pre, f"fic.bin.{M.safe_name(ly.decode_id)}", binary=True,
                                    refresh=refresh)
            mk = _probdot_marginal(ds, reg, src, ly.decode_id, refresh) if src is not None else {}
            sources[ly.id] = "punkst prob-dot"
            n = max([ly.n_labels or 0] + [k + 1 for k in mk if k >= 0])
            mass = np.array([mk.get(k, 0.0) for k in range(n)])
            lab = mass.sum()
            names, colors = _names_colors(ly, n)
            rows.append(pd.DataFrame({
                "roi": reg.name, "layer": ly.id, "K": np.arange(n), "name": names, "color": colors,
                "mass": mass, "n_molecules": pd.array([pd.NA] * n, dtype="Int64"),
                "fraction": mass / lab if lab > 0 else np.nan,
                "coverage": lab / total if total > 0 else np.nan, "total_count": float(total), "labeled_mass": lab,
                **_identity(ds)}))
    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=COMPOSITION_COLS)
    out.attrs.update(n_genes=ngen, files=files, sources=sources)
    return out


# ---------------------------------------------------------------- sums per ROI in one punkst call (tiles2rois)

TILES2ROIS = "punkst tiles2rois"
T2R_EXTS = (".tsv", ".json", ".factor_counts.tsv", ".gene_factor_counts.tsv")


def roi_sums_unavailable(ds, layers, regs, route):
    """None when roi_sums can give the sums of these Layers (resolved) over these Regions on this Route, else why
    not (text). `punkst tiles2rois` (punkst v0.1.6) sums the molecules of an ROI by gene and factor for decode
    Layers on the pmtiles Route; everything else is summed from the molecule table."""
    if route != "pmtiles":
        return f"the {route} Route"
    if any(r.roi is None for r in regs):
        return "the whole Sample (no ROI outline)"
    for ly in layers:
        if ly.kind != "decode":
            return f"{ly.id}: a {ly.kind} Layer needs the molecule table"
    found = tools.find_binary("punkst")
    if not found or not _pr.has_v016(found, "tiles2rois"):
        return "punkst is older than v0.1.6 (tiles2rois cannot sum by factor)"
    return None


def pooled_region(regs, name):
    """One Region `name` for the union of several Regions with an outline; with more than one it keeps their ROIs as
    `pieces` for roi_sums."""
    from cartoagent import molecules as M, roi as roimod   # lazy: data layer
    if len(regs) == 1:
        return M.Region(name, regs[0].roi)
    reg = M.Region(name, roimod.union([r.roi for r in regs], name))
    reg.pieces = [r.roi for r in regs]
    return reg


def roi_sums(ds, layers, regs, refresh=False):
    """cartoagent-lite's roi_sums.Sums (genes per ROI; hard counts, posterior-weighted mass and totals per ROI,
    Layer and label, and per gene) of decode Layers over Regions with an outline, from `punkst tiles2rois` on the
    Sample's genes_all.pmtiles: one call per Region, cached in the Region's cache folder as t2r.<decode ids>.*.
    punkst decides which molecules are inside (corners and molecules on a 0.01 µm grid, the outline included,
    holes left out). The model names of the Sums are the Layer ids. None in dry-run. Runs the genes_all check and
    the label check of each ROI (molecules.check_export_labels) as the molecule table does. A Region with `pieces`
    (pooled_region) is given to punkst as its ROIs with --roi-pool-id: each molecule once, and faster than one outline
    with the corners of all of them (files t2rp.<decode ids>.*)."""
    from shapely.geometry import mapping
    from cartoagent import layers as laymod, molecules as M   # lazy: data layer
    gall = ds.genes_pmtiles()
    if gall is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    fields = laymod.molecule_fields(layers)
    M.check_genes_all(ds)
    decodes = [ly.decode_id for ly in layers]
    tag = "t2r." + "+".join(M.safe_name(d) for d in decodes)
    genes, fac, gf, files = {}, [], [], {}
    for reg in regs:
        d = reg.dir(ds)
        pieces = getattr(reg, "pieces", None)
        t2r = "t2rp" if pieces else "t2r"
        prefix, geo = d / tag.replace("t2r", t2r, 1), d / f"{t2r}.roi.geojson"
        if not tools.is_dry_run() and not geo.exists():
            try:
                _rs.region_file([(r.name, {"geometry": mapping(r.geom)}) for r in pieces] if pieces else
                                [("roi", {"geometry": mapping(reg.roi.geom)})], geo)
            except _rs.SumsError as e:
                raise UserFixableError(f"ROI {reg.name}: {e}") from None

        def cmd(out, geo=geo, pool_id="roi" if pieces else None):
            M.require_online(gall)
            args = _pr.tiles2rois_args(M.punkst_src(gall), geo, out, decodes, [int(ly.n_labels) for ly in layers],
                                       pool_id=pool_id, threads=tools.threads())
            return ["punkst", *_rs.source_args(args, fields=fields)]

        if not M._cached_run(cmd, prefix, exts=T2R_EXTS, refresh=refresh):
            continue   # dry-run
        one = _rs.read(prefix, {ly.decode_id: ly.id for ly in layers}, ["roi"])
        genes[reg.name] = one.genes.get("roi", {})
        fac.append(one.factors.assign(roi=reg.name))
        gf.append(one.gene_factors.assign(roi=reg.name))
        files[reg.name] = str(prefix)
        shares = {}
        for ly in layers:
            g = one.factors[one.factors["model"] == ly.id]
            if len(g):
                tot, un = float(g["total_count"].iloc[0]), float(g["unassigned_count"].iloc[0])
                shares[ly.decode_id] = (tot - un, tot)
        M.check_export_labels(ds, f"{prefix}.factor_counts.tsv", shares)
    if tools.is_dry_run():
        return None
    return _rs.Sums([r.name for r in regs], genes, pd.concat(fac, ignore_index=True),
                    pd.concat(gf, ignore_index=True), "tiles2rois", files)


def composition_tiles2rois(ds, layers, regs, hard=False, refresh=False, add_as=None):
    """Composition (COMPOSITION_COLS + total_count labeled_mass sample dataset) of decode Layers over ROIs from
    roi_sums, without a molecule table; None in dry-run. An ROI without molecules has no rows. attrs: n_genes
    {roi: genes with molecules}, sources {layer: 'punkst tiles2rois'}, layers. add_as: add the sums of all ROIs up as
    one region of that name (a molecule in several ROIs counts once per ROI)."""
    sums = roi_sums(ds, layers, regs, refresh=refresh)
    if sums is None:
        return None
    if add_as:
        sums = _comp.add_regions(sums, add_as)
    comp = _comp.composition_from_sums(sums, [_LiteLayer(ly) for ly in layers], hard=hard, identity=_identity(ds),
                                       note=log.warning)
    comp.attrs.update(sources={ly.id: TILES2ROIS for ly in layers}, layers=[ly.id for ly in layers])
    return comp


def pseudobulk_tiles2rois(ds, layer, regs, hard=False, refresh=False):
    """({roi: DataFrame gene, 0..n-1}, Sums) of one decode Layer over ROIs from roi_sums: hard counts (hard, or a
    Layer with one label per molecule), else the posterior-weighted sum over K1..K3; the genes observed in the ROI,
    sorted. An ROI without molecules is left out. (None, None) in dry-run."""
    sums = roi_sums(ds, [layer], regs, refresh=refresh)
    if sums is None:
        return None, None
    value = "hard_count" if hard or layer.hard else "soft_mass"
    return {r: sums.gene_table(r, layer.id, value, layer.n_labels) for r in sums.regions if sums.total(r) > 0}, sums


# ---------------------------------------------------------------- two decode Layers joined by punkst (prob-dot)

PROBDOT_PAIRED = "punkst tile-op --prob-dot --prob-dot-paired on the genes PMTiles"
PD_EXTS = (".0v1.cross.tsv", ".coverage.tsv")


def crosstab_punkst_unavailable(ds, la, lb, regs, route):
    """None when crosstab_punkst can give the crosstab of these two Layers (resolved) over these Regions, else why
    not (text): two decode Layers, ROIs with an outline, the pmtiles Route and punkst v0.1.6."""
    why = roi_sums_unavailable(ds, [la, lb], regs, route)
    if why:
        return why
    if not _pr.has_v016(tools.find_binary("punkst"), "tile-op"):
        return "punkst is older than v0.1.6 (tile-op has no --prob-dot-paired)"
    return None


def crosstab_punkst(ds, la, lb, regs, refresh=False):
    """Crosstab (CROSSTAB_COLS + total both_coverage sample dataset) of two decode Layers over ROIs from punkst
    itself: one `tile-op --prob-dot --prob-dot-paired --geojson ROI` call per Region on the Sample's genes_all.pmtiles
    (cached in the Region's cache folder as pd.<a>+<b>.*), no molecule table. joint is punkst's sum of count x P_a
    x P_b over the stored ranks, log10p its two-sided 1-df chi-square of each pair and log2fc its log2 fold change
    (log2 of observed over expected);
    both_coverage = molecules labelled in both / molecules of the ROI. punkst decides which molecules are inside
    (as tiles2rois). The rows and the other columns are cartoagent-lite's (crosstab.crosstab_from_prob_dot). None
    in dry-run. An ROI without molecules has no rows."""
    from shapely.geometry import mapping
    from cartoagent import layers as laymod, molecules as M   # lazy: data layer
    gall = ds.genes_pmtiles()
    if gall is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    fields = laymod.molecule_fields([la, lb])
    M.check_genes_all(ds)
    tag = f"pd.{M.safe_name(la.decode_id)}+{M.safe_name(lb.decode_id)}"
    tables = {}
    for reg in regs:
        d = reg.dir(ds)
        prefix, geo = d / tag, d / "t2r.roi.geojson"
        if not tools.is_dry_run() and not geo.exists():
            try:
                _rs.region_file([("roi", {"geometry": mapping(reg.roi.geom)})], geo)
            except _rs.SumsError as e:
                raise UserFixableError(f"ROI {reg.name}: {e}") from None

        def cmd(out, geo=geo):
            M.require_online(gall)
            args = _pr.prob_dot_paired_args(M.punkst_src(gall), la.decode_id, lb.decode_id, int(la.n_labels),
                                            int(lb.n_labels), out, roi_file=geo, threads=tools.threads())
            return ["punkst", *_rs.source_args(args, fields=fields)]

        if M._cached_run(cmd, prefix, exts=PD_EXTS, refresh=refresh):
            tables[reg.name] = _xt.read_prob_dot(prefix)
    if tools.is_dry_run():
        return None
    ct, _summ = _xt.crosstab_from_prob_dot(tables, _LiteLayer(la), _LiteLayer(lb), identity=_identity(ds),
                                           note=log.warning)
    return ct


# ---------------------------------------------------------------- segmentation metrics

SEG_COLS = ["roi", "cell_layer", "metric", "layer", "K", "name", "value", "count", "area_um2", "note"]
SEG_NOTE_SQUARE = "square-bin model: squares tile the tissue, so 'unsegmented' does not apply"


def has_cell_id(df):
    """Boolean mask: the molecule's cell_id is a real id (molecules.NO_CELL lists the 'no cell' values).
    cartoagent-lite's composition.in_cell."""
    return _comp.in_cell(df)


def in_cell(df, cell_layer):
    """Boolean mask: the molecule lies in a cell of `cell_layer` (a '-cell' layer id): it has a real cell id,
    or, for a table without cell ids (cell layers attached by point in polygon, e.g. Visium HD), the layer
    labels it (a molecule in a polygon without a cluster then counts as unsegmented)."""
    return has_cell_id(df) | (df[f"{cell_layer}_K1"].to_numpy() >= 0)


def seg_metrics(ds, df, cell_layer, factor_layers=(), areas=None, family=None):
    """Long table SEG_COLS (+ sample dataset) of segmentation measures per ROI for one '-cell' layer:
    - unsegmented_share: count of molecules in no cell / total count (count = the total);
    - cells: distinct cell ids among the ROI's molecules (cells touching the ROI; NA without cell ids);
    - cells_per_mm2: cells / ROI area (areas: {roi: µm²}; NA when unknown);
    - unsegmented_share_by_factor: per label K of each decode layer in factor_layers, the share of the
      count of molecules whose top pixel factor (K1) is K that lies in no cell (count = that factor's count).
    family 'square' (square-bin model): every value NA with a note. Hard K1 attribution throughout."""
    (cl,) = _layers(ds, df, [cell_layer])
    flays = _layers(ds, df, list(factor_layers)) if factor_layers else []
    square = (family or _family(ds, cl)) == "square"
    has_ids = bool(has_cell_id(df).any())
    areas = areas or {}
    rows = []
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        cnt = g["count"].to_numpy(dtype=float)
        tot = cnt.sum()
        inc = in_cell(g, cl.id)
        area = areas.get(str(roi_name))
        note = SEG_NOTE_SQUARE if square else ""
        base = {"roi": roi_name, "cell_layer": cl.id, "area_um2": area, "note": note}
        if square:
            share = ncell = dens = np.nan
        else:
            share = cnt[~inc].sum() / tot if tot > 0 else np.nan
            if has_ids:
                ncell = float(g["cell_id"].astype(str)[has_cell_id(g)].nunique())
            else:
                ncell = np.nan
                base["note"] = "no cell ids in the molecule table: cells not counted"
            dens = ncell / area * 1e6 if area and not np.isnan(ncell) else np.nan
        rows += [dict(base, metric="unsegmented_share", layer="", K=-1, name="", value=share, count=tot),
                 dict(base, metric="cells", layer="", K=-1, name="", value=ncell, count=tot),
                 dict(base, metric="cells_per_mm2", layer="", K=-1, name="", value=dens, count=tot)]
        for fl in flays:
            k1 = g[f"{fl.id}_K1"].to_numpy().astype(np.int64)
            n = _n_labels(fl, [k1])
            ok = k1 >= 0
            ftot = np.bincount(k1[ok], weights=cnt[ok], minlength=n)
            fout = np.bincount(k1[ok & ~inc], weights=cnt[ok & ~inc], minlength=n)
            names, _ = _names_colors(fl, n)
            for k in range(n):
                v = np.nan if square or ftot[k] <= 0 else fout[k] / ftot[k]
                rows.append(dict(base, metric="unsegmented_share_by_factor", layer=fl.id, K=k, name=names[k],
                                 value=v, count=ftot[k]))
    out = pd.DataFrame(rows, columns=SEG_COLS)
    for c, v in _identity(ds).items():
        out[c] = v
    return out


def _family(ds, lay):
    try:
        return ds.family(lay.model or lay.id)
    except Exception:   # noqa: BLE001  a stand-in layer or Dataset without families: not a square model
        return None


# ---------------------------------------------------------------- crosstab

CROSSTAB_COLS = _xt.CROSSTAB_COLS


def old_crosstab_columns(df):
    """A crosstab table with today's column names: a table written before 2026-12-03 calls log2fc log2or (the same
    number, log2 of observed over expected). cartoagent-lite's crosstab.old_columns."""
    return _xt.old_columns(df)


def joint_matrix(df, la, lb, na, nb, hard=False):
    """(na x nb) joint mass matrix (module doc). The sum is cartoagent-lite's (crosstab.joint_matrix)."""
    try:
        return _xt.joint_matrix(df, la.id, lb.id, na, nb, hard)
    except _comp.CompositionError as e:
        raise UserFixableError(str(e)) from None


def crosstab(ds, df, a, b, hard=False):
    """Long crosstab table (CROSSTAB_COLS + total both_coverage); log10p NA (see add_log10p).
    Rows: every (K_a, K_b) with K_a in the labels of A with mass and K_b likewise (dense block). The table is
    cartoagent-lite's (crosstab.crosstab), for every kind of Layer, plus the sample and dataset columns."""
    la, lb = _layers(ds, df, [a, b])
    try:
        return _xt.crosstab(df, _LiteLayer(la), _LiteLayer(lb), hard=hard, identity=_identity(ds),
                            note=log.warning)
    except _comp.CompositionError as e:
        raise UserFixableError(str(e)) from None


# ---------------------------------------------------------------- punkst prob-dot on a merged file

def write_indexed_tsv(prefix, x, y, sets):
    """Write <prefix>.tsv + .index readable by `punkst tile-op --in <prefix>` (TSV, float coords,
    regular 500 um tiles) with one result set per entry of `sets` = [(name, K (n, k), P (n, k))].
    The index layout follows extern/punkst/src/tile_io.hpp (IndexHeader 56 B, IndexEntryF 48 B)."""
    x, y = np.round(np.asarray(x, dtype=float), 3), np.round(np.asarray(y, dtype=float), 3)
    row, col = np.floor(y / TILE).astype(np.int64), np.floor(x / TILE).astype(np.int64)
    order = np.lexsort((col, row))
    cols = {"#x": np.char.mod("%.3f", x), "y": np.char.mod("%.3f", y)}
    for name, K, P in sets:
        for i in range(K.shape[1]):
            cols[f"{name}_K{i + 1}"] = K[:, i].astype(np.int64)
            cols[f"{name}_P{i + 1}"] = P[:, i].astype(float)
    tab = pd.DataFrame(cols).iloc[order]
    row, col, x, y = row[order], col[order], x[order], y[order]
    tsv = Path(f"{prefix}.tsv")
    with open(tsv, "w") as fh:
        fh.write("\t".join(tab.columns) + "\n")
    header_len = tsv.stat().st_size
    # line lengths per row, to get byte offsets of the tiles
    body = tab.to_csv(sep="\t", header=False, index=False, float_format="%.7g", lineterminator="\n")
    lens = np.fromiter((len(s) + 1 for s in body.split("\n")[:-1]), dtype=np.int64, count=len(tab))
    with open(tsv, "a") as fh:
        fh.write(body)
    ends = header_len + np.cumsum(lens)
    kvec = [K.shape[1] for _, K, _ in sets]
    if len(kvec) > 7 or max(kvec) > 15:
        raise UserFixableError("too many result sets for a punkst index")
    topk = sum(k << (4 * i) for i, k in enumerate(kvec))
    hdr = INDEX_MAGIC + struct.pack("<IiffIIII4f", 0, TILE, -1.0, -1.0, topk, 0, 0, 0,
                                    float(x.min()), float(x.max()), float(y.min()), float(y.max()))
    entries = []
    if len(tab):
        brk = np.nonzero((np.diff(row) != 0) | (np.diff(col) != 0))[0] + 1
        starts, stops = np.r_[0, brk], np.r_[brk, len(tab)]
        for s, e in zip(starts, stops):
            st = header_len if s == 0 else int(ends[s - 1])
            xs, ys = np.floor(x[s:e]).astype(np.int64), np.floor(y[s:e]).astype(np.int64)
            entries.append(struct.pack("<QQIiiiiii4x", st, int(ends[e - 1]), int(e - s),
                                       int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1,
                                       int(row[s]), int(col[s])))
    Path(f"{prefix}.index").write_bytes(hdr + b"".join(entries))
    return Path(prefix)


def _kp(g, lay, hard):
    """(K (n, k), P (n, k)) arrays of a layer for the merged prob-dot file (hard: K1 with P = 1)."""
    if hard or lay.hard:
        k = g[f"{lay.id}_K1"].to_numpy().astype(np.int64)[:, None]
        p = (k >= 0).astype(float) if hard else g[f"{lay.id}_P1"].to_numpy().astype(float)[:, None]
        return k, p
    K = np.column_stack([g[f"{lay.id}_K{i}"].to_numpy() for i in (1, 2, 3)]).astype(np.int64)
    P = np.column_stack([g[f"{lay.id}_P{i}"].to_numpy() for i in (1, 2, 3)]).astype(float)
    return K, P


def probdot_cross(g, la, lb, hard=False, workdir=None, keep=None):
    """punkst prob-dot cross table for one ROI's molecules: DataFrame K_a K_b Joint log10p log2fc (punkst's log2OR
    column: log2 of observed over expected).
    Writes the molecules labeled in both layers once each, with layer A's probabilities multiplied
    by `count` (so Joint is count-weighted like the Python joint; identical Joint and log10p to
    repeating each molecule `count` times, without blowing up VisiumHD UMI counts), as an indexed
    TSV with result sets a, b, then runs `tile-op --prob-dot`. log10p is two-sided (direction:
    log2oe). Returns None in dry-run mode. keep: copy the raw cross table here."""
    both = (g[f"{la.id}_K1"].to_numpy() >= 0) & (g[f"{lb.id}_K1"].to_numpy() >= 0)
    g = g[both]
    if not len(g):
        return pd.DataFrame(columns=["K_a", "K_b", "Joint", "log10p", "log2fc"])
    cnt = g["count"].to_numpy().astype(float)
    Ka, Pa = _kp(g, la, hard)
    Kb, Pb = _kp(g, lb, hard)
    Pa = Pa * cnt[:, None]          # count weight on layer A only: Joint = sum count * P_a * P_b
    tmp = Path(tempfile.mkdtemp(prefix="probdot.", dir=workdir))
    try:
        pre = write_indexed_tsv(tmp / "merged", g["x"].to_numpy(), g["y"].to_numpy(),
                                [("a", Ka, Pa), ("b", Kb, Pb)])
        tools.run(["punkst", "tile-op", "--prob-dot", "--in", pre, "--out", tmp / "pd",
                   "--prob-digits", 8, "--threads", tools.threads()])
        if tools.is_dry_run():
            return None
        f = tmp / "pd.0v1.cross.tsv"
        if not f.exists():
            return pd.DataFrame(columns=["K_a", "K_b", "Joint", "log10p", "log2fc"])
        if keep:
            shutil.copy(f, keep)
        from cartoagent.tsv import read_tsv
        t = read_tsv(f)
        return t.rename(columns={"K1": "K_a", "K2": "K_b", "log10pval": "log10p", "log2OR": "log2fc"})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def add_log10p(ct, df, ds, a, b, hard=False, workdir=None):
    """Fill ct.log10p from punkst prob-dot per ROI; returns {roi: max relative |Joint diff|}."""
    la, lb = _layers(ds, df, [a, b])
    check = {}
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        pd_t = probdot_cross(g, la, lb, hard, workdir)
        if pd_t is None:
            continue
        sel = ct["roi"] == roi_name
        key = pd.MultiIndex.from_arrays([ct.loc[sel, "K_a"], ct.loc[sel, "K_b"]])
        pk = pd.MultiIndex.from_arrays([pd_t["K_a"].astype(int), pd_t["K_b"].astype(int)])
        lp = pd.Series(pd_t["log10p"].to_numpy(), index=pk)
        jt = pd.Series(pd_t["Joint"].to_numpy(), index=pk)
        ct.loc[sel, "log10p"] = lp.reindex(key).to_numpy()
        if "log2fc" in pd_t.columns and "log2fc" in ct.columns:   # punkst's log2 fold change of the same test
            ct.loc[sel, "log2fc"] = pd.Series(pd_t["log2fc"].to_numpy(), index=pk).reindex(key).to_numpy()
        ours = ct.loc[sel, "joint"].to_numpy()
        theirs = jt.reindex(key).fillna(0).to_numpy()
        missing = len(pk.difference(key))
        big = ours > 1e-6 * max(ours.max(initial=0), 1)
        rel = np.abs(ours - theirs)[big] / ours[big]
        check[roi_name] = {"max_rel_diff": float(rel.max(initial=0)), "punkst_cells": len(pd_t),
                           "punkst_cells_not_in_table": int(missing)}
        lvl = logging.WARNING if check[roi_name]["max_rel_diff"] > 1e-4 or missing else logging.INFO
        log.log(lvl, "%s: punkst prob-dot Joint vs Python joint: max rel diff %.2e over %d cells",
                roi_name, check[roi_name]["max_rel_diff"], int(big.sum()))
    return check


def pool_crosstab(tables, sample=None):
    """Pool crosstab tables (CROSSTAB_COLS, e.g. one per Sample) per (roi, layer_a, K_a, layer_b, K_b): joints
    summed, then the dense block of labels with pooled mass, expected = rowsum * colsum / total, log2oe with
    pseudocount PSEUDO, frac_of_a / frac_of_b recomputed. Equal to `crosstab` on the concatenated molecules.
    log10p and both_coverage are NA (they need the molecules: add_log10p). sample: the `sample` value of the
    pooled rows (default 'pooled:<s1>+<s2>..'). Names and colours: the first table that has the label. A table
    written before 2026-12-03 is read with its column log2or as log2fc (old_crosstab_columns)."""
    df = pd.concat([old_crosstab_columns(t) for t in tables], ignore_index=True)
    if df.empty:
        return pd.DataFrame(columns=CROSSTAB_COLS)
    if sample is None:
        sample = "pooled:" + "+".join(sorted(df["sample"].astype(str).unique())) if "sample" in df else "pooled"
    keys = ["roi", "layer_a", "K_a", "layer_b", "K_b"]
    first = {}
    for side in ("a", "b"):
        cols = [c for c in (f"name_{side}", f"color_{side}") if c in df.columns]
        first[side] = df.groupby(f"K_{side}")[cols].first() if cols else None
    out = []
    for (roi, la, lb), g in df.groupby(["roi", "layer_a", "layer_b"], sort=False):
        j = g.groupby(["K_a", "K_b"])["joint"].sum()
        J = j.unstack(fill_value=0.0)
        rs, cs = J.sum(axis=1), J.sum(axis=0)
        J = J.loc[rs[rs > 0].index, cs[cs > 0].index]
        rs, cs, tot = J.sum(axis=1), J.sum(axis=0), float(J.to_numpy().sum())
        t = J.stack().rename("joint").reset_index()
        ra, cb = t["K_a"].map(rs).to_numpy(float), t["K_b"].map(cs).to_numpy(float)
        exp = ra * cb / tot if tot > 0 else np.zeros(len(t))
        t = t.assign(roi=roi, layer_a=la, layer_b=lb, expected=exp,
                     log2oe=np.log2((t["joint"].to_numpy() + PSEUDO) / (exp + PSEUDO)),
                     frac_of_a=t["joint"].to_numpy() / ra, frac_of_b=t["joint"].to_numpy() / cb,
                     log10p=np.nan, total=tot, both_coverage=np.nan, sample=sample,
                     dataset=g["dataset"].iloc[0] if "dataset" in g else None)
        for side in ("a", "b"):
            if first[side] is not None:
                for c in first[side].columns:
                    t[c] = t[f"K_{side}"].map(first[side][c])
        out.append(t)
    res = pd.concat(out, ignore_index=True)
    lead = [c for c in CROSSTAB_COLS + ["total", "both_coverage", "sample", "dataset", "color_a", "color_b"]
            if c in res.columns]
    return res[lead + [c for c in res.columns if c not in lead and c not in keys]]


# ---------------------------------------------------------------- pseudobulk

def _p1_slot(g, lid):
    """[(K1, count * P1)]: the hard (K1) attribution weighted by the top posterior (pseudobulk p1=True)."""
    k = g[f"{lid}_K1"].to_numpy().astype(np.int64)
    w = np.where(k >= 0, g["count"].to_numpy(dtype=float) * g[f"{lid}_P1"].to_numpy(dtype=float), 0.0)
    return [(np.where(k >= 0, k, -1), w)]


def pseudobulk(ds, df, layer, hard=False, p1=False):
    """{roi: DataFrame gene, 0..n-1} (soft or hard counts, genes observed in the ROI, sorted).
    p1=True: sum of count * P1 over the molecules whose K1 is the label (the posterior-weighted variant of
    the hard counts; p1_sum of pseudobulk_long)."""
    (ly,) = _layers(ds, df, [layer])
    n = _n_labels(ly, [k for k, _ in slots(df, ly.id)])
    out = {}
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        if hard and not p1:   # each molecule once, for its top label: lite's counts (n is wide enough already)
            out[roi_name] = _rc.counts(g, f"{ly.id}_K1", n)
            continue
        # the weighted sum per gene and label is lite's (composition.gene_mass)
        out[roi_name] = _comp.gene_mass(g, _p1_slot(g, ly.id) if p1 else slots(g, ly.id, hard), n)
    return out


PSEUDOBULK_LONG_COLS = ["roi", "K", "gene", "count"]


def parse_factors(spec, n=None):
    """'3,7' (or a list) -> sorted unique ints; with n, each must be a label of the layer (0..n-1)."""
    if spec is None or spec == "":
        return None
    items = spec.split(",") if isinstance(spec, str) else list(spec)
    try:
        ks = sorted({int(str(x).strip()) for x in items if str(x).strip()})
    except ValueError:
        raise UserFixableError(f"--factors takes a comma list of label numbers, got '{spec}'") from None
    if n is not None:
        bad = [k for k in ks if not 0 <= k < n]
        if bad:
            raise UserFixableError(f"--factors {','.join(map(str, bad))}: not a label of this layer (0..{n - 1})")
    return ks


def pseudobulk_long(ds, df, layer, hard=False, factors=None, min_count=0, pbs=None, rois=None, p1s=None):
    """Long pseudobulk: DataFrame roi K gene count (+ p1_sum with hard=True), one row per (roi, K, gene) with
    count > 0. Rows sorted by roi, K, count descending, gene (CartoScope Compare > Conditional order). Each
    ROI is counted on its own rows of the molecule table (load_molecules repeats a molecule once per ROI
    that contains it), so overlapping ROIs both count a shared molecule. factors: keep only these labels;
    a requested label without molecules in an ROI is one explicit row (gene '', count 0). min_count: drop
    genes whose ROI total over all labels is below it (as filter_min_count). pbs: precomputed
    pseudobulk(ds, df, layer, hard) to reuse. rois: every requested ROI name; with factors, an ROI without
    molecules also gets its explicit empty rows. p1s: with pbs and hard, the pseudobulk(..., p1=True) that goes with
    them; df is then not read (None: tables already added up over Samples)."""
    cols = PSEUDOBULK_LONG_COLS + (["p1_sum"] if hard else [])
    if df is None:
        p1s = p1s or {}
        n_all = max((t.shape[1] - 1 for t in pbs.values()), default=0)
    else:
        (ly,) = _layers(ds, df, [layer])
        pbs = pbs if pbs is not None else pseudobulk(ds, df, ly, hard=hard)
        p1s = pseudobulk(ds, df, ly, hard=True, p1=True) if hard else {}
        n_all = _n_labels(ly, [k for k, _ in slots(df, ly.id)])
    empty = pd.DataFrame({"gene": pd.Series(dtype=str), **{str(k): pd.Series(dtype=float) for k in range(n_all)}})
    pbs = dict(pbs)
    if factors is not None:
        for r in rois or []:
            pbs.setdefault(r, empty)
    rows = []
    for roi in sorted(pbs, key=str):
        wide, _ = filter_min_count(pbs[roi], min_count)
        n = wide.shape[1] - 1
        ks = parse_factors(factors, n) if factors is not None else list(range(n))
        p1 = p1s[roi].set_index("gene") if hard and roi in p1s else None
        for k in ks:
            c = wide[str(k)].to_numpy(dtype=float)
            nz = c > 0
            if not nz.any():
                if factors is not None:
                    rows.append(pd.DataFrame([[str(roi), k, "", 0.0] + ([0.0] if hard else [])], columns=cols))
                continue
            t = pd.DataFrame({"roi": str(roi), "K": k, "gene": wide["gene"].to_numpy()[nz], "count": c[nz]})
            if hard:
                t["p1_sum"] = p1.loc[t["gene"], str(k)].to_numpy(dtype=float)
            rows.append(t.sort_values(["count", "gene"], ascending=[False, True], kind="stable"))
    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=cols)
    out["K"] = out["K"].astype(int)
    return out[cols]


def filter_min_count(pb, min_count):
    """Drop genes whose row total < min_count. Returns (table, n_dropped)."""
    if not min_count:
        return pb, 0
    keep = pb.iloc[:, 1:].sum(axis=1) >= min_count
    return pb[keep].reset_index(drop=True), int((~keep).sum())


def write_punkst_pseudobulk(pb, path):
    """Uncompressed `Feature 0..K-1` copy for `punkst de-chisq` / spatula diffexp-model-matrix."""
    t = pb.rename(columns={"gene": "Feature"})
    t.to_csv(path, sep="\t", index=False, float_format="%.6f")
    return path


def spatula_pseudobulk(tsv, prefix, n, hard=False, workdir=None, count_col="count", gene_col="gene"):
    """`spatula pseudobulk-from-decode` on a TSV with <prefix>_K1.. columns -> DataFrame gene 0..n-1
    (the '-1' column spatula adds for missing labels is dropped). None in dry-run."""
    tmp = Path(tempfile.mkdtemp(prefix="spatula.", dir=workdir))
    try:
        c = ["spatula", "pseudobulk-from-decode", "--tsv", tsv, "--colname-feature", gene_col,
             "--colname-count", count_col, "--n-factors", n, "--out", tmp / "pb.tsv"]
        for i in (1, 2, 3):
            use = i == 1 or not hard
            c += [f"--colname-K{i}", f"{prefix}_K{i}" if use else ""]
            c += [f"--colname-P{i}", f"{prefix}_P{i}" if use and not hard else ""]
        tools.run(c)
        if tools.is_dry_run():
            return None
        from cartoagent.tsv import read_tsv
        t = read_tsv(tmp / "pb.tsv")
        t = t.rename(columns={t.columns[0]: "gene"}).drop(columns=["-1"], errors="ignore")
        return t
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verify_pseudobulk(ds, df, layer, pbs, hard=False, workdir=None):
    """Cross-check Python pseudobulks against spatula pseudobulk-from-decode per ROI.
    Decode layers: spatula reads the base export (the genes PMTiles extract recorded in
    df.attrs["joins"] with how="base") with the decode columns, so the check also covers the extraction. Other layers: spatula reads the layer columns of the table.
    Returns {roi: {max_abs_diff, max_rel_diff, source}}."""
    (ly,) = _layers(ds, df, [layer])
    res = {}
    bases = {j["roi"]: j["source"] for j in df.attrs.get("joins", []) if j.get("how") == "base"}
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        ours = pbs[roi_name]
        n = ours.shape[1] - 1
        tmp = None
        gene_col = "gene"
        if ly.kind == "decode" and roi_name in bases:
            src, prefix = bases[roi_name], ly.decode_id
            from cartoagent.tsv import read_header
            hdr = read_header(src)
            gene_col = next((c for c in ("gene", "feature", "Feature") if c in hdr), "gene")
        else:
            tmp = Path(tempfile.mkdtemp(prefix="pbcheck.", dir=workdir))
            src, prefix = tmp / "t.tsv", ly.id
            g[["gene", "count"] + [c for c in ly.columns if c in g.columns]].to_csv(src, sep="\t", index=False)
        try:
            sp = spatula_pseudobulk(src, prefix, n, hard=hard or ly.hard, workdir=workdir, gene_col=gene_col)
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        if sp is None:
            continue
        a = ours.set_index("gene")
        b = sp.set_index("gene").reindex(index=a.index.union(sp["gene"]), columns=a.columns).fillna(0)
        a = a.reindex(b.index).fillna(0)
        d = (a - b).abs().to_numpy()
        res[roi_name] = {"max_abs_diff": float(d.max(initial=0)),
                         "max_rel_diff": float((d / np.maximum(a.abs().to_numpy(), 1e-9))[a.to_numpy() > 1].max(initial=0)),
                         "total_python": float(a.to_numpy().sum()), "total_spatula": float(b.to_numpy().sum()),
                         "source": str(src) if tmp is None else "molecule table"}
        log.info("%s: spatula pseudobulk-from-decode vs Python: max |diff| %.2e (rel %.2e), totals %.2f / %.2f",
                 roi_name, res[roi_name]["max_abs_diff"], res[roi_name]["max_rel_diff"],
                 res[roi_name]["total_python"], res[roi_name]["total_spatula"])
    return res


# ---------------------------------------------------------------- shared CLI plumbing

SOURCE_HELP = ("where to read the molecules from: auto (a local Run directory's FICTURE2 output when it has the "
               "files, else the Catalog's PMTiles), pmtiles (the Catalog's PMTiles; reproduces the public numbers), "
               "fic (only the FICTURE2 output; exit 4 when it is missing). The choice made is recorded in the "
               "provenance [auto]")


def add_source_arg(p, text=None):
    """--source auto|pmtiles|fic (molecules.SOURCES): the Route of the molecule (or hexagon, cell) reads; text
    replaces the help."""
    from cartoagent.molecules import SOURCES   # lazy: data layer
    p.add_argument("--source", choices=SOURCES, default="auto", help=text or SOURCE_HELP)


def add_molecule_args(p):
    """Options shared by composition / crosstab / pseudobulk / sankey (the molecule table, from the Catalog's PMTiles
    or a Run directory's FICTURE2 output)."""
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in um (clips the ROIs, or replaces them)")
    add_source_arg(p)
    p.add_argument("--hard", action="store_true", help="use K1 only with weight = count (default: "
                                                       "posterior-weighted over K1..K3)")
    p.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    p.add_argument("--genes", metavar="G1,G2|@FILE",
                   help="keep only these genes (a comma list, or @FILE with one gene per line; '#' starts a "
                        "comment). Every total, fraction and coverage is then over these genes only. An unknown "
                        "gene exits 4")


def parse_genes(spec):
    """--genes value -> list of genes (order kept, duplicates dropped), or None. '@FILE': one gene per line
    (commas and spaces also split; '#' starts a comment)."""
    if spec is None or not str(spec).strip():
        return None
    spec = str(spec).strip()
    if spec.startswith("@"):
        path = Path(spec[1:])
        if not path.is_file():
            raise UserFixableError(f"--genes {spec}: no such file")
        text = "\n".join(line.split("#", 1)[0] for line in path.read_text().splitlines())
    else:
        text = spec
    genes = [g for g in text.replace(",", " ").split() if g]
    if not genes:
        raise UserFixableError(f"--genes {spec}: no genes given")
    return list(dict.fromkeys(genes))


def parse_bbox(s):
    if not s:
        return None
    try:
        v = [float(x) for x in s.split(",")]
    except ValueError:
        v = []
    if len(v) != 4 or v[0] >= v[2] or v[1] >= v[3]:
        raise UserFixableError(f"--bbox must be xmin,ymin,xmax,ymax with min < max, got '{s}'")
    return v


def require_molecules(ds, df, inputs):
    """UserFixableError (exit 4) when no ROI holds a molecule: nothing to summarize."""
    if len(df):
        return
    names = ", ".join(r["name"] for r in inputs.get("rois", [])) or "all"
    try:
        bb = ds.bbox()
    except Exception:   # noqa: BLE001  the bbox only decorates the message
        bb = None
    where = f" (Sample bbox x {bb[0]:.0f}..{bb[2]:.0f}, y {bb[1]:.0f}..{bb[3]:.0f} um)" if bb else ""
    raise UserFixableError(f"no molecules of {ds.name}/{ds.sample} in ROI(s) {names}{where}; check the ROI "
                           "coordinates (um, the Sample's own frame) or the --bbox")


def missing_rois(inputs, present):
    """Names of requested ROIs with no molecules in the table (warned; they have no rows)."""
    seen = {str(r) for r in present}
    miss = [r["name"] for r in inputs.get("rois", []) if r["name"] not in seen]
    for r in miss:
        log.warning("ROI %s holds no molecules of this Sample: no rows for it (check the ROI's coordinates "
                    "against the Sample's bbox with `cartoagent info`)", r)
    return miss


def dataset_record(ds, route=None, files=None):
    """ds.provenance_record(route, files) (the Dataset part of a provenance: Access mode, Catalog, Route, Run
    directory files read, fingerprints, public copy), plus `name` (the Alias or id the command used). A stand-in
    Dataset without provenance_record gets {name, id, sample, catalog, route}. Call it after the reads."""
    rec_fn = getattr(ds, "provenance_record", None)
    if rec_fn is None:
        return {"name": getattr(ds, "name", None), "id": getattr(ds, "id", None),
                "sample": getattr(ds, "sample", None), "catalog": getattr(ds, "catalog_url", None), "route": route}
    return {"name": getattr(ds, "name", None), **rec_fn(route=route, files=files)}


def region_inputs(regs):
    """The provenance entry of molecules.regions: [{name, hash, file, area_um2}]."""
    return [{"name": r.name, "hash": r.key, "file": str(r.roi.source) if r.roi is not None and r.roi.source else None,
             "area_um2": float(r.roi.area) if r.roi is not None else None} for r in regs]


def dataset_inputs(ds, route, regs=None, genes=None, files=None):
    """Provenance inputs of a summary command: {dataset: dataset_record (route = the concrete Route), sample, model,
    route[, rois][, genes]}. Call it after the reads, so the Run directory files read are all listed."""
    inputs = {"dataset": dataset_record(ds, route, files), "sample": getattr(ds, "sample", None),
              "model": getattr(ds, "model", None), "route": route}
    if regs is not None:
        inputs["rois"] = region_inputs(regs)
    if genes:
        inputs["genes"] = genes
    return inputs


def load_for(args, layers, ds=None, rois=None, source=None, extra=None):
    """(ds, molecule table, provenance inputs) for a summary command; df is None in dry-run.
    ds: an opened Dataset (default: open_from_args(args)); rois: ROI specs in place of args.roi (e.g. one
    Sample's ROI when a command reads several Samples). --genes (args.genes) is checked against the
    Dataset's gene list (unknown genes exit 4) and filters the table. source: the Route (default args.source,
    else 'auto'; molecules.choose_source); the concrete Route is df.attrs['route'] and inputs['route'], and
    inputs['dataset'] is the Dataset's provenance record (dataset_inputs). extra: further columns of the platform's
    molecule table to keep (molecules.load_molecules extra_columns)."""
    from cartoagent import molecules as M
    from cartoagent.dataset import open_from_args
    # the options of cli.add_dataset_args: DATASET or --dataset, --sample, --model, --runbook, and --out (a
    # Runbook output path), so the Runbook's Aliases resolve
    ds = ds if ds is not None else open_from_args(args)
    regs = M.regions(args.roi if rois is None else rois, parse_bbox(args.bbox))
    roi_objs = [r.roi for r in regs if r.roi is not None] or None
    genes = M._check_genes(ds, parse_genes(getattr(args, "genes", None)))
    source = source or getattr(args, "source", None) or "auto"
    more = {"extra_columns": extra} if extra else {}
    df = M.load_molecules(ds, rois=roi_objs, layers=layers, genes=genes, refresh=args.refresh, source=source, **more)
    inputs = dataset_inputs(ds, df.attrs.get("route"), regs, genes)
    return ds, (None if tools.is_dry_run() else df), inputs


# ---------------------------------------------------------------- chosen molecules, parts of a region, several Samples

def add_part_args(p):
    """--mask, --mask-not and --by of composition / crosstab / pseudobulk (load_parts reads them)."""
    p.add_argument("--mask", action="append", default=[], metavar="LAYER:K,K",
                   help="keep only the molecules whose top label (K1) in LAYER is one of K, e.g. --mask "
                        "xeniumranger-cell:2 (molecules in cells of cluster 2). LAYER may be any layer of the Sample, "
                        "also one that is not in the table. Every total, fraction and coverage is then over the kept "
                        "molecules. Repeatable: a molecule must pass every --mask and --mask-not. K are the layer's own "
                        "labels, also with --groups")
    p.add_argument("--mask-not", action="append", default=[], metavar="LAYER:K,K",
                   help="leave out the molecules whose top label (K1) in LAYER is one of K, e.g. --mask-not "
                        "xeniumranger-cell:2. Molecules without a label in LAYER are kept. Repeatable")
    p.add_argument("--by", metavar="COLUMN[:CUT,CUT]", type=str.strip,
                   help="split every region by a property of the molecule: one block of rows per region and part. "
                        "COLUMN is in_cell (yes / no: the molecule has a cell id), gene (needs --genes), or a further "
                        "column of the platform's molecule table, e.g. overlaps_nucleus or nucleus_distance of a Xenium "
                        "Run directory (`extract --extra-columns` reads the same ones). Give cut points for a measured "
                        "value: nucleus_distance:0,5 makes the parts <0, 0..5 and >=5 (a value equal to a cut goes to "
                        "the upper part). Molecules without a value are the part NA. The `roi` of a block names region "
                        "and part; the columns region, by and part hold them apart. With --mask, --mask-not or --by the "
                        "molecules inside a hole of an ROI are left out; with --bbox the holes of a region are not "
                        "kept, on any route")


SAMPLES_HELP = ("several Samples of a Multi-sample dataset in one call: a comma list, or all. The rows of each Sample "
                "follow each other in one table (column `sample`). Give ROIs as -r SAMPLE=roi.geojson, or none for "
                "whole Samples")
POOL_SAMPLES_HELP = ("with --samples: add the Samples up into one table whose `sample` is NAME; the ROIs of all Samples "
                     "become one region, and a molecule in several ROIs of its Sample is counted once. Every layer used "
                     "must be fitted jointly over the Samples, or be the same external model in each (else exit 3)")


def add_samples_args(p, pool_help=None, samples_help=None):
    """--samples, --pool-samples, --count-overlaps, --sample-fields and --sample-sheet of composition / crosstab /
    pseudobulk."""
    p.add_argument("--samples", metavar="A,B|all", type=str.strip, help=samples_help or SAMPLES_HELP)
    p.add_argument("--pool-samples", metavar="NAME", type=str.strip, help=pool_help or POOL_SAMPLES_HELP)
    p.add_argument("--count-overlaps", action="store_true",
                   help="with --pool or --pool-samples: count a molecule that lies in several ROIs of one Sample once in "
                        "every ROI that holds it, so that the counts are the sum over the ROIs (default: once). When ROIs "
                        "overlap, the command says how much and which way was used")
    p.add_argument("--sample-fields", metavar="FIELD[,FIELD]",
                   help="with --samples: add these columns of the Sample sheet to every row, e.g. condition,donor. The "
                        "sheet is runbook.yaml `samples:` of the Dataset's Alias, or --sample-sheet")
    p.add_argument("--sample-sheet", metavar="TSV",
                   help="Sample sheet TSV (sample, fields..., basis) for --sample-fields, instead of runbook.yaml "
                        "`samples:`")


def _lite_user(fn, *a, **k):
    """fn(...) with the sentence of a lite stop (MoleculesError, CompositionError) as a UserFixableError."""
    try:
        return fn(*a, **k)
    except (_lm.MoleculesError, _comp.CompositionError) as e:
        raise UserFixableError(str(e)) from None


def selecting(args):
    """True when one of --mask, --mask-not and --by is given: the molecule table is read by load_parts."""
    return bool(getattr(args, "mask", None) or getattr(args, "mask_not", None) or getattr(args, "by", None))


def check_part_args(args):
    """The stops of add_part_args that need no Dataset: a text that cannot be read, and --by gene without --genes."""
    _lite_user(_lm.parse_masks, args.mask, args.mask_not)
    column, _ = _lite_user(_lm.parse_by, args.by)
    if column == _lm.GENE and not getattr(args, "genes", None):
        raise UserFixableError("--by gene makes one part per gene: name the genes with --genes")


def selection_options(args):
    """The options of add_part_args that are given, by name (for 'cannot be combined' and for the method text)."""
    return [o for o, v in (("--mask", getattr(args, "mask", None)), ("--mask-not", getattr(args, "mask_not", None)),
                           ("--by", getattr(args, "by", None))) if v]


def sample_options(args):
    """The options of add_samples_args that are given, by name."""
    return [o for o, v in (("--samples", args.samples), ("--pool-samples", args.pool_samples),
                           ("--sample-fields", args.sample_fields), ("--sample-sheet", args.sample_sheet)) if v]


def check_sample_args(args, pool=None):
    """The stops of add_samples_args that need no Dataset. pool: the value of the command's --pool."""
    if args.pool_samples and not args.samples:
        raise UserFixableError("--pool-samples adds up the --samples: give --samples A,B or all; for one Sample use "
                               "--sample")
    if args.sample_fields and not args.samples:
        raise UserFixableError("--sample-fields needs --samples")
    if args.sample_sheet and not args.sample_fields:
        raise UserFixableError("--sample-sheet is read for --sample-fields: name the columns to add")
    if args.sample_fields and args.pool_samples:
        raise UserFixableError("--sample-fields is not used with --pool-samples: a pooled row belongs to no single "
                               "Sample")
    if pool and args.pool_samples:
        raise UserFixableError("--pool merges the ROIs of one Sample; with --pool-samples the ROIs of the pooled "
                               "Samples are already merged into one table: drop --pool")
    if args.count_overlaps and not (pool or args.pool_samples):
        raise UserFixableError(f"{_lm.COUNT_OVERLAPS} {_lm.COUNT_OVERLAPS_NEEDS}: add --pool (or --samples with "
                               "--pool-samples NAME)")


def pool_option(args):
    """The option by which the ROIs are put together, as the user gave it: '--pool' or '--pool-samples'."""
    return getattr(args, "pooled_by", None) or ("--pool-samples" if getattr(args, "pool_samples", None) else "--pool")


def say_overlap(args, sample=None, molecules=0, area=0):
    """Warn that ROIs put together overlap, and how the molecules in several of them were counted. molecules: how many
    lie in more than one ROI; or area: the µm² in more than one ROI, where the number is not known. Returns the Record
    note `overlap`, None without an overlap. sample: the Sample, for one of several (default: the one of for_sample)."""
    if molecules:
        what = int(molecules) if float(molecules).is_integer() else molecules
        note = {"molecules_in_several_regions": what}
    elif area:
        size = f"{area:,.0f}" if area >= 10 else f"{area:.2g}"
        what, note = f"an area of {size} µm²", {"shared_area_um2": round(area, 4)}
    else:
        return None
    sample = sample or getattr(args, "in_sample", None)
    log.warning("%s%s", f"Sample {sample}, " if sample else "",
                _lm.overlap_text(pool_option(args), what, args.count_overlaps))
    return {**note, "counted": "once per region" if args.count_overlaps else "once"}


def merge_rois(df, name, args, sample=None):
    """(table, rows left out): the ROIs of one Sample's molecule table as one region `name`, for --pool and
    --pool-samples (lite molecules.pool_regions): a molecule in several ROIs once, or with --count-overlaps once per
    ROI. When ROIs overlap, say_overlap says so and attrs['overlap'] keeps it."""
    out, dropped, shared = _lm.pool_regions(df, name, per_region=args.count_overlaps)
    said = say_overlap(args, sample, molecules=shared)
    if said:
        out.attrs["overlap"] = said
    return out, dropped


def shared_area(regs):
    """The area in µm² that lies in more than one of the Regions (molecules.regions). Less than one square of punkst's
    0.01 µm grid is no overlap: outlines that touch."""
    import shapely
    geoms = np.array([r.roi.geom for r in regs if r.roi is not None], dtype=object)
    if len(geoms) < 2:
        return 0.0
    a, b = shapely.STRtree(geoms).query(geoms, predicate="intersects")
    both = shapely.intersection(geoms[a[a < b]], geoms[b[a < b]])
    area = float(shapely.union_all(both[shapely.area(both) > 0]).area)
    return area if area >= 1e-4 else 0.0


def load_rois(files, holes="counted"):
    """The Rois of ROI files (or Roi objects) for molecules.regions. holes="left_out": for a read that takes the
    molecules inside a hole out, so without the warning that they are counted (roi.load_rois)."""
    from cartoagent import roi as roimod   # lazy: data layer
    return [r for f in files or [] for r in ([f] if isinstance(f, roimod.Roi) else roimod.load_rois(f, holes=holes))]


def with_holes(files):
    """Whether one of the ROI files (or Roi objects) has a hole."""
    from cartoagent import roi as roimod   # lazy: data layer
    return any(roimod.has_holes(r.geom) for r in load_rois(files, holes="left_out"))


def holed_rois(rois, bbox=None):
    """The Rois with a hole, for a read that takes the molecules inside a hole out. With a bbox (a clip keeps the outer
    outline only) none, and a warning that these molecules are counted."""
    from cartoagent import roi as roimod   # lazy: data layer
    holed = [r for r in rois if roimod.has_holes(r.geom)]
    if holed and bbox:
        log.warning("%s: with --bbox the holes of a region are not kept, so the molecules inside them are counted",
                    ", ".join(r.name for r in holed))
        return []
    return holed


def mask_layers(ds, args):
    """[(layer id, {K}, keep)] of --mask and --mask-not with the ids of ds, and the Layers they name."""
    from cartoagent import layers as laymod   # lazy: data layer
    masks, lays = [], {}
    for name, ks, keep in _lite_user(_lm.parse_masks, getattr(args, "mask", None), getattr(args, "mask_not", None)):
        ly = laymod.resolve(ds, name)
        lays.setdefault(ly.id, ly)
        masks.append((ly.id, ks, keep))
    return masks, list(lays.values())


def _parse_by(ds, args):
    """(column, cuts, extra columns to read, order of the parts) of --by, checked against ds."""
    from cartoagent import molecules as M
    from cartoagent.dataset import canonical_layer_id
    column, cuts = _lite_user(_lm.parse_by, getattr(args, "by", None))
    if column is None:
        return None, [], None, None
    ids = ds.layer_ids()
    if column in ids or canonical_layer_id(column) in ids:
        raise UserFixableError(f"--by {column}: that is a layer. Cross two layers with cartoagent crosstab, or keep some "
                               f"of its labels with --mask {column}:K,K")
    if column == _lm.GENE:      # check_part_args: --genes is given
        return column, cuts, None, parse_genes(args.genes)
    return column, cuts, None if column == _lm.IN_CELL else M.parse_extra_columns([column]), None


class NothingKept(UserFixableError):
    """No molecule passes the masks (load_parts): a stop for one Sample, a Sample without rows for several."""


def _check_mask_labels(df, masks, lays, labels=None):
    """Stop for a K that is not a label of its layer; warn for a label no molecule has. labels: {layer id: the largest
    number of labels a Sample states} for one of several Samples, where an unknown K is a warning too."""
    n = {ly.id: (labels or {}).get(ly.id) or ly.n_labels or 0 for ly in lays}
    for lid, ks, keep in masks:
        k1 = df[f"{lid}_K1"].to_numpy()
        for k in sorted(ks):
            if (k1 == k).any() and k >= 0:
                continue
            text = _lm.mask_text(lid, {k}, keep)
            if 0 <= k < n[lid]:
                log.warning("%s: no molecule read has this label", text)
            elif k >= 0 and labels:     # another Sample's molecules may carry a label that no Catalog states
                log.warning("%s: no Sample states this label of %s (0..%d), and no molecule read here has it", text, lid,
                            n[lid] - 1)
            else:
                raise UserFixableError(f"{text}: not a label of {lid} (0..{n[lid] - 1})")


def load_parts(args, layers, ds=None, pool=None):
    """load_for for a table of chosen molecules: (ds, molecule table, inputs), the table None in dry-run. In this
    order: read the layers and the layers of the masks (and the column of --by); leave out the molecules inside a hole
    of an ROI, by the rule of `punkst tiles2rois` (lite molecules.outside_holes); keep the molecules that pass --mask
    and --mask-not; with `pool`, merge the ROIs into one region of that name (merge_rois: each molecule once, or with
    --count-overlaps once per ROI); split every region by --by. A clip by --bbox drops the holes of a region before
    this (molecules.regions), as everywhere.
    df.attrs: `layers` = the ids of `layers` only, `parts` {roi: (region, by, part)}, `empty_parts`, `empty_rois`
    (ROIs asked for that hold no kept molecule), `selection` {step: molecules}, `holes_left_out` (molecules; None when
    no region has a hole to test), `pool_duplicates_dropped`, `pooled_rois`, `overlap` (say_overlap's note)."""
    from cartoagent import layers as laymod, molecules as M, roi as roimod
    from cartoagent.dataset import open_from_args
    ds = ds if ds is not None else open_from_args(args)
    lays = laymod.resolve_many(ds, layers)
    masks, mlays = mask_layers(ds, args)
    column, cuts, extra, order = _parse_by(ds, args)
    rois = load_rois(args.roi, holes="left_out")
    holed = holed_rois(rois, args.bbox)
    ids = [ly.id for ly in lays]
    ds, df, inputs = load_for(args, ids + [ly.id for ly in mlays if ly.id not in ids], ds=ds, rois=rois, extra=extra)
    if df is None:
        return ds, None, inputs
    require_molecules(ds, df, inputs)
    attrs = dict(df.attrs)
    left = None
    if holed:
        keep, roi = np.ones(len(df), dtype=bool), df["roi"].astype(str).to_numpy()
        for r in holed:
            at = np.flatnonzero(roi == r.name)
            polys = [[np.asarray(ring.coords)[:, :2] for ring in (p.exterior, *p.interiors)]
                     for p in roimod.polygons(r.geom)]
            keep[at] = _lm.outside_holes(df["x"].to_numpy()[at], df["y"].to_numpy()[at], polys)
        left = float(df["count"].to_numpy(dtype=float)[~keep].sum())
        log.info("%s: %s molecules inside a hole left out", ", ".join(r.name for r in holed), f"{left:,.0f}")
        df = df[keep].reset_index(drop=True)
    _check_mask_labels(df, masks, mlays, getattr(args, "mask_labels", None))
    df, steps = _lite_user(_lm.restrict, df, masks)
    for step, n in steps.items() if masks else ():
        log.info("%s: %s molecules", step, f"{n:,.0f}")
    if not len(df):
        names = ", ".join(r["name"] for r in inputs.get("rois", [])) or "all"
        given = " ".join(_lm.mask_text(*m) for m in masks)
        raise NothingKept(f"no molecule of ROI(s) {names} passes {given}: nothing to sum" if masks else
                          f"every molecule of ROI(s) {names} lies in a hole: nothing to sum")
    empty = missing_rois(inputs, df["roi"].unique()) if rois else []
    dups, pooled = 0, None
    if pool:
        pooled = [str(r) for r in dict.fromkeys(df["roi"].astype(str))]
        df, dups = merge_rois(df, pool, args)
        attrs["overlap"] = df.attrs.get("overlap")
    parts, empty_parts = {}, []
    if column:
        df, parts, empty_parts = _lite_user(_lm.split, df, column, cuts, order)
        for part in empty_parts:
            log.info("%s holds no molecule: no rows for it", part)
    df.attrs = {**attrs, "layers": ids, "parts": parts, "empty_parts": empty_parts, "empty_rois": empty,
                "selection": steps, "holes_left_out": left, "pool_duplicates_dropped": dups, "pooled_rois": pooled}
    return ds, df, inputs


def merge_parts(args, tables):
    """The parts of several Samples as one {roi: (region, by, part)} in order (lite molecules.merge_parts)."""
    column, cuts = _lite_user(_lm.parse_by, getattr(args, "by", None))
    return _lm.merge_parts(tables, cuts, parse_genes(getattr(args, "genes", None)) if column == _lm.GENE else None)


def add_parts(table, parts):
    """The columns region, by and part at the end of a result table (lite molecules.add_parts)."""
    return _lm.add_parts(table, parts or {})


def selection_params(args):
    """The Record params of the options of add_part_args and of --count-overlaps: only those given."""
    out = {k: list(getattr(args, k)) for k in ("mask", "mask_not") if getattr(args, k, None)}
    if getattr(args, "by", None):
        out["by"], out["cuts"] = _lm.parse_by(args.by)
    if getattr(args, "count_overlaps", None):
        out["count_overlaps"] = True
    return out


def selection_notes(df):
    """The Record notes of a table: for one of load_parts the molecules after each step, the holes and the parts; for
    any table whose ROIs were put together and overlap, how many molecules lie in several ROIs and how they were
    counted (`overlap`, say_overlap)."""
    if df is None:
        return {}
    a, out = df.attrs, {}
    if "selection" in a:
        if len(a["selection"]) > 1:
            out["selection"] = a["selection"]
        if a["holes_left_out"] is not None:
            out["holes_left_out"] = a["holes_left_out"]
        if a["parts"]:
            out.update(parts=list(a["parts"]), empty_parts=a["empty_parts"])
    if a.get("overlap"):
        out["overlap"] = a["overlap"]
    return out


def sample_params(args):
    """The Record params of --sample-fields and --sample-sheet: only those given."""
    return {k: getattr(args, k) for k in ("sample_fields", "sample_sheet") if getattr(args, k)}


def stack_samples(tables, shared):
    """The composition tables of several Samples one after the other (lite composition.stack); shared: the layers whose
    labels mean the same in every Sample."""
    return _comp.stack(tables, shared)


def pool_samples(tables, name, shared, rois=None):
    """The composition tables of several Samples added up (lite composition.pool_samples)."""
    return _comp.pool_samples(tables, name, shared, rois)


def share_names(df, k, name, color):
    """One name and colour per label over several Samples (lite composition.share_names)."""
    return _comp.share_names(df, k, name, color)


def for_sample(args, key, rois, route, labels=None):
    """The arguments of a run on one Sample of --samples: its key, its ROIs (None: the whole Sample) and the Route all
    Samples are read by. labels: {layer id: number of labels} over all Samples, for the K of a mask. in_sample and
    pooled_by are for the words of say_overlap."""
    import argparse
    return argparse.Namespace(**{**vars(args), "sample": key, "roi": rois or None, "source": route, "samples": None,
                                 "pool_samples": None, "sample_fields": None, "sample_sheet": None,
                                 "mask_labels": labels, "in_sample": key, "pooled_by": pool_option(args)})


def sample_fields(ds, keys, fields, sheet=None):
    """{Sample key: {field: value}} of the Sample sheet (dataset.sample_metadata) for --sample-fields; exit 4 when one
    of the Samples asked for has no value of a field."""
    from cartoagent.dataset import sample_metadata   # lazy: data layer
    want = list(dict.fromkeys(f.strip() for f in str(fields).split(",") if f.strip()))
    if not want:
        raise UserFixableError("--sample-fields names no field")
    meta = sample_metadata(ds, sheet)
    if not meta:
        raise UserFixableError(f"{ds.name}: no Sample sheet for --sample-fields: add `samples:` to the Dataset's Alias "
                               "in runbook.yaml, or give --sample-sheet TSV (sample, fields..., basis)")
    for f in want:
        lacking = [k for k in keys if meta.get(k, {}).get(f) is None]
        if lacking:
            have = sorted(set.intersection(*({g for g, v in meta.get(k, {}).items() if v is not None} for k in keys))
                          - {"basis"})
            raise UserFixableError(f"Sample(s) {', '.join(lacking)} have no value of {f} in the Sample sheet (fields "
                                   f"every Sample asked for has: {', '.join(have) or 'none'})")
    return {k: {f: meta[k][f] for f in want} for k in keys}


def add_sample_fields(table, values):
    """The columns of sample_fields at the end of a table with a `sample` column; None: the table as it is."""
    if not values:
        return table
    table = table.copy()
    for f in next(iter(values.values())):
        if f in table.columns:
            raise UserFixableError(f"--sample-fields {f}: the table already has a column of that name; rename the "
                                   "field")
        table[f] = [values[str(s)][f] for s in table["sample"]]
    return table


def relative_spec(ds, args, lays):
    """{layer id: (option, {K})} of --exclude-labels and --within, with the ids of ds. lays: the Layers of the table;
    another layer is a stop."""
    from cartoagent import layers as laymod   # lazy: data layer
    named = {}
    for opt, specs in (("--exclude-labels", args.exclude_labels), ("--within", args.within)):
        for lid, ks in ((m[0], m[1]) for m in _lite_user(_lm.parse_masks, specs, (), (opt, opt))):
            lid = laymod.resolve(ds, lid).id
            if lid not in {ly.id for ly in lays}:
                raise UserFixableError(f"{opt} {lid}:..: {lid} is not one of the layers of the table "
                                       f"({', '.join(ly.id for ly in lays)}); add it to --layers")
            named.setdefault(opt, []).append(f"{lid}:{','.join(map(str, sorted(ks)))}")
    return _lite_user(_comp.parse_relative, named.get("--exclude-labels", []), named.get("--within", []))


def add_relative(comp, spec, groups=None, maps=None):
    """The columns fraction_rel and fraction_rel_of of a composition table (lite composition.add_relative). groups,
    maps: the label groups of the table and {layer: {K: group}}."""
    gm = {lid: {k: groups.index(g) for k, g in mp.items()} for lid, mp in (maps or {}).items()} if groups else None
    return _lite_user(_comp.add_relative, comp, spec, gm)
