"""Gene-level spatial statistics of a Dataset, without labels: Catalog counts, localization, surrogate markers, ROI
enrichment, and gene-set over-representation of a ranked gene table.

Library for `cartoagent genes` and `cartoagent genesets` (cartoagent/commands/genes.py, genesets.py). The numbers
are computed from molecule points; the hypergeometric test and Benjamini-Hochberg come from cartoagent.stats
(docs/adr/0002-four-tools-punkst-first.md).

Inputs
  gene_table       the Sample's genes_bin_counts.json (gene, count, bin; older Catalogs name the count 'gn').
  load_points      molecule points (x y gene count, Catalog µm) from the Catalog's genes PMTiles, through
                   `punkst export-pmtiles --zoom Z` (cached like every Extract, under the Region's cache folder as
                   <pmtiles>.z<Z>). Tiles below an archive's max zoom are thinned when the PMTiles were built, densest
                   areas first, so a coarse zoom reads a subsample (fast; fine for ratios over 20-50 µm bins); 'max'
                   reads every molecule. With genes, the genes_bin<N>.pmtiles that hold them; otherwise genes_all
                   (after molecules.check_genes_all).

Statistics
  localization     per gene: its share of molecules in its densest 5% of the tissue's occupied bins (bin x bin µm;
                   tissue = bins holding any molecule of the scored genes), divided by 0.05: 1 = uniform over the
                   tissue, 20 = all in 5% of it. bins_half = the number of bins that hold half of the gene
                   (compactness on the same grid).
  mask_enrichment  surrogate markers: a structure mask from a canonical marker's densest bins (bins at or above the
                   `quantile` of the marker's bin counts over tissue bins, at least 2, grown by one bin), then for every
                   gene its share of molecules inside the mask divided by the mask's share of tissue bins. Measured in
                   a whole-transcriptome reference, it ranks the genes of a targeted panel that mark the structure.
                   A mask over 25% of the tissue caps enrichment at 4x and ranks poorly (warned).
  roi_enrichment   label-free ROI vs background: per gene the molecules in the ROI and in the background (the
                   background never includes the ROI), densities per 10,000 µm², enrichment = ROI density /
                   background density (background count + 1), enrichment_norm = enrichment / the same ratio over all
                   molecules (removes a depth or cell-density difference between the two regions), share_in_roi.
  ora              hypergeometric over-representation of the top genes of a ranked table in gene sets (GMT or JSON
                   files: the user's own, or MSigDB files from `genesets fetch`, whose source record
                   gene_set_source() reads for provenance), per direction, BH over the sets tested in that direction.

Sources: carto-ops-custom scripts/gene_locate.py (catalog, score), gene_enrich.py (marker and ROI modes),
islet_enrich.py (run_ora); see PROVENANCE.tsv.
"""

import json
import logging
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import molecules as M, roi as roimod, stats
from cartoagent.dataset import is_remote, load_json, require_online
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

DENSE_SHARE = 0.05       # localization: the densest 5% of the tissue's bins (definition of the score)
MASK_WARN_SHARE = 0.25   # mask_enrichment: warn when the mask covers more of the tissue than this
MASK_MIN_COUNT = 2       # mask_enrichment: a mask bin holds at least this many marker molecules
AREA_UNIT = 1e4          # roi_enrichment: densities per 10,000 µm²


# ---------------------------------------------------------------- genes of a Dataset

def gene_table(ds):
    """DataFrame gene count bin of the Sample's genes_bin_counts.json (Dataset.genes), accepting the older 'gn'
    count field."""
    try:
        return ds.genes()
    except UserFixableError:
        ref = ds._sample_asset("assets.sge.counts")
        if ref is None:
            raise
        js = load_json(ref)
        rows = []
        for g in js if isinstance(js, list) else []:
            if isinstance(g, dict) and "gene" in g and ("count" in g or "gn" in g):
                rows.append({"gene": g["gene"], "count": g.get("count", g.get("gn")), "bin": g.get("bin")})
        if not rows:
            raise
        return pd.DataFrame(rows).sort_values("gene").reset_index(drop=True)


