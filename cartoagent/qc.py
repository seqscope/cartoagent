"""Descriptive quality checks on Catalog raster crops and molecule Extracts (`cartoagent qc nuclear`, `qc artefact`).

Ported from carto-ops cartoops/qc_checks.py (the artefact and nuclear checks; see PROVENANCE.tsv). Every number here
is descriptive: shares, ratios and correlations, never a p-value, so nothing here is a statistical test
(docs/adr/0002). Every gene list is an argument, never a default; every value tuned on one dataset is an argument
that the command reads from a flag or a Parameter file (docs/adr/0006).

Nuclear check (does a gene's signal pile up on nuclei?)
    nuclei_mask(img)            nuclei = 256-bin Otsu threshold of the Gaussian-smoothed (sigma 1 px) tissue pixels
                                (smoothed value > 0), then a 3 x 3 opening. Image-processing constants, kept in code.
    nuclear_pileup(...)         one registration shift (dx, dy) on the grid [-shift_um, shift_um] in step_um steps
                                (first maximum in grid order) that maximises the anchor gene's nuclear enrichment;
                                then per gene: molecules (MIDs), share on nuclear pixels, enrichment = that share /
                                the share of all molecules (> 1 piles on nuclei, < 1 sits off them). A gene that piles
                                on nuclei is nuclear-retained, not a lawn artefact. Only molecules at least shift_um
                                inside the raster are used, so every shift sees the same molecules.

Artefact check (is a gene ambient or chip-lawn RNA rather than tissue signal?)
    grid_bins(...)              the tissue molecules binned on a square grid of grid_um (the carto-ops check binned
                                them by punkst hexagons): molecules per bin and the counts of the selected genes.
    artefact_check(...)         per query gene: counts on / off tissue and the lawn ratio (share of all off-tissue
                                counts / share of all on-tissue counts: ambient or artefact RNA is over-represented on
                                the bare chip; a tissue gene reaches it at about its tissue share). Then the gene's
                                per-bin share (counts / the bin's molecules) against the REFERENCE artefact set and,
                                when given, the PROLIFERATION set, four ways: r_ Pearson; rho_ Spearman; wc_ Pearson
                                inside each class of >= min_class_bins bins, averaged weighted by class size (removes
                                "both high in the same tissue"; NaN without classes); loc_ Pearson of each share minus
                                its Gaussian-smoothed value (normalised convolution over occupied bins, sigma
                                smooth_um; keeps fine-scale co-variation, drops regional trends).
                                candidate = r_artefact >= r_floor and r_artefact - r_prolif >= r_margin and
                                lawn_ratio > 1, where r_floor = r_art_min, raised to the largest POSITIVE r_artefact
                                among the control genes (known biology) plus r_margin when controls are given (an
                                anti-correlated control does not raise it). lawn_only = assessable, lawn_ratio > 1,
                                r_artefact < r_floor: richer off tissue but not co-varying with the reference.
                                REPORT ONLY: nothing is dropped.
                                assessable = the lawn ratio and the measured correlations are finite. Without
                                off-tissue molecules (a Catalog cut to the tissue) no gene is assessable: the status
                                says 'unassessable', never that the gene passed, and candidate and lawn_only are
                                NA (an empty cell), not False; so are they for a gene absent from the Dataset.
                                Without a proliferation set the prolif columns and `candidate` are UNMEASURED.
    lawn_ratios(...)            every gene with >= min_counts counts: counts on / off and lawn ratio, most
                                lawn-enriched first.

Coordinates are Catalog µm. Raster crops follow cartoagent's image convention: row 0 = ymin.
"""

import logging
import math

import numpy as np
import pandas as pd

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

UNMEASURED = "UNMEASURED"

ARTEFACT_COLS = ["gene", "present", "counts_on", "counts_off", "lawn_ratio", "r_artefact", "rho_artefact",
                 "wc_artefact", "loc_artefact", "r_prolif", "rho_prolif", "wc_prolif", "loc_prolif", "assessable",
                 "r_floor", "candidate", "lawn_only", "status", "note"]
