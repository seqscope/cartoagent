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
  skills/compare-conditions/reference/cartoscope-conditional.md). Requested factors without molecules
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
  3,036,020 vs the 3,226,500 the leiden table labels), so miniagent's whole-Sample shortcut is not ported.

Molecule tables come from either Route (molecules.choose_source): the Catalog's PMTiles or a Run directory's
FICTURE2 output. load_for takes --source (add_molecule_args) and records the concrete Route in the provenance
(dataset_inputs: Dataset.provenance_record under inputs.dataset).
"""

import logging
import shutil
import struct
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import tools
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

PSEUDO = 0.5                      # log2oe pseudocount
INDEX_MAGIC = b"XITSKNUP"         # punkst index header magic (tile_io.hpp IndexHeader)
TILE = 500


# ---------------------------------------------------------------- weights

def slots(df, lid, hard=False):
    """[(K int array, w float array)] per label slot of a layer (see module doc); w = 0 where missing."""
    cnt = df["count"].to_numpy(dtype=float)
    if f"{lid}_K1" not in df.columns:
        raise UserFixableError(f"molecule table has no columns for layer '{lid}'")
    out = []
    for i in ((1,) if hard else (1, 2, 3)):
        kc, pc = f"{lid}_K{i}", f"{lid}_P{i}"
        if kc not in df.columns:
            break
        k = df[kc].to_numpy().astype(np.int64)
        if hard:
            w = np.where(k >= 0, cnt, 0.0)
        else:
            p = df[pc].to_numpy(dtype=float)
            w = np.where((k >= 0) & (p > 0), cnt * p, 0.0)
        out.append((np.where(w > 0, k, -1), w))
    return out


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
    One row per K in 0..n_labels-1 (zero mass included, so ROIs align); n_molecules = rows with K1 == K."""
    rows = []
    lays = _layers(ds, df, layers)
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        total = float(g["count"].sum())
        for ly in lays:
            sl = slots(g, ly.id, hard)
            n = _n_labels(ly, [k for k, _ in sl])
            mass = np.zeros(n)
            for k, w in sl:
                ok = k >= 0
                mass += np.bincount(k[ok], weights=w[ok], minlength=n)
            k1 = g[f"{ly.id}_K1"].to_numpy().astype(np.int64)
            nmol = np.bincount(k1[k1 >= 0], minlength=n)
            lab = mass.sum()
            names, colors = _names_colors(ly, n)
            rows.append(pd.DataFrame({
                "roi": roi_name, "layer": ly.id, "K": np.arange(n), "name": names, "color": colors,
                "mass": mass, "n_molecules": nmol, "fraction": mass / lab if lab > 0 else np.nan,
                "coverage": lab / total if total > 0 else np.nan, "total_count": total, "labeled_mass": lab,
                **_identity(ds)}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=COMPOSITION_COLS)


SUMMARY_COLS = ["roi", "layer", "top_factors", "classified_pct", "unassigned_pct", "total_count", "n_genes"]


def composition_summary(comp, df=None, top=3, genes=None, n_genes=5, roi_genes=None):
    """One row per (roi, layer) of a composition table: top_factors = the `top` labels by mass as
    'K:name=pct%' joined by ' | ' (pct = 100 * fraction, i.e. of the classified mass; zero-mass labels left
    out), classified_pct = 100 * coverage and unassigned_pct = 100 - classified_pct (shares of the ROI's
    total count; UNASSIGNED = molecules the layer does not label), total_count, n_genes (distinct genes of
    the ROI in df, when given; else roi_genes {roi: n}, e.g. composition_punkst's attrs['n_genes']).
    genes: {layer: {K: [genes]}} (Dataset.top_genes) adds top_genes = 'K: g1,g2 | K: ..' for the same labels,
    n_genes genes each."""
    ngen = ({str(r): int(g["gene"].nunique()) for r, g in df.groupby("roi", sort=False, observed=True)}
            if df is not None and len(df) else {str(k): v for k, v in (roi_genes or {}).items()})
    rows = []
    for (roi, lid), g in comp.groupby(["roi", "layer"], sort=False):
        t = g[g["mass"] > 0].sort_values(["mass", "K"], ascending=[False, True]).head(top)
        cov = float(g["coverage"].iloc[0]) if len(g) else float("nan")
        row = {"roi": roi, "layer": lid,
               "top_factors": " | ".join(f"{int(r.K)}:{r.name}={100 * r.fraction:.1f}%" for r in t.itertuples()),
               "classified_pct": 100 * cov, "unassigned_pct": 100 - 100 * cov,
               "total_count": float(g["total_count"].iloc[0]) if "total_count" in g else np.nan,
               "n_genes": ngen.get(str(roi), np.nan)}
        if genes is not None:
            gl = genes.get(lid) or {}
            row["top_genes"] = " | ".join(f"{int(r.K)}: {','.join(gl.get(int(r.K), [])[:n_genes])}"
                                          for r in t.itertuples())
        rows.append(row)
    cols = SUMMARY_COLS + (["top_genes"] if genes is not None else [])
    return pd.DataFrame(rows, columns=cols)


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
    Ported from miniagent summaries.py _probdot_marginal."""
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
    from miniagent summaries.py composition_punkst (without its cluster-pseudobulk '-cell' shortcut)."""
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


# ---------------------------------------------------------------- segmentation metrics

SEG_COLS = ["roi", "cell_layer", "metric", "layer", "K", "name", "value", "count", "area_um2", "note"]
SEG_NOTE_SQUARE = "square-bin model: squares tile the tissue, so 'unsegmented' does not apply"


def _no_cell():
    from cartoagent.molecules import NO_CELL   # lazy: data layer
    return NO_CELL


def has_cell_id(df):
    """Boolean mask: the molecule's cell_id is a real id (molecules.NO_CELL lists the 'no cell' values)."""
    if "cell_id" not in df.columns:
        return np.zeros(len(df), dtype=bool)
    return (df["cell_id"].notna() & ~df["cell_id"].astype(str).isin(_no_cell())).to_numpy()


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

CROSSTAB_COLS = ["roi", "layer_a", "K_a", "name_a", "layer_b", "K_b", "name_b", "joint", "expected",
                 "log2oe", "frac_of_a", "frac_of_b", "log10p"]


def joint_matrix(df, la, lb, na, nb, hard=False):
    """(na x nb) joint mass matrix (module doc)."""
    J = np.zeros(na * nb)
    paired = (df[f"{la.id}_K1"].to_numpy() >= 0) & (df[f"{lb.id}_K1"].to_numpy() >= 0)
    sb = slots(df, lb.id, hard)
    for ka, wa in slots(df, la.id, hard):
        for kb, wb in sb:
            ok = paired & (ka >= 0) & (kb >= 0)
            if not ok.any():
                continue
            # w_a * w_b / count = count * P_a * P_b (hard: count)
            cnt = df["count"].to_numpy(dtype=float)[ok]
            J += np.bincount(ka[ok] * nb + kb[ok], weights=wa[ok] * wb[ok] / cnt, minlength=na * nb)
    return J.reshape(na, nb)


def crosstab(ds, df, a, b, hard=False):
    """Long crosstab table (CROSSTAB_COLS + total both_coverage); log10p NA (see add_log10p).
    Rows: every (K_a, K_b) with K_a in the labels of A with mass and K_b likewise (dense block)."""
    la, lb = _layers(ds, df, [a, b])
    if la.id == lb.id:
        raise UserFixableError("--a and --b must be different layers")
    na = _n_labels(la, [k for k, _ in slots(df, la.id)])
    nb = _n_labels(lb, [k for k, _ in slots(df, lb.id)])
    names_a, _ = _names_colors(la, na)
    names_b, _ = _names_colors(lb, nb)
    out = []
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        J = joint_matrix(g, la, lb, na, nb, hard)
        rs, cs, tot = J.sum(1), J.sum(0), J.sum()
        both = (g[f"{la.id}_K1"].to_numpy() >= 0) & (g[f"{lb.id}_K1"].to_numpy() >= 0)
        cnt = g["count"].to_numpy(dtype=float)
        ia, ib = np.nonzero(rs > 0)[0], np.nonzero(cs > 0)[0]
        KA, KB = np.repeat(ia, len(ib)), np.tile(ib, len(ia))
        joint = J[KA, KB]
        exp = rs[KA] * cs[KB] / tot if tot > 0 else np.zeros(len(KA))
        out.append(pd.DataFrame({
            "roi": roi_name, "layer_a": la.id, "K_a": KA, "name_a": [names_a[k] for k in KA],
            "layer_b": lb.id, "K_b": KB, "name_b": [names_b[k] for k in KB], "joint": joint,
            "expected": exp, "log2oe": np.log2((joint + PSEUDO) / (exp + PSEUDO)),
            "frac_of_a": joint / rs[KA], "frac_of_b": joint / cs[KB], "log10p": np.nan,
            "total": tot, "both_coverage": cnt[both].sum() / cnt.sum() if cnt.sum() else np.nan,
            **_identity(ds)}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=CROSSTAB_COLS)


def pmtiles_crosstab(ds, source, regs, la, lb, workdir, pvalues=True):
    """Compute the existing crosstab columns for two models stored on the same molecule records."""
    from cartoagent import molecules as M
    from cartoagent.tsv import read_tsv
    from cartoagent.roi_cache import cached_roi, catalog_fields, pmtiles_fields

    M.check_genes_all(ds, warn_export_labels=False)
    source = M.punkst_src(source)
    fields = catalog_fields(la.config or {})
    if fields != catalog_fields(lb.config or {}):
        raise UserFixableError("The selected models specify different PMTiles fields")
    na, nb = int(la.n_labels), int(lb.n_labels)
    names_a, _ = _names_colors(la, na)
    names_b, _ = _names_colors(lb, nb)
    tables, present, cached = [], [], {}
    with tempfile.TemporaryDirectory(prefix="pmtiles-crosstab.", dir=workdir) as tmp:
        for i, reg in enumerate(regs):
            pre = Path(tmp) / str(i)
            geo = reg.geojson(ds) if reg.roi is not None else None
            hit = cached_roi(source, geo, [la, lb])
            if hit:
                cached[reg.name] = str(hit)
            else:
                M.require_online(source)
            input_args = (["--in", hit, "--binary"] if hit else
                          ["--pmtiles", source, "--pmtiles-factor-prefix", la.decode_id, lb.decode_id,
                           "--K", na, nb, *pmtiles_fields(fields)])
            cmd = ["punkst", "tile-op", *input_args,
                   "--prob-dot", "--prob-dot-paired", "--k2keep", 3, 3,
                   "--prob-digits", 12, "--threads", tools.threads(), "--out", pre]
            if geo is not None and not hit:
                cmd += ["--pmtiles-roi", geo]
            tools.run(cmd)
            coverage = read_tsv(f"{pre}.coverage.tsv").iloc[0]
            if coverage.total_count:
                present.append(reg.name)
            if (reg.roi is not None and coverage.total_count > 0
                    and coverage.both_count < M.GENES_ALL_WARN * coverage.total_count
                    and tools.punkst_supports("tiles2rois", "--roi-top-rank", "--roi-max-rank")):
                from cartoagent.roi_summaries import dataset_summary, model_summary
                factor_rows, _, _, checked_hit = dataset_summary(ds, source, [la, lb], [reg], tmp)
                shares = {}
                for layer in (la, lb):
                    _, _, total, assigned, _ = model_summary(
                        factor_rows, reg.name, layer.decode_id, int(layer.n_labels))
                    shares[layer.decode_id] = assigned, total
                M.check_export_labels(ds, checked_hit or source, shares, decoded=True)
            cross = read_tsv(f"{pre}.0v1.cross.tsv")
            J, lp = np.zeros((na, nb)), np.full((na, nb), np.nan)
            a, b = cross["K1"].astype(int).to_numpy(), cross["K2"].astype(int).to_numpy()
            J[a, b] = cross["Joint"]
            if pvalues:
                lp[a, b] = cross["log10pval"]
            rs, cs, tot = J.sum(1), J.sum(0), J.sum()
            ia, ib = np.nonzero(rs > 0)[0], np.nonzero(cs > 0)[0]
            KA, KB = np.repeat(ia, len(ib)), np.tile(ib, len(ia))
            joint = J[KA, KB]
            exp = rs[KA] * cs[KB] / tot if tot > 0 else np.zeros(len(KA))
            tables.append(pd.DataFrame({
                "roi": reg.name, "layer_a": la.id, "K_a": KA, "name_a": [names_a[k] for k in KA],
                "layer_b": lb.id, "K_b": KB, "name_b": [names_b[k] for k in KB], "joint": joint,
                "expected": exp, "log2oe": np.log2((joint + PSEUDO) / (exp + PSEUDO)),
                "frac_of_a": joint / rs[KA], "frac_of_b": joint / cs[KB], "log10p": lp[KA, KB],
                "total": tot, "both_coverage": coverage.both_count / coverage.total_count
                if coverage.total_count else np.nan, **_identity(ds)}))
    result = pd.concat(tables, ignore_index=True)
    result.attrs["weighted_rois"] = cached
    return result, present


# ---------------------------------------------------------------- punkst prob-dot on a merged file

def write_indexed_tsv(prefix, x, y, sets, counts=None):
    """Write <prefix>.tsv + .index readable by `punkst tile-op --in <prefix>` (TSV, float coords,
    regular 500 um tiles) with one result set per entry of `sets` = [(name, K (n, k), P (n, k))].
    The index layout follows extern/punkst/src/tile_io.hpp (IndexHeader 56 B, IndexEntryF 48 B)."""
    x, y = np.round(np.asarray(x, dtype=float), 3), np.round(np.asarray(y, dtype=float), 3)
    row, col = np.floor(y / TILE).astype(np.int64), np.floor(x / TILE).astype(np.int64)
    order = np.lexsort((col, row))
    cols = {"#x": np.char.mod("%.3f", x), "y": np.char.mod("%.3f", y)}
    if counts is not None:
        cols["count"] = np.asarray(counts, dtype=np.int64)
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
    """punkst prob-dot cross table for one ROI's molecules: DataFrame K_a K_b Joint log10p log2OR.
    Writes the molecules labeled in both layers once each, with layer A's probabilities multiplied
    by `count` (so Joint is count-weighted like the Python joint; identical Joint and log10p to
    repeating each molecule `count` times, without blowing up VisiumHD UMI counts), as an indexed
    TSV with result sets a, b, then runs `tile-op --prob-dot`. log10p is two-sided (direction:
    log2oe). Returns None in dry-run mode. keep: copy the raw cross table here."""
    both = (g[f"{la.id}_K1"].to_numpy() >= 0) & (g[f"{lb.id}_K1"].to_numpy() >= 0)
    g = g[both]
    if not len(g):
        return pd.DataFrame(columns=["K_a", "K_b", "Joint", "log10p", "log2OR"])
    cnt = g["count"].to_numpy().astype(float)
    Ka, Pa = _kp(g, la, hard)
    Kb, Pb = _kp(g, lb, hard)
    count_flag = tools.punkst_supports("tile-op", "--icol-count", "--prob-dot-paired")
    if not count_flag:
        Pa = Pa * cnt[:, None]      # compatibility for older cross-table-only Punkst
    tmp = Path(tempfile.mkdtemp(prefix="probdot.", dir=workdir))
    try:
        pre = write_indexed_tsv(tmp / "merged", g["x"].to_numpy(), g["y"].to_numpy(),
                                [("a", Ka, Pa), ("b", Kb, Pb)], counts=cnt if count_flag else None)
        weight_args = ["--icol-count", 2, "--prob-dot-paired"] if count_flag else []
        tools.run(["punkst", "tile-op", "--prob-dot", "--in", pre, "--out", tmp / "pd",
                   "--prob-digits", 8, "--threads", tools.threads(), *weight_args])
        if tools.is_dry_run():
            return None
        f = tmp / "pd.0v1.cross.tsv"
        if not f.exists():
            return pd.DataFrame(columns=["K_a", "K_b", "Joint", "log10p", "log2OR"])
        if keep:
            shutil.copy(f, keep)
        from cartoagent.tsv import read_tsv
        t = read_tsv(f)
        return t.rename(columns={"K1": "K_a", "K2": "K_b", "log10pval": "log10p"})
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
    pooled rows (default 'pooled:<s1>+<s2>..'). Names and colours: the first table that has the label."""
    df = pd.concat(list(tables), ignore_index=True)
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


def pmtiles_roi_pseudobulks(archive, layer, regs, workdir, hard=False, *, ds=None, pool=None):
    """Return {roi: (wide table, posterior coverage, record count)} from one PMTiles scan."""
    from cartoagent import molecules as M
    from cartoagent.roi_summaries import dataset_summary, gene_summary, model_summary

    k = int(layer.n_labels)
    if ds is not None:
        M.check_genes_all(ds, warn_export_labels=False)
    source = M.punkst_src(archive)
    factors, genes, counts, hit = dataset_summary(ds, source, [layer], regs, workdir, pool=pool, need_genes=True)
    out = {}
    for name in ([pool] if pool else [reg.name for reg in regs]):
        soft, _, total, assigned, records = model_summary(factors, name, layer.decode_id, k)
        if not total:
            continue
        if ds is not None:
            M.check_export_labels(ds, hit or source, {layer.decode_id: (assigned, total)}, decoded=True)
        pb = gene_summary(counts, name, layer.decode_id, genes[name], k, hard)
        pb.attrs["weighted_roi"] = str(hit) if hit else None
        out[name] = (pb, float(soft.sum() / total), records)
    return out


def pseudobulk(ds, df, layer, hard=False, p1=False):
    """{roi: DataFrame gene, 0..n-1} (soft or hard counts, genes observed in the ROI, sorted).
    p1=True: sum of count * P1 over the molecules whose K1 is the label (the posterior-weighted variant of
    the hard counts; p1_sum of pseudobulk_long)."""
    (ly,) = _layers(ds, df, [layer])
    n = _n_labels(ly, [k for k, _ in slots(df, ly.id)])
    out = {}
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        genes = g["gene"].astype(str).to_numpy()
        uniq, gi = np.unique(genes, return_inverse=True)
        mat = np.zeros(len(uniq) * n)
        for k, w in (_p1_slot(g, ly.id) if p1 else slots(g, ly.id, hard)):
            ok = k >= 0
            mat += np.bincount(gi[ok] * n + k[ok], weights=w[ok], minlength=len(uniq) * n)
        t = pd.DataFrame(mat.reshape(len(uniq), n), columns=[str(k) for k in range(n)])
        t.insert(0, "gene", uniq)
        out[roi_name] = t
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


def pseudobulk_long(ds, df, layer, hard=False, factors=None, min_count=0, pbs=None, rois=None):
    """Long pseudobulk: DataFrame roi K gene count (+ p1_sum with hard=True), one row per (roi, K, gene) with
    count > 0. Rows sorted by roi, K, count descending, gene (CartoScope Compare > Conditional order). Each
    ROI is counted on its own rows of the molecule table (load_molecules repeats a molecule once per ROI
    that contains it), so overlapping ROIs both count a shared molecule. factors: keep only these labels;
    a requested label without molecules in an ROI is one explicit row (gene '', count 0). min_count: drop
    genes whose ROI total over all labels is below it (as filter_min_count). pbs: precomputed
    pseudobulk(ds, df, layer, hard) to reuse. rois: every requested ROI name; with factors, an ROI without
    molecules also gets its explicit empty rows."""
    (ly,) = _layers(ds, df, [layer])
    pbs = pbs if pbs is not None else pseudobulk(ds, df, ly, hard=hard)
    p1s = pseudobulk(ds, df, ly, hard=True, p1=True) if hard else {}
    cols = PSEUDOBULK_LONG_COLS + (["p1_sum"] if hard else [])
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


def load_for(args, layers, ds=None, rois=None, source=None):
    """(ds, molecule table, provenance inputs) for a summary command; df is None in dry-run.
    ds: an opened Dataset (default: open_from_args(args)); rois: ROI specs in place of args.roi (e.g. one
    Sample's ROI when a command reads several Samples). --genes (args.genes) is checked against the
    Dataset's gene list (unknown genes exit 4) and filters the table. source: the Route (default args.source,
    else 'auto'; molecules.choose_source); the concrete Route is df.attrs['route'] and inputs['route'], and
    inputs['dataset'] is the Dataset's provenance record (dataset_inputs)."""
    from cartoagent import molecules as M
    from cartoagent.dataset import open_from_args
    # the options of cli.add_dataset_args: DATASET or --dataset, --sample, --model, --runbook, and --out (a
    # Runbook output path), so the Runbook's Aliases resolve
    ds = ds if ds is not None else open_from_args(args)
    regs = M.regions(args.roi if rois is None else rois, parse_bbox(args.bbox))
    roi_objs = [r.roi for r in regs if r.roi is not None] or None
    genes = M._check_genes(ds, parse_genes(getattr(args, "genes", None)))
    source = source or getattr(args, "source", None) or "auto"
    df = M.load_molecules(ds, rois=roi_objs, layers=layers, genes=genes, refresh=args.refresh, source=source)
    inputs = dataset_inputs(ds, df.attrs.get("route"), regs, genes)
    return ds, (None if tools.is_dry_run() else df), inputs