def match_genes(genes, available):
    """(found {requested: name in `available`}, missing [requested]): exact match first, then case-insensitive
    (STARmap and some panels use upper-case mouse symbols)."""
    avail = [str(g) for g in available]
    aset = set(avail)
    lower = {}
    for g in avail:
        lower.setdefault(g.lower(), g)
    found, missing = {}, []
    for g in genes:
        if g in aset:
            found[g] = g
        elif g.lower() in lower:
            found[g] = lower[g.lower()]
        else:
            missing.append(g)
    return found, missing


def count_rows(table, genes):
    """Rows for `genes count`: per requested gene, present, the Dataset's name for it, its total count and its
    rank among the Dataset's genes by count (1 = most abundant)."""
    t = table.sort_values(["count", "gene"], ascending=[False, True], kind="mergesort")
    rank = {g: i + 1 for i, g in enumerate(t["gene"].astype(str))}
    cnt = dict(zip(table["gene"].astype(str), table["count"]))
    found, _ = match_genes(genes, cnt)
    rows = []
    for g in genes:
        name = found.get(g)
        rows.append({"gene": g, "gene_in_dataset": name or "", "present": int(name is not None),
                     "count": float(cnt[name]) if name else 0.0, "count_rank": rank.get(name) if name else None})
    return rows


# ---------------------------------------------------------------- points

def parse_zoom(v):
    """--zoom value: an int in 0..31, or 'max' (None: the archive's max zoom, every molecule)."""
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("max", ""):
        return None
    try:
        z = int(s)
    except ValueError:
        raise UserFixableError(f"--zoom must be an integer tile zoom or 'max', got {v!r}") from None
    if not 0 <= z <= 31:
        raise UserFixableError(f"--zoom must be in 0..31, got {z}")
    return z


def zoom_tag(zoom):
    return "max" if zoom is None else str(int(zoom))


def export_points(ds, ref, zoom=None, bounds=None, refresh=False):
    """Cached `punkst export-pmtiles --zoom Z` of a point PMTiles over `bounds` (xmin, ymin, xmax, ymax µm) or the
    whole Sample -> prefix of <prefix>.tsv/.index, or None in dry-run."""
    if bounds is not None:
        region = M.Region("bbox", roimod.Roi("bbox", roimod.rect(*map(float, bounds))))
    else:
        region = M.Region("all")
        if is_remote(str(ref)):
            log.warning("whole-sample export of %s at zoom %s streams every tile of that zoom", ref, zoom_tag(zoom))
    prefix = region.dir(ds) / f"{M._pmtiles_name(ref)}.z{zoom_tag(zoom)}"

    def cmd(out):
        require_online(ref)
        c = ["punkst", "export-pmtiles", "--in", M.punkst_src(ref), "--tile-size", M.TILE_SIZE, "--out", out]
        if zoom is not None:
            c += ["--zoom", int(zoom)]
        if bounds is not None:
            c += ["--xmin", bounds[0], "--ymin", bounds[1], "--xmax", bounds[2], "--ymax", bounds[3]]
        return c

    return prefix if M._cached_run(cmd, prefix, refresh=refresh) else None


def load_points(ds, genes=None, bounds=None, zoom=None, refresh=False):
    """Molecule points x y gene count (Catalog µm) of the given genes (None: every gene, from genes_all) over
    `bounds` or the whole Sample, read at tile zoom `zoom` (None: max). Empty in dry-run.
    df.attrs: sources (PMTiles read), zoom."""
    if genes:
        files = ds.genes_pmtiles(list(genes))
    else:
        gall = ds.genes_pmtiles()
        if gall is None:
            raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
        files = {gall: None}
    if ds.genes_pmtiles() in files:
        M.check_genes_all(ds)
    parts = []
    for ref, gs in files.items():
        prefix = export_points(ds, ref, zoom=zoom, bounds=bounds, refresh=refresh)
        if prefix is None:
            continue
        df = M.read_table(f"{prefix}.tsv", ["x", "y", "gene", "count"])
        if genes:
            df = df[df["gene"].astype(str).isin(set(genes))]
        if bounds is not None:
            df = df[(df["x"] >= bounds[0]) & (df["x"] <= bounds[2]) & (df["y"] >= bounds[1]) & (df["y"] <= bounds[3])]
        parts.append(pd.DataFrame({"x": df["x"].to_numpy(float), "y": df["y"].to_numpy(float),
                                   "gene": df["gene"].astype(str).to_numpy(), "count": df["count"].to_numpy(float)}))
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(
        {"x": pd.Series(dtype=float), "y": pd.Series(dtype=float), "gene": pd.Series(dtype=object),
         "count": pd.Series(dtype=float)})
    out.attrs.update({"sources": [str(r) for r in files], "zoom": zoom_tag(zoom)})
    return out