PROLIF_COLS = ["r_prolif", "rho_prolif", "wc_prolif", "loc_prolif"]
LAWN_COLS = ["gene", "counts_on", "counts_off", "lawn_ratio"]
NUCLEAR_COLS = ["gene", "role", "mids", "nuclear_share", "enrichment"]

# status values of the artefact table (the word 'cleared' is never used: a gene that is not flagged was assessed
# and not flagged; a gene that could not be assessed says so)
STATUS = ("candidate", "lawn only", "not flagged", "unmeasured", "unassessable", "absent")

NO_LAWN_NOTE = ("no off-tissue molecules (the Catalog may be cut to the tissue, or the off-tissue ROI holds no "
                "molecules): the lawn ratio is undefined")


# ---------------------------------------------------------------- small descriptive helpers

def pearson(a, b):
    """Pearson r of two vectors; NaN with fewer than 3 values or a constant vector."""
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    if len(a) < 3 or a.std() == 0 or b.std() == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def spearman(a, b):
    """Spearman rho (Pearson r of average ranks)."""
    from scipy.stats import rankdata
    return pearson(rankdata(a), rankdata(b))


def within_class(v, w, cls, min_n):
    """Pearson r inside each class of >= min_n values (class < 0 = none), averaged weighted by class size; NaN
    when no class qualifies."""
    v, w, cls = np.asarray(v, np.float64), np.asarray(w, np.float64), np.asarray(cls)
    num = den = 0.0
    for c in np.unique(cls):
        j = cls == c
        n = int(j.sum())
        if c < 0 or n < min_n:
            continue
        r = pearson(v[j], w[j])
        if np.isnan(r):
            continue
        num += n * r
        den += n
    return num / den if den else float("nan")


def local_residual(ix, iy, sigma_bins):
    """Normalised-convolution smoother over occupied grid bins (integer indices ix, iy): returns f(v) = v - the
    Gaussian-weighted (sigma_bins) mean of v around each bin, over occupied bins only."""
    from scipy import ndimage
    ix = np.asarray(ix, np.int64) - int(np.min(ix))
    iy = np.asarray(iy, np.int64) - int(np.min(iy))
    shape = (int(iy.max()) + 1, int(ix.max()) + 1)
    occ = np.zeros(shape)
    np.add.at(occ, (iy, ix), 1.0)
    socc = ndimage.gaussian_filter(occ, sigma_bins, mode="constant")

    def local(v):
        G = np.zeros(shape)
        np.add.at(G, (iy, ix), np.asarray(v, np.float64))
        return v - (ndimage.gaussian_filter(G, sigma_bins, mode="constant") / np.maximum(socc, 1e-12))[iy, ix]
    return local


# ---------------------------------------------------------------- nuclear check

def otsu(v):
    """256-bin Otsu threshold of the values v (the bin centre maximising the between-class variance)."""
    v = np.asarray(v, np.float64).ravel()
    if not len(v):
        raise UserFixableError("otsu: no values")
    h, e = np.histogram(v, 256)
    c = (e[:-1] + e[1:]) / 2
    w = np.cumsum(h)
    m = np.cumsum(h * c)
    w1 = w[-1] - w
    mu0 = m / np.maximum(w, 1)
    mu1 = (m[-1] - m) / np.maximum(w1, 1)
    b = w * w1 * (mu0 - mu1) ** 2
    return float(c[np.argmax(b)])


def nuclei_mask(img):
    """(nuclei, tissue, threshold) of a 2-D nuclear stain image: tissue = Gaussian-smoothed (sigma 1 px) > 0;
    nuclei = smoothed > the Otsu threshold of the tissue pixels, opened 3 x 3."""
    from scipy import ndimage
    D = np.asarray(img, np.float32)
    if D.ndim != 2:
        raise UserFixableError(f"the nuclear stain must be a 2-D image, got shape {D.shape}")
    S = ndimage.gaussian_filter(D, 1.0)
    tissue = S > 0
    if not tissue.any():
        raise UserFixableError("the raster crop has no tissue pixel (> 0): is the ROI on the stained tissue?")
    t = otsu(S[tissue])
    nuc = ndimage.binary_opening(S > t, np.ones((3, 3), bool))
    return nuc, tissue, t


def nuclear_pileup(rx_um, ry_um, rgene, rn, img, um_per_px, origin_um, genes, anchor, shift_um, step_um,
                   contrast=None, y_down=True, nuclei=None):
    """Where do a gene's molecules pile up: on nuclei or not? -> (table, shift).

    Molecules: rx_um, ry_um (µm), rgene (gene per row), rn (MIDs per row). img: a 2-D nuclear stain image, pixel
    (0, 0) at origin_um = (x0, y0); col = (x - x0) / um_per_px; row = (y - y0) / um_per_px when y_down (row 0 = the
    smallest y, cartoagent's crop convention), else (y0 - y) / um_per_px (origin = the top edge). The shift (dx, dy)
    µm is ADDED to the molecule coordinates before the pixel lookup. nuclei: precomputed (nuclei, tissue) masks of
    img (nuclei_mask), else computed here.

    Table (NUCLEAR_COLS without role): gene, mids, nuclear_share, enrichment (nuclear share / all molecules'
    nuclear share; NaN without molecules). shift: dx, dy, anchor, anchor_enrichment (at the shift), anchor_unshifted,
    contrast, contrast_enrichment (UNMEASURED without a contrast gene; NaN when it has no molecule), on_edge (the best
    shift lies on the edge of the search grid), nuclear_pixel_share, all_reads_share, n_reads_used."""
    shift_um, step_um, um_per_px = float(shift_um), float(step_um), float(um_per_px)
    if not (math.isfinite(shift_um) and shift_um >= 0):
        raise UserFixableError(f"the shift range must be >= 0 µm, got {shift_um}")
    if not (math.isfinite(step_um) and step_um > 0):
        raise UserFixableError(f"the shift step must be > 0 µm, got {step_um}")
    rx, ry = np.asarray(rx_um, np.float64), np.asarray(ry_um, np.float64)
    rg, rn = np.asarray(rgene, object), np.asarray(rn, np.float64)
    if not (len(rx) == len(ry) == len(rg) == len(rn)):
        raise UserFixableError("molecules: x, y, gene and count need one value per row")
    if nuclei is None:
        nuc, tissue, _ = nuclei_mask(img)
    else:
        nuc, tissue = (np.asarray(m, bool) for m in nuclei)
    x0, y0 = map(float, origin_um)
    H, W = nuc.shape
    w_um, h_um = W * um_per_px, H * um_per_px
    cx = rx - x0
    cy = (ry - y0) if y_down else (y0 - ry)
    inside = (cx >= shift_um) & (cx < w_um - shift_um) & (cy >= shift_um) & (cy < h_um - shift_um)
    if not inside.any():
        raise UserFixableError(f"no molecule lies {shift_um:g} µm inside the raster crop")
    cx, cy, rg, rn = cx[inside], cy[inside], rg[inside], rn[inside]
    a_sel = rg == anchor
    if not a_sel.any():
        raise UserFixableError(f"no {anchor} molecule inside the raster crop (the anchor gene sets the registration)")

    def on_nuc(dx, dy, sel=None):
        c = np.floor((cx + dx) / um_per_px).astype(np.int64)
        r = np.floor((cy + (dy if y_down else -dy)) / um_per_px).astype(np.int64)
        np.clip(c, 0, W - 1, out=c)
        np.clip(r, 0, H - 1, out=r)
        hit = nuc[r, c]
        w = rn if sel is None else rn[sel]
        h = hit if sel is None else hit[sel]
        return float((w * h).sum() / w.sum()) if w.sum() else float("nan")

    grid = np.arange(-shift_um, shift_um + step_um / 10.0, step_um)
    best = None
    for dx in grid:
        for dy in grid:
            e = on_nuc(dx, dy, a_sel) / max(on_nuc(dx, dy), 1e-12)
            if best is None or e > best[0]:
                best = (e, float(dx), float(dy))
    _, dx, dy = best
    base = on_nuc(dx, dy)
    if contrast is None:
        c_enr = UNMEASURED
    else:
        c_sel = rg == contrast
        c_enr = on_nuc(dx, dy, c_sel) / base if c_sel.any() and base else float("nan")
    edge = len(grid) > 1 and (abs(dx) >= grid[-1] - 1e-9 or abs(dy) >= grid[-1] - 1e-9)
    shift = dict(dx=dx, dy=dy, anchor=anchor, anchor_enrichment=float(best[0]),
                 anchor_unshifted=on_nuc(0.0, 0.0, a_sel) / max(on_nuc(0.0, 0.0), 1e-12),
                 contrast=contrast, contrast_enrichment=c_enr, on_edge=bool(edge),
                 nuclear_pixel_share=float(nuc[tissue].mean()), all_reads_share=base,
                 n_reads_used=int(inside.sum()), shift_um=shift_um, step_um=step_um)
    rows = []
    for g in genes:
        sel = rg == g
        n = int(rn[sel].sum())
        ns = on_nuc(dx, dy, sel) if n else float("nan")
        rows.append(dict(gene=g, mids=n, nuclear_share=ns, enrichment=ns / base if n and base else float("nan")))
    return pd.DataFrame(rows, columns=["gene", "mids", "nuclear_share", "enrichment"]), shift