def _weights(points):
    return points["count"].to_numpy(float) if "count" in points.columns else np.ones(len(points))


# ---------------------------------------------------------------- localization

def _bin_keys(x, y, size):
    ix = np.floor(np.asarray(x, float) / size).astype(np.int64)
    iy = np.floor(np.asarray(y, float) / size).astype(np.int64)
    return ix, iy


def localization(points, genes, bin_um, dense_share=DENSE_SHARE):
    """Localization and compactness per gene on a bin_um grid (module doc). points: x y gene [count].

    Returns gene n_read localization bins_half n_tissue_bins (NaN localization for a gene without molecules)."""
    if bin_um <= 0:
        raise UserFixableError(f"--bin must be > 0, got {bin_um}")
    w = _weights(points)
    ix, iy = _bin_keys(points["x"], points["y"], bin_um)
    occ = pd.MultiIndex.from_arrays([ix, iy]).unique()
    n_occ = len(occ)
    top = max(1, int(round(dense_share * n_occ)))
    gcol = points["gene"].astype(str).to_numpy()
    rows = []
    for g in genes:
        m = gcol == g
        tot = float(w[m].sum())
        if not m.any() or tot <= 0 or n_occ == 0:
            rows.append({"gene": g, "n_read": tot, "localization": float("nan"), "bins_half": None,
                         "n_tissue_bins": n_occ})
            continue
        per_bin = pd.Series(w[m]).groupby([ix[m], iy[m]]).sum().to_numpy()
        cnt = np.sort(per_bin)[::-1]
        loc = cnt[:top].sum() / tot / dense_share
        half = int(np.searchsorted(np.cumsum(cnt), tot / 2) + 1)
        rows.append({"gene": g, "n_read": tot, "localization": float(loc), "bins_half": half, "n_tissue_bins": n_occ})
    return pd.DataFrame(rows, columns=["gene", "n_read", "localization", "bins_half", "n_tissue_bins"])


# ---------------------------------------------------------------- surrogate markers (mask mode)

def _grow(m):
    """Binary mask grown by one cell in every direction (8-neighbourhood), without wrapping at the edges."""
    p = np.pad(m, 1)
    out = np.zeros_like(m)
    nx, ny = m.shape
    for dx in (0, 1, 2):
        for dy in (0, 1, 2):
            out |= p[dx:dx + nx, dy:dy + ny]
    return out