def stain_crop(ref, bounds, zoom=None):
    """A raster PMTiles crop as a 2-D float32 stain image (the brightest RGB channel times alpha, so a blue-only DAPI
    keeps its full range; missing tiles = 0 = no tissue), row 0 = ymin. -> (img, (x0, y0) µm of pixel (0, 0)'s
    corner, µm per pixel, canvas meta), or None in dry-run mode. Uses raster.raster_canvas (go-pmtiles)."""
    from cartoagent import raster as rastmod
    canvas, meta = rastmod.raster_canvas(ref, bounds, zoom)
    if canvas is None:
        return None
    xmin, ymin, xmax, ymax = map(float, bounds)
    ppu = 1.0 / meta["um_per_px"]
    ox, oy = meta["ox"], meta["oy"]
    c0 = max(0, int(math.floor((xmin - ox) * ppu)))
    c1 = min(canvas.size[0], int(math.ceil((xmax - ox) * ppu)))
    r0 = max(0, int(math.floor((oy - ymax) * ppu)))
    r1 = min(canvas.size[1], int(math.ceil((oy - ymin) * ppu)))
    if c1 <= c0 or r1 <= r0:
        raise UserFixableError(f"the raster crop of {list(bounds)} is empty")
    a = np.asarray(canvas.crop((c0, r0, c1, r1)), dtype=np.float32)
    img = a[..., :3].max(axis=-1) * (a[..., 3] / 255.0)
    return img[::-1].copy(), (ox + c0 / ppu, oy - r1 / ppu), meta["um_per_px"], meta


def nuclei_png(path, img, nuc, marks=(), max_px=4000):
    """An RGB check image (row 0 = ymin): the stain in grey, nuclei edges in cyan, and `marks` = [(col, row, rgb)]
    arrays of molecule pixels painted on top (e.g. the anchor in magenta). Downsampled by an integer step so the
    longer side is <= max_px. Returns (path, step)."""
    from PIL import Image
    from scipy import ndimage
    img = np.asarray(img, np.float32)
    nz = img[img > 0]
    top = float(np.quantile(nz, 0.995)) if len(nz) else 1.0
    g = np.clip(img / max(top, 1e-9), 0, 1) * 200.0
    rgb = np.stack([g, g, g], axis=-1)
    edge = nuc & ~ndimage.binary_erosion(nuc)
    rgb[edge] = (0, 220, 220)
    H, W = nuc.shape
    for col, row, colour in marks:
        col, row = np.asarray(col, np.int64), np.asarray(row, np.int64)
        ok = (col >= 0) & (col < W) & (row >= 0) & (row < H)
        rgb[row[ok], col[ok]] = colour
    step = max(1, int(math.ceil(max(H, W) / float(max_px))))
    out = np.rint(rgb[::step, ::step]).astype(np.uint8)
    Image.fromarray(out, "RGB").save(path, compress_level=3)
    return str(path), step


# ---------------------------------------------------------------- artefact check

def gene_totals(df):
    """{gene: total count} of a molecule table (x y gene count)."""
    if df is None or not len(df):
        return pd.Series(dtype=np.float64)
    g = df["gene"].astype(str).to_numpy()
    w = df["count"].to_numpy(np.float64) if "count" in df.columns else np.ones(len(df))
    return pd.Series(w).groupby(g).sum()


def grid_bins(df, grid_um, genes):
    """The molecules of df binned on a square grid of grid_um µm (bin (i, j) = [i, i+1) x [j, j+1) times grid_um).
    -> dict(ix, iy (bin indices), mol (molecules per bin, all genes), X (bins x genes counts of `genes`))."""
    grid_um = float(grid_um)
    if not (math.isfinite(grid_um) and grid_um > 0):
        raise UserFixableError(f"the grid pitch must be > 0 µm, got {grid_um}")
    x, y = df["x"].to_numpy(np.float64), df["y"].to_numpy(np.float64)
    w = df["count"].to_numpy(np.float64) if "count" in df.columns else np.ones(len(df))
    ix = np.floor(x / grid_um).astype(np.int64)
    iy = np.floor(y / grid_um).astype(np.int64)
    keys, inv = np.unique(np.column_stack([ix, iy]), axis=0, return_inverse=True)
    inv = np.asarray(inv).ravel()
    nb = len(keys)
    mol = np.bincount(inv, weights=w, minlength=nb)
    col = {g: j for j, g in enumerate(genes)}
    code = pd.Series(df["gene"].astype(str).to_numpy()).map(col).to_numpy()
    sel = ~pd.isna(code)
    code = code[sel].astype(np.int64)
    X = np.bincount(inv[sel] * len(genes) + code, weights=w[sel], minlength=nb * len(genes)).reshape(nb, len(genes))
    return dict(ix=keys[:, 0], iy=keys[:, 1], mol=mol, X=X, genes=list(genes))


def _check_threshold(name, v):
    v = float(v)
    if not math.isfinite(v) or not -1 <= v <= 2:
        raise UserFixableError(f"{name} must be a finite correlation threshold in [-1, 2], got {v}")
    return v