def mask_enrichment(points, marker, genes, bin_um, quantile, bbox=None, min_reference=30):
    """Surrogate markers (module doc). points: x y gene [count] of the reference; marker: its gene name there;
    genes: reference gene names to rank; bbox (xmin, ymin, xmax, ymax), default the points' extent.

    Returns (table, info): table gene enrichment frac_in_mask n_reference, sorted by enrichment (genes with fewer
    than min_reference molecules left out); info {mask_share, threshold, n_mask_bins, n_tissue_bins, marker_n}."""
    if not 0 < quantile < 1:
        raise UserFixableError(f"--quantile must be in (0, 1), got {quantile}")
    if bin_um <= 0:
        raise UserFixableError(f"--bin must be > 0, got {bin_um}")
    x = points["x"].to_numpy(float)
    y = points["y"].to_numpy(float)
    w = _weights(points)
    gcol = points["gene"].astype(str).to_numpy()
    if bbox is None:
        if not len(x):
            raise UserFixableError("no molecules read for the mask")
        bbox = (float(x.min()), float(y.min()), float(x.max()), float(y.max()))
    x0, y0, x1, y1 = (float(v) for v in bbox)
    nx, ny = int((x1 - x0) // bin_um) + 1, int((y1 - y0) // bin_um) + 1

    def cells(sel):
        cx = np.clip(np.floor((x[sel] - x0) / bin_um).astype(int), 0, nx - 1)
        cy = np.clip(np.floor((y[sel] - y0) / bin_um).astype(int), 0, ny - 1)
        return cx, cy

    is_marker = gcol == marker
    if not is_marker.any():
        raise UserFixableError(f"marker {marker}: no molecules read in the region; widen --bbox or use a finer --zoom")
    want = set(genes) | {marker}
    keep = np.isin(gcol, list(want))
    grid = np.zeros((nx, ny))
    np.add.at(grid, cells(is_marker), w[is_marker])
    tissue = np.zeros((nx, ny), bool)
    tissue[cells(keep)] = True
    thr = max(float(np.quantile(grid[tissue], quantile)), MASK_MIN_COUNT)
    mask = _grow(grid >= thr)
    share = float((mask & tissue).sum() / tissue.sum())
    rows = []
    for g in genes:
        sel = gcol == g
        n = float(w[sel].sum())
        if n < min_reference:
            continue
        inside = float((w[sel] * mask[cells(sel)]).sum() / n)
        rows.append({"gene": g, "enrichment": inside / share if share > 0 else float("nan"),
                     "frac_in_mask": inside, "n_reference": n})
    t = pd.DataFrame(rows, columns=["gene", "enrichment", "frac_in_mask", "n_reference"])
    t = t.sort_values(["enrichment", "n_reference"], ascending=[False, False], kind="mergesort").reset_index(drop=True)
    info = {"mask_share": share, "threshold": thr, "n_mask_bins": int((mask & tissue).sum()),
            "n_tissue_bins": int(tissue.sum()), "marker_n": float(w[is_marker].sum()), "bbox": [x0, y0, x1, y1]}
    return t, info


# ---------------------------------------------------------------- ROI enrichment

def background_geom(roi_geom, bg_geom=None):
    """The background region: `bg_geom` (default: the ROI's bounding box) minus the ROI."""
    from shapely.geometry import box
    base = bg_geom if bg_geom is not None else box(*roi_geom.bounds)
    return base.difference(roi_geom)


def roi_enrichment(points, roi_geom, bg_geom, genes):
    """Label-free ROI vs background densities (module doc). bg_geom must already exclude the ROI (background_geom).

    Returns (table, info): table gene n_roi n_background density_roi density_background enrichment enrichment_norm
    share_in_roi, sorted by enrichment then n_roi; info {roi_area, background_area, n_roi_total,
    n_background_total, density_ratio_all}."""
    a_roi, a_bg = float(roi_geom.area), float(bg_geom.area)
    if a_roi <= 0:
        raise UserFixableError("the ROI has no area")
    if a_bg <= 0:
        raise UserFixableError("the background has no area once the ROI is removed; give a larger --background")
    x = points["x"].to_numpy(float)
    y = points["y"].to_numpy(float)
    w = _weights(points)
    gcol = points["gene"].astype(str).to_numpy()
    in_roi = roimod.contains_xy(roi_geom, x, y)
    in_bg = roimod.contains_xy(bg_geom, x, y) & ~in_roi
    n_roi = pd.Series(w[in_roi]).groupby(gcol[in_roi]).sum().to_dict()
    n_bg = pd.Series(w[in_bg]).groupby(gcol[in_bg]).sum().to_dict()
    tot_r, tot_b = float(w[in_roi].sum()), float(w[in_bg].sum())
    base = (tot_r / a_roi) / (max(tot_b, 1.0) / a_bg)
    rows = []
    for g in genes:
        r, b = float(n_roi.get(g, 0.0)), float(n_bg.get(g, 0.0))
        dr, db = r / a_roi * AREA_UNIT, b / a_bg * AREA_UNIT
        enr = dr / ((b + 1) / a_bg * AREA_UNIT)
        rows.append({"gene": g, "n_roi": r, "n_background": b, "density_roi": dr, "density_background": db,
                     "enrichment": enr, "enrichment_norm": enr / base if base > 0 else float("nan"),
                     "share_in_roi": r / (r + b) if r + b else 0.0})
    t = pd.DataFrame(rows, columns=["gene", "n_roi", "n_background", "density_roi", "density_background",
                                    "enrichment", "enrichment_norm", "share_in_roi"])
    t = t.sort_values(["enrichment", "n_roi"], ascending=[False, False], kind="mergesort").reset_index(drop=True)
    info = {"roi_area": a_roi, "background_area": a_bg, "n_roi_total": tot_r, "n_background_total": tot_b,
            "density_ratio_all": base}
    return t, info


# ---------------------------------------------------------------- gene sets and ORA

def read_gene_sets(path):
    """{set name: [genes]} from a GMT file (name, description, genes.. per tab-separated line) or a JSON file
    ({name: [genes]} or {name: {genes: [..]}}; keys starting with '_' are comments)."""
    p = Path(path)
    if not p.is_file():
        raise UserFixableError(f"gene-set file not found: {p}")
    text = p.read_text()
    out = {}
    if p.suffix.lower() == ".json":
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as e:
            raise UserFixableError(f"{p}: not valid JSON ({e})") from e
        if not isinstance(doc, dict):
            raise UserFixableError(f"{p}: expected an object {{set: [genes]}}")
        for k, v in doc.items():
            if str(k).startswith("_"):
                continue
            genes = v.get("genes") if isinstance(v, dict) else v
            if not isinstance(genes, list):
                raise UserFixableError(f"{p}: set {k!r} has no gene list")
            out[str(k)] = [str(g).strip() for g in genes if str(g).strip()]
    else:
        for i, line in enumerate(text.splitlines(), 1):
            if not line.strip() or line.startswith("#"):
                continue
            parts = [s.strip() for s in line.rstrip("\n").split("\t")]
            if len(parts) < 3:
                raise UserFixableError(f"{p}:{i}: a GMT line is name<TAB>description<TAB>gene..")
            out[parts[0]] = [g for g in parts[2:] if g]
    if not out:
        raise UserFixableError(f"{p}: no gene sets")
    return out


def gene_set_source(path):
    """Where a gene-set file came from, for provenance: the record `genesets fetch` wrote for it in the
    msigdb.sources.json beside it (url, release, species, collection, sha256, modified, licence), or {} for a file
    the user supplied (docs/adr/0008: a downloaded reference is named with its source and version)."""
    from cartoagent import genesets_fetch
    try:
        return genesets_fetch.source_of(path)
    except UserFixableError as e:          # an unreadable manifest must not stop the analysis
        log.warning("%s", e)
        return {}


def select_top(scores, direction, top=None, threshold=None):
    """Genes selected from a Series gene -> score: 'up' = the highest (score >= threshold, or the `top` largest),
    'down' = the lowest (score <= -threshold, or the `top` smallest)."""
    s = scores.dropna()
    if threshold is not None:
        sel = s[s >= threshold] if direction == "up" else s[s <= -threshold]
        return list(sel.index)
    o = s.sort_values(ascending=(direction == "down"), kind="mergesort")
    return list(o.index[:top])


def ora(selected, background, sets, min_size=5, max_size=500):
    """Hypergeometric over-representation of `selected` genes among `background` in each set.

    Each set is restricted to the background; sets with fewer than min_size or more than max_size background genes
    are not tested. p = P(X >= overlap), X ~ hypergeometric(N = background, K = set size, n = selected)
    (stats.hypergeom_tail), q = Benjamini-Hochberg over every set tested here (stats.bh).
    Returns set set_size overlap selected background expected fold_enrichment p log10p q genes, sorted by p."""
    bg = set(background)
    sel = set(selected) & bg
    N, n = len(bg), len(sel)
    rows = []
    for name, genes in sets.items():
        gs = set(genes) & bg
        if not min_size <= len(gs) <= max_size:
            continue
        hit = gs & sel
        k = len(hit)
        p, lp = stats.hypergeom_tail(k, N, len(gs), n)
        exp = len(gs) * n / N if N else float("nan")
        rows.append({"set": name, "set_size": len(gs), "overlap": k, "selected": n, "background": N,
                     "expected": exp, "fold_enrichment": k / exp if exp else float("nan"), "p": p,
                     "log10p": lp, "genes": ",".join(sorted(hit))})
    cols = ["set", "set_size", "overlap", "selected", "background", "expected", "fold_enrichment", "p", "log10p",
            "q", "genes"]
    if not rows:
        return pd.DataFrame(columns=cols)
    t = pd.DataFrame(rows)
    t["q"] = stats.bh(t["p"].to_numpy())
    return t.sort_values(["p", "set"], kind="mergesort").reset_index(drop=True)[cols]


def finite(v):
    """JSON-friendly float (NaN/inf -> None)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def compile_exclude(pattern):
    if not pattern:
        return None
    try:
        return re.compile(pattern)
    except re.error as e:
        raise UserFixableError(f"--exclude {pattern!r}: not a regular expression ({e})") from e