def artefact_check(on, off, query, reference, grid_um, smooth_um, r_art_min, proliferation=(), r_margin=None,
                   controls=(), features=None, classes=None, min_class_bins=None):
    """The candidate artefact table (ARTEFACT_COLS, one row per query gene) -> (table, info).

    on: the tissue molecules (x y gene count); off: the off-tissue molecules (may be empty or None: then no gene is
    assessable). reference: the reference artefact genes (each must be among the features). proliferation: the
    proliferation genes (at least one among the features when given; none = the prolif columns and candidate are
    UNMEASURED). controls: known-biology genes that raise the candidate floor. features: the gene universe (the
    Dataset's genes; default: every gene seen on or off tissue). classes: None, or a function (bin centre x, bin
    centre y) -> class id per bin (-1 = none), for the wc_ columns (min_class_bins required then). r_margin is
    required when proliferation or controls are given. A reference or proliferation share that is constant over the
    bins refuses (every r would be NaN).
    info: n_bins, n_on, n_off, lawn ('assessable' | 'unassessable'), r_floor, r_art_min, r_margin, controls
    (present, with their r_artefact), controls_absent, proliferation_absent, warnings."""
    query = list(dict.fromkeys(query or []))
    reference = list(dict.fromkeys(reference or []))
    proliferation = list(dict.fromkeys(proliferation or []))
    controls = list(dict.fromkeys(controls or []))
    if not query:
        raise UserFixableError("no query gene: name the genes to check (there is no default list)")
    if not reference:
        raise UserFixableError("no reference artefact gene given")
    r_art_min = _check_threshold("r_art_min", r_art_min)
    if (proliferation or controls) and r_margin is None:
        raise UserFixableError("r_margin is required with proliferation or control genes")
    r_margin = None if r_margin is None else _check_threshold("r_margin", r_margin)
    smooth_um = float(smooth_um)
    if not (math.isfinite(smooth_um) and smooth_um > 0):
        raise UserFixableError(f"the smoothing scale must be > 0 µm, got {smooth_um}")
    if classes is not None and min_class_bins is None:
        raise UserFixableError("min_class_bins is required with classes")
    if on is None or not len(on):
        raise UserFixableError("no tissue molecules: the tissue ROI holds no molecule")
    tot_on = gene_totals(on)
    tot_off = gene_totals(off)
    feats = list(features) if features is not None else sorted(set(tot_on.index) | set(tot_off.index))
    fset = set(feats)
    warnings = []
    miss = [g for g in reference if g not in fset]
    if miss:
        raise UserFixableError(f"reference artefact gene(s) not among the genes: {', '.join(miss)}")
    prol = [g for g in proliferation if g in fset]
    prol_absent = [g for g in proliferation if g not in fset]
    if proliferation and not prol:
        raise UserFixableError(f"no proliferation gene among the genes ({', '.join(proliferation)})")
    if prol_absent:
        warnings.append(f"proliferation genes absent: {', '.join(prol_absent)}")
    ctrl_absent = [g for g in controls if g not in fset]
    if ctrl_absent:
        warnings.append(f"control genes absent: {', '.join(ctrl_absent)}")
    sel = list(dict.fromkeys([g for g in query + reference + prol + controls if g in fset]))
    B = grid_bins(on, grid_um, sel)
    keep = B["mol"] > 0
    ix, iy, mol, X = B["ix"][keep], B["iy"][keep], B["mol"][keep], B["X"][keep]
    scol = {g: j for j, g in enumerate(sel)}
    share = X / mol[:, None]

    def fr(genes):
        return share[:, [scol[g] for g in genes]].sum(1)
    art = fr(reference)
    pro = fr(prol) if prol else None
    for tag, v, genes in (("reference", art, reference), ("proliferation", pro, prol)):
        if v is not None and not np.nanstd(v) > 0:
            raise UserFixableError(f"the {tag} share ({', '.join(genes)}) is constant over the tissue bins: every "
                                   f"correlation would be undefined")
    local = local_residual(ix, iy, smooth_um / float(grid_um))
    art_l = local(art)
    pro_l = local(pro) if pro is not None else None
    cls = None
    if classes is not None:
        cx, cy = (ix + 0.5) * float(grid_um), (iy + 0.5) * float(grid_um)
        cls = np.asarray(classes(cx, cy), np.int64)
        if len(cls) != len(ix):
            raise UserFixableError(f"classes gave {len(cls)} values for {len(ix)} bins")
    s_on_tot = float(tot_on.sum())
    s_off_tot = float(tot_off.sum())
    lawn_ok = s_off_tot > 0

    def lawn(g):
        a = float(tot_on.get(g, 0.0))
        b = float(tot_off.get(g, 0.0))
        if not lawn_ok or a <= 0:
            return a, b, float("nan")
        return a, b, (b / s_off_tot) / (a / s_on_tot)

    def stats(g):
        a, b, lr = lawn(g)
        v = share[:, scol[g]]
        vl = local(v)
        d = dict(gene=g, present=True, counts_on=int(round(a)), counts_off=int(round(b)), lawn_ratio=lr)
        refs = [("artefact", art, art_l)] + ([("prolif", pro, pro_l)] if pro is not None else [])
        for tag, ref, refl in refs:
            d[f"r_{tag}"] = pearson(v, ref)
            d[f"rho_{tag}"] = spearman(v, ref)
            d[f"wc_{tag}"] = within_class(v, ref, cls, min_class_bins) if cls is not None else float("nan")
            d[f"loc_{tag}"] = pearson(vl, refl)
        if pro is None:
            d.update({c: UNMEASURED for c in PROLIF_COLS})
        return d

    r_floor = r_art_min
    ctrl = {g: stats(g)["r_artefact"] for g in controls if g in fset}
    pos = [c for c in ctrl.values() if np.isfinite(c) and c > 0]       # positive only: an artefact rises with the
    if pos:                                                             # reference, so only such controls set the bar
        r_floor = max(r_floor, max(pos) + r_margin)
    rows = []
    for g in query:
        if g not in fset:
            rows.append(dict(gene=g, present=False, assessable=False, r_floor=r_floor, candidate=None,
                             lawn_only=None, status="absent", note="not among the Dataset's genes"))
            continue
        d = stats(g)
        lr = d["lawn_ratio"]
        corr_ok = np.isfinite(d["r_artefact"]) and (pro is None or np.isfinite(d["r_prolif"]))
        d["assessable"] = bool(np.isfinite(lr) and corr_ok)
        d["r_floor"] = r_floor
        # an unassessable gene has no verdict: candidate and lawn_only are NA (None, an empty TSV cell), never False
        d["lawn_only"] = bool(lr > 1 and d["r_artefact"] < r_floor) if d["assessable"] else None
        notes = []
        if not lawn_ok:
            notes.append(NO_LAWN_NOTE)
        elif not np.isfinite(lr):
            notes.append("no counts on tissue: the lawn ratio is undefined")
        if not corr_ok:
            notes.append("a correlation is undefined (the gene's share is constant over the tissue bins)")
        if pro is None:
            d["candidate"] = UNMEASURED
            if not d["assessable"]:
                status = "unassessable"
            elif d["lawn_only"]:
                status = "lawn only"
            elif d["r_artefact"] >= r_floor and lr > 1:
                status = "unmeasured"
                notes.append("co-varies with the reference and is richer off tissue; the proliferation margin "
                             "needs --proliferation")
            else:
                status = "not flagged"
        else:
            d["candidate"] = (bool(d["r_artefact"] >= r_floor and d["r_artefact"] - d["r_prolif"] >= r_margin
                                   and lr > 1) if d["assessable"] else None)
            status = ("unassessable" if not d["assessable"] else "candidate" if d["candidate"]
                      else "lawn only" if d["lawn_only"] else "not flagged")
        d["status"] = status
        d["note"] = "; ".join(notes)
        rows.append(d)
    T = pd.DataFrame(rows, columns=ARTEFACT_COLS)
    if not lawn_ok:
        warnings.append(NO_LAWN_NOTE + "; no gene is assessable (unassessable is not a pass)")
    info = dict(n_bins=int(len(ix)), n_on=float(s_on_tot), n_off=float(s_off_tot),
                lawn="assessable" if lawn_ok else "unassessable", r_floor=float(r_floor), r_art_min=r_art_min,
                r_margin=r_margin, controls={g: ctrl[g] for g in ctrl}, controls_absent=ctrl_absent,
                proliferation=prol, proliferation_absent=prol_absent, warnings=warnings,
                totals=(tot_on, tot_off))
    return T, info


def lawn_ratios(tot_on, tot_off, min_counts):
    """Every gene with >= min_counts counts (on + off): counts and lawn ratio (off share / on share), most
    lawn-enriched first. tot_on / tot_off: {gene: count} Series. No off-tissue counts -> every lawn_ratio NaN."""
    genes = sorted(set(tot_on.index) | set(tot_off.index))
    on = np.array([float(tot_on.get(g, 0.0)) for g in genes])
    off = np.array([float(tot_off.get(g, 0.0)) for g in genes])
    s_on = on / max(on.sum(), 1e-12)
    s_off = off / off.sum() if off.sum() else np.full(len(genes), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        lr = np.where(s_on > 0, s_off / np.where(s_on > 0, s_on, 1), np.nan)
    ok = (on + off) >= float(min_counts)
    T = pd.DataFrame(dict(gene=np.asarray(genes, object)[ok], counts_on=on[ok].astype(np.int64),
                          counts_off=off[ok].astype(np.int64), lawn_ratio=lr[ok]), columns=LAWN_COLS)
    return T.sort_values(["lawn_ratio", "gene"], ascending=[False, True], na_position="last",
                         kind="mergesort").reset_index(drop=True)
