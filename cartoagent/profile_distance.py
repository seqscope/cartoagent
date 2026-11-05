"""Distance-to-structure profiles, curved-band coordinates and their meta-analysis (library; no CLI, no Catalog).

Commands: `cartoagent profile distance`, `profile band` and `profile meta` (cartoagent/commands/profile.py) read the
Catalog and call the functions below on plain arrays and tables.

Distance profiles (`profile distance`): does a gene's expression in some host tissue change with the distance to a
structure (islets in pancreas acinar tissue, glomeruli in cortex, follicles in lymph node)?

  1 grid       every molecule onto a square grid (GRID_UM, 5 um): counts of all molecules, of the structure signal
               (the molecules of --structure-genes, or those whose top label is one of --structure-factors) and of
               each covariate mask (structure_fields)
  2 structures smoothed signal density >= min_density per um2 AND signal share of all local molecules >=
               min_fraction; closed once, holes filled; components with area >= min_area_um2 and >= min_count signal
               molecules are structures, smaller ones 'small' (scattered signal). The tissue mask is a smoothed
               all-molecule density above a share of its median, holes filled, opened twice. Distance fields (um, on
               the grid): to the nearest structure, to the nearest small component, to the tissue edge (inside the
               tissue), to each covariate mask; the id and diameter of the nearest structure.
  3 units      square bins of bin_um, or segmented cells. A bin counts the host molecules per gene (the molecules
               whose top label is one of --host-factors; every molecule without them); a cell counts all its
               molecules. A unit is kept when it holds >= min_count host molecules, its host share is >=
               min_host_fraction, its centre (cell: centroid) lies outside every structure, a bin's centre lies in
               the tissue, and no molecule of the unit lies inside a structure (make_units, keep_units).
  4 tests      per gene, stats.poisson_trend_score of the unit counts against x = log2((d + 20) / 20) (beta = log
               change per doubling of d + 20 um; < 0 = lower farther from the structures) with the unit's host total
               as exposure, quasi-Poisson scaled. Variants (estimate names; columns <name>_beta _se _z _p):
                 frac        exposure = host total of the unit (composition: share of the host molecules)
                 dens        exposure = 1 (count per unit: density per bin area, or per cell)
                 minor       exposure without the minor_exclude most abundant genes, so a gradient of a dominant
                             gene does not push every other gene's share the other way
                 adj         x replaced by its residual on [1, x(d_cov) per covariate, x(d_edge), log n_all]
                 excl        adj with --exclude-genes removed from the exposure (e.g. digestive enzymes)
                 near        units within near_um of a structure only
                 clean       units > clean_cov_um from every covariate mask and > clean_edge_um from the edge
                 clean_dens  clean with exposure 1
                 sizeS/sizeL units within near_um whose nearest structure is < S / >= L um across (--size-classes)
                 small       distance to the small components instead of the structures
                 d_<cov>, edge  distance to a covariate mask / the tissue edge instead (alternative structures)
                 F<k>        units whose host molecules are >= strata_min_share one host factor k (factor-stratified)
               paired: per structure, log2 of the gene's share (per 10k host) in its own inner ring vs its outer
               ring (units assigned to their nearest structure; rings 0-40 vs 100-200 um by default), weighted mean
               over structures (paired_beta), se = weighted sd / sqrt(n), z = beta / se (no p: the one-sample t
               test is not in stats.py). Per-structure contrasts go to the paired table with the structure's
               diameter (the size question).
  5 null       --null shuffle:N: the structure mask is rotated by a multiple of 90 degrees and shifted at random
               (accepted when >= half of it lands in tissue, up to 20 tries), distances recomputed and the frac,
               dens, adj and excl tests redone N times: <name>_null_sd (sd of the null z; > 1 = spatial
               autocorrelation the quasi-Poisson scale misses) and <name>_p_perm (two-sided empirical p).
  6 profiles   band profiles (count, exposure, units per distance band, per10k and per_unit), shape fits of the
               profile on fine bands (flat, step, exponential, log-linear by weighted least squares; AIC-like
               scores, step position, exponential length scale), host factor shares by band and their slope per
               doubling.

Meta-analysis (`profile meta`, meta_table): per gene and estimate, the Samples (or pseudo-replicates) of a donor are
combined with stats.fixed_effect, then the donors with stats.dersimonian_laird (heterogeneity: tau2, I2), q =
stats.bh over the finite p. An estimate with a null sd is also combined calibrated (<name>_cal: the se of each
Sample multiplied by max(1, null sd)). The null sd of an estimate is its own <name>_null_sd (frac, dens, adj,
excl); a subset estimate that keeps the structure distance borrows one (null_sd_column, as islet_meta.py did):
minor, near, clean, sizeS, sizeL and the factor strata F<k> take frac_null_sd, clean_dens takes dens_null_sd.
Estimates on another distance (small, edge, d_<cov>) and paired have no null and are not calibrated. All tables
of one meta-analysis must use the same unit kind (bins or cells; `profile meta` exits 4 otherwise). Band profiles are pooled per donor (counts summed) and the rim contrast
log2(rim / far) is given per donor (aggregation; no test), shapes are tallied over Samples.

Band coordinates (`profile band`): polar_band finds the inner and outer radius of a curved band (cornea, skin,
cortex) around a centre per angle bin; band_coords gives every point its angle, arc position along the band's
mid-line, relative depth (0 = outer surface, 1 = inner surface) and the local thickness.

Statistical tests come only from cartoagent.stats (docs/adr/0002-four-tools-punkst-first.md): poisson_trend_score,
fixed_effect, dersimonian_laird, heterogeneity, bh, empirical_p (the two-sided permutation p of the shuffled
null).

Values (docs/adr/0006-parameter-files.md): the structure mask thresholds, the unit floor, the host share and the
covariate mask thresholds were tuned on one study (pancreas islets) and have no code default (REQUIRED in PARAMS);
the rest are author choices (DRAFT) or conventions with a stated provenance, all readable from a Parameter file
under module `profile_distance`.

Source: carto-ops-custom scripts/islet_distance.py (islets_core, make_units, run_stats, band_profile, shape_fits;
the dataset registry, staging, streaming accumulator and islet-specific gene lists dropped or turned into
arguments), scripts/islet_meta.py (meta_column, dataset_meta), scripts/islet_size.py (per-structure contrasts),
scripts/islet_fields.py (pseudo-replicates: here one ROI per field), scripts/roi_story.py (polar_band,
band_coords).
"""

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy import ndimage

from cartoagent import stats
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

MOD = "profile_distance"
GRID_UM = 5.0
XFORM_OFFSET_UM = 20.0
FAR = 1e6                     # um: distance to a mask that does not exist
SHAPE_EDGES = (0, 10, 20, 30, 40, 50, 60, 80, 100, 120, 150, 200, 250, 300, 400, 500, 700, 1000)
LAMBDA_GRID = (5, 10, 15, 20, 30, 40, 60, 80, 100, 150, 200, 300, 500)
STEP_GRID = (20, 40, 60, 80, 100, 150, 200)

# Every value the distance profile reads, by its Parameter-file key (module profile_distance):
# (flag or None, code default or REQUIRED, provenance). REQUIRED values have no default: a flag or --params gives them,
# else the command exits 4. The help strings of the command read these.
REQUIRED = "REQUIRED"
PARAMS = {
    "structure_sigma_um": ("--structure-sigma", REQUIRED,
                           "TUNED: Gaussian smoothing of the structure signal, um (the islet study used 8 um on "
                           "CosMx / Xenium pancreas)"),
    "structure_min_fraction": ("--structure-min-fraction", REQUIRED,
                               "TUNED: structure signal share of all local molecules (islet study: 0.2)"),
    "structure_min_density": ("--structure-min-density", REQUIRED,
                              "TUNED: smoothed structure signal per um2 (islet study: 0.02)"),
    "structure_min_area_um2": ("--structure-min-area", REQUIRED,
                               "TUNED: smallest structure, um2; smaller components are 'small' (islet study: 500)"),
    "structure_min_count": ("--structure-min-count", REQUIRED,
                            "TUNED: signal molecules a structure needs (islet study: 20)"),
    "unit_min_count": ("--min-unit-count", REQUIRED,
                       "TUNED: host molecules a unit needs (islet study: 30 per 20 um bin, 20 per cell)"),
    "host_min_fraction": ("--host-min-fraction", REQUIRED,
                          "TUNED: host share of a unit's molecules, with --host-factors (islet study: 0.75)"),
    "covariate_min_fraction": ("--covariate-min-fraction", REQUIRED,
                               "TUNED: a covariate mask's share of the local molecules, with --covariate (islet "
                               "study: 0.3)"),
    "covariate_min_density": ("--covariate-min-density", REQUIRED,
                              "TUNED: a covariate mask's smoothed density per um2, with --covariate (islet study: "
                              "0.01)"),
    "bands_um": ("--bands", REQUIRED,
                 "TUNED: distance bands of the band profiles, um, starting at 0, the last open-ended (the islet "
                 "study used 0,20,40,60,80,100,150,200,300,500)"),
    "rim_um": ("--rim", REQUIRED,
               "TUNED: profile meta's rim = distance bands ending at or before this, um (the islet study used 40)"),
    "far_um": ("--far", REQUIRED,
               "TUNED: profile meta's far = distance bands starting at or after this, um (the islet study used 200)"),
    "grid_um": (None, GRID_UM, "CONVENTION: distance grid pitch, um (the islet study's 5 um grid)"),
    "xform_offset_um": (None, XFORM_OFFSET_UM,
                        "CONVENTION: distance covariate log2((d + c) / c), c in um (islet study: 20)"),
    "tissue_sigma_um": (None, 20.0, "DRAFT: smoothing of the tissue mask, um (islet study, author-set)"),
    "tissue_rel_threshold": (None, 0.15, "DRAFT: tissue = smoothed density > this share of its median (islet "
                                         "study, author-set)"),
    "minor_exclude": (None, 5, "DRAFT: most abundant genes left out of the 'minor' exposure (islet study)"),
    "paired_rings_um": (None, [0.0, 40.0, 100.0, 200.0],
                        "DRAFT: inner ring A0,A1 and outer ring B0,B1 of the per-structure contrast, um (islet study)"),
    "paired_min_exposure": (None, 500.0, "DRAFT: host molecules each ring of a structure needs (islet study; "
                                         "scales with sequencing depth: review it in the Parameter file)"),
    "near_um": (None, 300.0, "DRAFT: 'near' and the size strata keep units within this distance, um (islet study)"),
    "clean_cov_um": (None, 60.0, "DRAFT: 'clean' units are farther than this from every covariate mask, um"),
    "clean_edge_um": (None, 100.0, "DRAFT: 'clean' units are farther than this from the tissue edge, um"),
    "min_test_units": (None, 100, "DRAFT: a subset test (near, clean, size, small, alternative, strata) needs "
                                  "more units than this (islet study)"),
    "min_units": (None, 50, "DRAFT: a unit set with fewer kept units is not tested (islet study)"),
    "strata_min_share": (None, 0.8, "DRAFT: a unit belongs to a host factor's stratum at this share (islet study)"),
    "strata_min_exposure": (None, 2e4, "DRAFT: host molecules a stratum needs (islet study; scales with sequencing "
                                        "depth: review it in the Parameter file)"),
    "shape_top": (None, 300, "DRAFT: shape fits on this many genes with the largest |frac_z| (islet study)"),
    "shape_min_exposure": (None, 2000.0, "DRAFT: host molecules a fine band needs for the shape fits "
                                          "(islet study; scales with sequencing depth: review it in the "
                                          "Parameter file)"),
    "shape_min_bands": (None, 6, "DRAFT: fine bands the shape fits need (islet study)"),
    "null_tries": (None, 20, "DRAFT: draws per shuffle until the mask lands in tissue (islet study)"),
    "null_min_in_tissue": (None, 0.5, "DRAFT: share of the shuffled mask that must land in tissue (islet study)"),
}


def xform(d, offset=XFORM_OFFSET_UM):
    """Distance covariate: log2((d + offset) / offset); beta = log change per doubling of (d + offset)."""
    return np.log2((np.asarray(d, float) + offset) / offset)


# ================================================================ 1-2 grid, structures, distance fields

@dataclass
class Frame:
    """A square grid in um: cell [ix, iy] covers x0 + ix * grid .. and y0 + iy * grid .. (arrays are [x, y])."""
    x0: float
    y0: float
    nx: int
    ny: int
    grid: float = GRID_UM

    @classmethod
    def around(cls, x, y, grid=GRID_UM):
        """The grid around points, with two empty cells of margin on each side."""
        x, y = np.asarray(x, float), np.asarray(y, float)
        if not len(x):
            raise UserFixableError("no molecules to grid")
        x0, y0 = float(x.min()) - 2 * grid, float(y.min()) - 2 * grid
        return cls(x0, y0, int((x.max() - x0) // grid) + 3, int((y.max() - y0) // grid) + 3, float(grid))

    @property
    def shape(self):
        return (self.nx, self.ny)

    def index(self, x, y):
        ix = ((np.asarray(x, float) - self.x0) // self.grid).astype(np.int64)
        iy = ((np.asarray(y, float) - self.y0) // self.grid).astype(np.int64)
        return ix, iy

    def hist(self, x, y, w=None):
        """Counts (or summed weights) per grid cell."""
        ix, iy = self.index(x, y)
        ok = (ix >= 0) & (iy >= 0) & (ix < self.nx) & (iy < self.ny)
        H = np.zeros(self.shape)
        np.add.at(H, (ix[ok], iy[ok]), np.asarray(w, float)[ok] if w is not None else 1.0)
        return H

    def lookup(self, arr, x, y):
        """Values of a grid array at points (clipped to the grid)."""
        ix, iy = self.index(x, y)
        return arr[np.clip(ix, 0, self.nx - 1), np.clip(iy, 0, self.ny - 1)]

    def to_dict(self):
        return {"x0": self.x0, "y0": self.y0, "nx": self.nx, "ny": self.ny, "grid_um": self.grid}


@dataclass
class Fields:
    """The result of structure_fields: masks, labels and distance fields on the frame, plus tables."""
    frame: Frame
    structure_lab: np.ndarray
    small_lab: np.ndarray
    tissue: np.ndarray
    d_structure: np.ndarray
    d_small: np.ndarray
    d_edge: np.ndarray
    near_id: np.ndarray
    near_diam: np.ndarray
    signal_density: np.ndarray
    cov_masks: dict = field(default_factory=dict)
    cov_dist: dict = field(default_factory=dict)
    structures: pd.DataFrame = None
    qc: dict = field(default_factory=dict)

    def distances(self, x, y):
        """{d_structure, d_small, d_edge, d_<cov>.., near_id, near_diam} at points."""
        f = self.frame
        out = {"d_structure": f.lookup(self.d_structure, x, y), "d_small": f.lookup(self.d_small, x, y),
               "d_edge": f.lookup(self.d_edge, x, y)}
        for name, d in self.cov_dist.items():
            out[f"d_{name}"] = f.lookup(d, x, y)
        out["near_id"] = f.lookup(self.near_id, x, y)
        out["near_diam"] = f.lookup(self.near_diam, x, y)
        return out

    def in_structure(self, x, y):
        return self.frame.lookup(self.structure_lab, x, y) > 0

    def in_tissue(self, x, y):
        return self.frame.lookup(self.tissue, x, y) > 0

    def arrays(self):
        """Every grid array, for an npz."""
        out = {"structure_lab": self.structure_lab.astype(np.int32), "small": self.small_lab.astype(np.uint8),
               "tissue": self.tissue.astype(np.uint8), "d_structure": self.d_structure.astype(np.float32),
               "d_small": self.d_small.astype(np.float32), "d_edge": self.d_edge.astype(np.float32),
               "near_id": self.near_id.astype(np.int32), "near_diam": self.near_diam.astype(np.float32),
               "signal_density": self.signal_density.astype(np.float32)}
        for name in self.cov_masks:
            out[f"mask_{name}"] = self.cov_masks[name].astype(np.uint8)
            out[f"d_{name}"] = self.cov_dist[name].astype(np.float32)
        return out


def _edt(mask, grid):
    """Distance (um) of every cell to the nearest True cell of mask; FAR everywhere when the mask is empty."""
    if not mask.any():
        return np.full(mask.shape, FAR)
    return ndimage.distance_transform_edt(~mask) * grid


def structure_fields(frame, H_all, H_signal, sigma_um, min_fraction, min_density, min_area_um2, min_count,
                     tissue_sigma_um=20.0, tissue_rel=0.15, covariates=None, cov_min_fraction=None,
                     cov_min_density=None, signal_parts=None):
    """Structure mask, components, tissue mask and distance fields from raw count grids ([x, y] arrays on frame).

    H_all: every molecule; H_signal: the structure signal; covariates: {name: count grid} of covariate masks
    (smoothed share of the local molecules >= cov_min_fraction and density >= cov_min_density, opened once);
    signal_parts: {name: count grid} (e.g. one per structure gene) whose in-structure shares go to the QC.
    Source: islet_distance.py islets_core (duct/vessel/stroma/immune became named covariates)."""
    g = frame.grid
    sig = sigma_um / g
    Hall_s = ndimage.gaussian_filter(H_all, sig)
    Hsig_s = ndimage.gaussian_filter(H_signal, sig)
    dens = Hsig_s / g ** 2
    frac = Hsig_s / np.maximum(Hall_s, 1e-9)
    mask = (dens >= min_density) & (frac >= min_fraction)
    mask = ndimage.binary_closing(mask, iterations=1)
    mask = ndimage.binary_fill_holes(mask)
    lab, n = ndimage.label(mask)
    idx_all = np.arange(1, n + 1)
    areas = np.asarray(ndimage.sum(np.ones_like(H_all), lab, index=idx_all), float) * g ** 2 if n else np.zeros(0)
    sums = np.asarray(ndimage.sum(H_signal, lab, index=idx_all), float) if n else np.zeros(0)
    keep = (areas >= min_area_um2) & (sums >= min_count)
    new_id = np.zeros(n + 1, dtype=lab.dtype)
    new_id[1:][keep] = np.arange(1, int(keep.sum()) + 1)
    structure_lab = new_id[lab]
    small_lab = ((lab > 0) & (structure_lab == 0)).astype(lab.dtype)
    parts = signal_parts or {}
    psum = {name: np.asarray(ndimage.sum(Hp, lab, index=idx_all), float) for name, Hp in parts.items()} if n else {}
    coms = ndimage.center_of_mass(np.ones_like(H_all), lab, index=idx_all) if n else []
    rows, j = [], 0
    for i in range(n):
        if keep[i]:
            j += 1
            rows.append({"structure": j, "x_um": round(frame.x0 + coms[i][0] * g, 1),
                         "y_um": round(frame.y0 + coms[i][1] * g, 1), "area_um2": round(float(areas[i]), 0),
                         "diameter_um": round(2 * np.sqrt(areas[i] / np.pi), 1),
                         "signal_count": int(round(float(sums[i]))),
                         **{f"count_{name}": int(round(float(psum[name][i]))) for name in psum}})
    structures = pd.DataFrame(rows, columns=["structure", "x_um", "y_um", "area_um2", "diameter_um", "signal_count"]
                              + [f"count_{name}" for name in parts])
    # tissue mask and edge distance
    tis = ndimage.gaussian_filter(H_all, tissue_sigma_um / g)
    thr = tissue_rel * np.median(tis[tis > 0]) if (tis > 0).any() else 0
    tissue = ndimage.binary_fill_holes(tis > thr)
    tissue = ndimage.binary_opening(tissue, iterations=2)
    d_structure = _edt(structure_lab > 0, g)
    d_small = _edt(small_lab > 0, g)
    d_edge = ndimage.distance_transform_edt(tissue) * g
    if j:
        idx = ndimage.distance_transform_edt(structure_lab == 0, return_distances=False, return_indices=True)
        near = structure_lab[idx[0], idx[1]]
    else:
        near = np.zeros(frame.shape, dtype=structure_lab.dtype)
    diam = np.zeros(j + 1)
    if j:
        diam[1:] = structures["diameter_um"].to_numpy()
    near_diam = diam[near]
    cov_masks, cov_dist = {}, {}
    for name, Hc in (covariates or {}).items():
        Hc_s = ndimage.gaussian_filter(Hc, sig)
        mc = (Hc_s / np.maximum(Hall_s, 1e-9) >= cov_min_fraction) & (Hc_s / g ** 2 >= cov_min_density)
        mc = ndimage.binary_opening(mc, iterations=1)
        cov_masks[name] = mc
        cov_dist[name] = _edt(mc, g)
    inside, insmall = structure_lab > 0, small_lab > 0
    n_sig = float(H_signal.sum())
    qc = {"n_structures": int(j), "n_small_components": int((~keep).sum()),
          "structure_area_mm2": round(float(areas[keep].sum() / 1e6), 4) if j else 0.0,
          "tissue_area_mm2": round(float(tissue.sum() * g ** 2 / 1e6), 4),
          "signal_molecules": int(round(n_sig)),
          "signal_in_structures": round(float(H_signal[inside].sum() / max(n_sig, 1)), 4),
          "signal_in_small": round(float(H_signal[insmall].sum() / max(n_sig, 1)), 4),
          "all_in_structures": round(float(H_all[inside].sum() / max(float(H_all.sum()), 1)), 5),
          "median_structure_diameter_um": float(structures["diameter_um"].median()) if j else None,
          "covariate_area_mm2": {k: round(float(m.sum() * g ** 2 / 1e6), 4) for k, m in cov_masks.items()}}
    for name, Hp in parts.items():
        qc[f"{name}_in_structures"] = round(float(Hp[inside].sum() / max(float(Hp.sum()), 1)), 4)
    return Fields(frame, structure_lab, small_lab, tissue, d_structure, d_small, d_edge, near, near_diam, dens,
                  cov_masks, cov_dist, structures, qc)


# ================================================================ 3 units

@dataclass
class Units:
    """Analysis units: a table (one row per unit), host gene counts X (units x genes, CSR), the exposure t (host
    total per unit over every gene), host-factor counts F (units x strata factors) and the strata factor ids."""
    table: pd.DataFrame
    X: sp.csr_matrix
    t: np.ndarray
    F: np.ndarray
    strata: list
    kind: str


UNIT_COLS = ["unit", "x", "y", "n_all", "n_host", "host_frac", "n_cells"]


def make_units(kind, x, y, gene, count, fields, n_genes, host=None, strata_code=None, strata=(), cell=None,
               bin_um=20.0):
    """Units of one kind ('bins' or 'cells') from the molecules (port of islet_distance.py make_units).

    gene: gene code per molecule (0..n_genes-1); host: bool per molecule (None = every molecule); strata: the host
    factor ids, strata_code: the index into strata (-1 = none) per molecule; cell: cell index per molecule (-1 = no cell).
    bins: X = host molecules per gene, exposure = their total. cells: X = every molecule of the cell, exposure =
    the cell's total. The table carries the distances at the unit centre (cell: count-weighted centroid) and
    `base_keep` (centre outside structures, no molecule of the unit inside one, bins: centre in tissue)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    cnt = np.asarray(count, float)
    gene = np.asarray(gene, np.int64)
    strata = list(strata or [])
    n_strata = len(strata)
    host = np.ones(len(x), bool) if host is None else np.asarray(host, bool)
    sc = np.full(len(x), -1) if strata_code is None else np.asarray(strata_code, np.int64)
    in_struct = fields.in_structure(x, y)
    f = fields.frame
    if kind == "bins":
        bx = ((x - f.x0) // bin_um).astype(np.int64)
        by = ((y - f.y0) // bin_um).astype(np.int64)
        nby = int(by.max()) + 1 if len(by) else 1
        ub, inv = np.unique(bx * nby + by, return_inverse=True)
        inv = inv.ravel()
        nu = len(ub)
        n_cells = np.zeros(nu)
        if cell is not None and (np.asarray(cell) >= 0).any():
            c = np.asarray(cell, np.int64)
            mc = c >= 0
            ncell = int(c.max()) + 1
            pair = np.unique(inv[mc] * ncell + c[mc])
            n_cells = np.bincount(pair // ncell, minlength=nu).astype(float)
        cx = f.x0 + (ub // nby + 0.5) * bin_um
        cy = f.y0 + (ub % nby + 0.5) * bin_um
        sel = host
        Xg_rows, Xg_cols, Xg_w = inv[sel], gene[sel], cnt[sel]
        centre_ok = ~fields.in_structure(cx, cy) & fields.in_tissue(cx, cy)
    elif kind == "cells":
        if cell is None or not (np.asarray(cell) >= 0).any():
            raise UserFixableError("--units cells: the molecules carry no cell ids (a platform without "
                                   "segmentation, or no cell model); use --units bins:UM")
        c = np.asarray(cell, np.int64)
        mc = c >= 0
        x, y, cnt, gene, host, sc, in_struct = x[mc], y[mc], cnt[mc], gene[mc], host[mc], sc[mc], in_struct[mc]
        ub, inv = np.unique(c[mc], return_inverse=True)
        inv = inv.ravel()
        nu = len(ub)
        tot = np.bincount(inv, weights=cnt, minlength=nu)
        cx = np.bincount(inv, weights=x * cnt, minlength=nu) / np.maximum(tot, 1e-12)
        cy = np.bincount(inv, weights=y * cnt, minlength=nu) / np.maximum(tot, 1e-12)
        n_cells = np.ones(nu)
        Xg_rows, Xg_cols, Xg_w = inv, gene, cnt
        centre_ok = ~fields.in_structure(cx, cy)
    else:
        raise UserFixableError(f"unknown unit kind '{kind}' (bins or cells)")
    n_all = np.bincount(inv, weights=cnt, minlength=nu)
    n_host = np.bincount(inv[host], weights=cnt[host], minlength=nu)
    n_struct = np.bincount(inv[in_struct], weights=cnt[in_struct], minlength=nu)
    X = sp.csr_matrix((Xg_w, (Xg_rows, Xg_cols)), shape=(nu, n_genes))
    X.sum_duplicates()
    t = np.asarray(X.sum(axis=1)).ravel()
    Fm = np.zeros((nu, n_strata))
    if n_strata:
        m = host & (sc >= 0)
        Fm = sp.csr_matrix((cnt[m], (inv[m], sc[m])), shape=(nu, n_strata)).toarray()
    D = fields.distances(cx, cy)
    tab = pd.DataFrame({"unit": ub if kind == "cells" else np.arange(nu), "x": cx, "y": cy, "n_all": n_all,
                        "n_host": n_host, "host_frac": n_host / np.maximum(n_all, 1), "n_cells": n_cells, **D,
                        "base_keep": centre_ok & (n_struct == 0)})
    return Units(tab, X, t, Fm, strata, kind)


def keep_units(units, min_count, min_host_fraction=None):
    """The kept units (a boolean per row): base_keep, >= min_count host molecules and host share >=
    min_host_fraction (None: no share floor, every molecule is host)."""
    T = units.table
    keep = T["base_keep"].to_numpy() & (T["n_host"].to_numpy() >= min_count)
    if min_host_fraction is not None:
        keep &= T["host_frac"].to_numpy() >= min_host_fraction
    return keep


def subset_units(units, mask):
    """Units restricted to the rows of a boolean mask."""
    mask = np.asarray(mask, bool)
    return Units(units.table[mask].reset_index(drop=True), units.X[mask], units.t[mask], units.F[mask],
                 units.strata, units.kind)


# ================================================================ 4-5 tests and the shuffled-structure null

def _est(S, name, res, idx=None):
    """Write an estimate's beta, se, z, p columns (res: a poisson_trend_score frame; idx: rows of S it covers)."""
    for c in ("beta", "se", "z", "p"):
        S[f"{name}_{c}"] = res[c].to_numpy()


def _score(Xr, t, x, rows=None, min_count=20):
    """stats.poisson_trend_score on the rows (bool mask or None) with exposure > 0."""
    t = np.asarray(t, float)
    x = np.asarray(x, float)
    ok = t > 0 if rows is None else (np.asarray(rows, bool) & (t > 0))
    return stats.poisson_trend_score(Xr[ok], t[ok], x[ok], min_count=min_count)


def _empirical_p(null_z, z):
    """Two-sided empirical p of z against null draws (draws x genes): stats.empirical_p."""
    return stats.empirical_p(null_z, z)


@dataclass
class TrendOptions:
    """Values of the tests (see PARAMS); covariates: names of the covariate distance columns (d_<name>)."""
    xform_offset: float = XFORM_OFFSET_UM
    minor_exclude: int = 5
    exclude_idx: list = None
    paired_rings: tuple = (0.0, 40.0, 100.0, 200.0)
    paired_min_exposure: float = 500.0
    near_um: float = 300.0
    clean_cov_um: float = 60.0
    clean_edge_um: float = 100.0
    size_classes: tuple = None
    min_test_units: int = 100
    min_units: int = 50
    strata_min_share: float = 0.8
    strata_min_exposure: float = 2e4
    covariates: tuple = ()
    null_n: int = 0
    null_tries: int = 20
    null_min_in_tissue: float = 0.5
    seed: int = 0


def covariate_matrix(T, covariates, offset):
    """[1, x(d_cov).., x(d_edge), log n_all] of the unit table (the adjusted test's design)."""
    cols = [np.ones(len(T))] + [xform(T[f"d_{c}"].to_numpy(), offset) for c in covariates]
    cols += [xform(T["d_edge"].to_numpy(), offset), np.log(np.maximum(T["n_all"].to_numpy(float), 1))]
    C = np.column_stack(cols)
    return np.nan_to_num(C, nan=0.0, posinf=20.0)


def _residual(x, C, rows=None):
    rows = np.ones(len(x), bool) if rows is None else np.asarray(rows, bool)
    coef, *_ = np.linalg.lstsq(C[rows], x[rows], rcond=None)
    out = np.zeros(len(x))
    out[rows] = x[rows] - C[rows] @ coef
    return out


def trend_tests(units, report_idx, genes, opts, fields=None):
    """Per reported gene, every estimate of the module doc on the kept units (port of islet_distance.py run_stats).

    units: kept Units; report_idx: the gene columns to report; genes: all gene names (X columns); fields: the
    Fields (needed for the null). Returns (S, paired_rows, null) where S has one row per reported gene, paired_rows
    the per-structure ring contrasts and null {estimate: draws x genes z} (empty without --null)."""
    T = units.table
    X = units.X
    Xr = X[:, report_idx].tocsr()
    t = units.t
    d = T["d_structure"].to_numpy(float)
    off = opts.xform_offset
    xc = xform(d, off)
    S = pd.DataFrame({"gene": np.asarray(genes)[report_idx]})
    main = _score(Xr, t, xc)
    S["total"] = main["total"].to_numpy()
    S["phi"] = main["phi"].to_numpy()
    _est(S, "frac", main)
    ones = np.ones(len(T))
    _est(S, "dens", _score(Xr, ones, xc))
    # minor denominator: the exposure without the most abundant genes (over every gene, not only reported ones)
    tot_all = np.asarray(X.sum(axis=0)).ravel()
    top = np.argsort(-tot_all)[:max(int(opts.minor_exclude), 0)]
    t_minor = t - (np.asarray(X[:, top].sum(axis=1)).ravel() if len(top) else 0.0)
    _est(S, "minor", _score(Xr, t_minor, xc))
    S["minor_excludes"] = ",".join(np.asarray(genes)[top])
    # covariate-adjusted
    C = covariate_matrix(T, opts.covariates, off)
    x_adj = _residual(xc, C)
    _est(S, "adj", _score(Xr, t, x_adj))
    S["adj_r2"] = 1 - float(np.var(x_adj) / np.var(xc)) if np.var(xc) > 0 else np.nan
    t_ex = None
    if opts.exclude_idx:
        t_ex = t - np.asarray(X[:, list(opts.exclude_idx)].sum(axis=1)).ravel()
        _est(S, "excl", _score(Xr, t_ex, x_adj))
        S["excl_removed_frac"] = float(1 - t_ex.sum() / max(t.sum(), 1))
    # paired per-structure ring contrast
    a0, a1, b0, b1 = opts.paired_rings
    nid = T["near_id"].to_numpy()
    rows, recs = [], []
    for i in np.unique(nid):
        if i <= 0:
            continue
        a = (nid == i) & (d >= a0) & (d < a1)
        b = (nid == i) & (d >= b0) & (d < b1)
        if t[a].sum() < opts.paired_min_exposure or t[b].sum() < opts.paired_min_exposure:
            continue
        recs.append((int(i), np.asarray(Xr[a].sum(axis=0)).ravel(), float(t[a].sum()),
                     np.asarray(Xr[b].sum(axis=0)).ravel(), float(t[b].sum())))
    if len(recs) >= 3:
        A = np.array([r[1] for r in recs])
        TA = np.array([r[2] for r in recs])
        B = np.array([r[3] for r in recs])
        TB = np.array([r[4] for r in recs])
        lr = np.log2((A / TA[:, None] * 1e4 + 0.5) / (B / TB[:, None] * 1e4 + 0.5))
        w = np.minimum(A + B, 50) / 50.0                      # down-weight sparse structures
        ok = (A + B) >= 5
        sw = (w * ok).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = np.where(ok.sum(0) > 0, (lr * w * ok).sum(0) / np.maximum(sw, 1e-9), np.nan)
            n_i = ok.sum(0)
            sd = np.sqrt(np.where(n_i > 1, (((lr - mean) ** 2) * w * ok).sum(0) / np.maximum(sw, 1e-9), np.nan))
            se = sd / np.sqrt(np.maximum(n_i, 1))
            z = np.where((n_i >= 3) & (se > 0), mean / se, np.nan)
        S["paired_beta"], S["paired_se"], S["paired_z"] = mean, np.where(n_i >= 3, se, np.nan), z
        S["paired_sd"], S["paired_n"] = sd, n_i
        diam = {}
        if fields is not None and fields.structures is not None and len(fields.structures):
            diam = dict(zip(fields.structures["structure"].astype(int), fields.structures["diameter_um"]))
        gnames = S["gene"].to_numpy()
        for r_i, rec in enumerate(recs):
            for gi in np.flatnonzero(ok[r_i]):
                rows.append({"structure": rec[0], "diameter_um": diam.get(rec[0], np.nan), "gene": gnames[gi],
                             "log2_ring": float(lr[r_i, gi]), "counts": float(A[r_i, gi] + B[r_i, gi]),
                             "inner_exposure": rec[2], "outer_exposure": rec[4]})
    # subsets
    near = d <= opts.near_um
    if near.sum() > opts.min_units:
        _est(S, "near", _score(Xr, t, xc, near))
    clean = T["d_edge"].to_numpy() > opts.clean_edge_um
    for c in opts.covariates:
        clean &= T[f"d_{c}"].to_numpy() > opts.clean_cov_um
    if clean.sum() > opts.min_test_units:
        _est(S, "clean", _score(Xr, t, xc, clean))
        _est(S, "clean_dens", _score(Xr, ones, xc, clean))
        S["clean_n_units"] = int(clean.sum())
    if opts.size_classes:
        lo, hi = opts.size_classes
        nd = T["near_diam"].to_numpy()
        for nm, sel in (("sizeS", nd < lo), ("sizeL", nd >= hi)):
            sel = sel & near
            if sel.sum() > opts.min_test_units:
                _est(S, nm, _score(Xr, t, xc, sel))
                S[f"{nm}_n_units"] = int(sel.sum())
    ds_ = T["d_small"].to_numpy(float)
    if np.isfinite(ds_).all() and (ds_ < opts.near_um).sum() > opts.min_test_units:
        _est(S, "small", _score(Xr, t, xform(ds_, off)))
    for c in list(opts.covariates) + ["edge"]:
        v = T[f"d_{c}"].to_numpy(float)
        if np.isfinite(v).all() and (v < opts.near_um).sum() > opts.min_test_units:
            _est(S, "edge" if c == "edge" else f"d_{c}", _score(Xr, t, xform(v, off)))
    # factor-stratified
    if units.F.shape[1]:
        Fk = units.F
        fshare = Fk / np.maximum(Fk.sum(1, keepdims=True), 1)
        dom = fshare.argmax(1)
        for fi, k in enumerate(units.strata):
            sel = (dom == fi) & (fshare.max(1) >= opts.strata_min_share)
            if sel.sum() >= opts.min_test_units and t[sel].sum() >= opts.strata_min_exposure:
                _est(S, f"F{k}", _score(Xr, t, xc, sel))
                S[f"F{k}_n_units"] = int(sel.sum())
    null = {}
    if opts.null_n and fields is not None:
        null = shuffle_null(units, Xr, xc, C, t, t_ex, fields, opts)
        for name, Zn in null.items():
            if not len(Zn):
                continue
            S[f"{name}_null_sd"] = np.nanstd(Zn, axis=0)
            S[f"{name}_p_perm"] = _empirical_p(Zn, S[f"{name}_z"].to_numpy())
        S["n_perm"] = len(null.get("frac", []))
    S["n_units"] = len(T)
    return S, rows, null


def shuffle_null(units, Xr, xc, C, t, t_ex, fields, opts):
    """The shuffled-structure null: per draw the structure mask is rotated by k x 90 degrees (k = 2 when a quarter
    turn would change the grid shape) and rolled by a random shift, accepted when >= null_min_in_tissue of it lies in
    tissue (else the last of null_tries draws is used); distances are recomputed for the units outside the shifted
    mask and the frac, dens, adj (and excl) tests redone. Returns {estimate: draws x genes z}.
    Source: islet_distance.py run_stats (shuffled-islet null)."""
    rng = np.random.default_rng(opts.seed)
    f = fields.frame
    lab = fields.structure_lab > 0
    tis = fields.tissue > 0
    T = units.table
    ux, uy = T["x"].to_numpy(), T["y"].to_numpy()
    ones = np.ones(len(T))
    out = {"frac": [], "dens": [], "adj": []}
    if t_ex is not None:
        out["excl"] = []
    if not lab.any():
        return {k: np.zeros((0, Xr.shape[1])) for k in out}
    for _ in range(int(opts.null_n)):
        L2 = lab
        for _try in range(int(opts.null_tries)):
            sh = rng.integers(-lab.shape[0] // 2, lab.shape[0] // 2, 2)
            k = int(rng.integers(0, 4))
            R = np.rot90(lab, k)
            if R.shape != lab.shape:
                R = np.rot90(lab, 2)
            L2 = np.roll(np.roll(R, sh[0], 0), sh[1], 1)
            if (L2 & tis).sum() >= opts.null_min_in_tissue * lab.sum():
                break
        dn = _edt(L2, f.grid)
        dd = f.lookup(dn, ux, uy)
        ok = ~f.lookup(L2, ux, uy)
        if ok.sum() < opts.min_test_units:
            continue
        XN = np.zeros(len(T))
        XN[ok] = xform(dd[ok], opts.xform_offset)
        out["frac"].append(_score(Xr, t, XN, ok)["z"].to_numpy())
        out["dens"].append(_score(Xr, ones, XN, ok)["z"].to_numpy())
        XA = _residual(XN, C, ok)
        out["adj"].append(_score(Xr, t, XA, ok)["z"].to_numpy())
        if t_ex is not None:
            out["excl"].append(_score(Xr, t_ex, XA, ok)["z"].to_numpy())
    return {k: np.array(v).reshape(-1, Xr.shape[1]) for k, v in out.items()}


# ================================================================ 6 band profiles, shapes, host factors

def band_labels(edges):
    """'0-20', .., '>500' for edges e0..en (the last band is open)."""
    e = [float(v) for v in edges]
    return [f"{a:g}-{b:g}" for a, b in zip(e[:-1], e[1:])] + [f">{e[-1]:g}"]


def parse_bands(spec):
    """'0,40,100,200' -> [0, 40, 100, 200] (increasing, starting at 0; the last band is open-ended)."""
    try:
        v = [float(s) for s in str(spec).split(",") if s.strip()]
    except ValueError:
        v = []
    if len(v) < 2 or v[0] != 0 or any(b <= a for a, b in zip(v, v[1:])):
        raise UserFixableError(f"--bands needs increasing distances in um starting at 0, e.g. 0,40,100,200; got "
                               f"'{spec}'")
    return v


def band_index(d, edges):
    """Band of each distance: i for edges[i] <= d < edges[i+1], len(edges) - 1 for d >= edges[-1]."""
    return np.digitize(np.asarray(d, float), np.asarray(edges[1:], float))


BAND_COLS = ["gene", "band", "d_start", "d_end", "count", "exposure", "units", "per10k", "per_unit"]


def band_profile(Xr, t, d, gene_names, edges):
    """Long table BAND_COLS: per gene and band, the count, the host exposure, the units, per10k (per 10,000 host
    molecules: composition) and per_unit (mean count per unit: density, or per cell). Empty bands are left out.
    Source: islet_distance.py band_profile (wide -> long)."""
    labels = band_labels(edges)
    b = band_index(d, edges)
    e = list(edges) + [np.inf]
    out = []
    for i, lab in enumerate(labels):
        s = b == i
        if not s.any():
            continue
        c = np.asarray(Xr[s].sum(axis=0)).ravel()
        n = float(t[s].sum())
        out.append(pd.DataFrame({"gene": gene_names, "band": lab, "d_start": e[i], "d_end": e[i + 1], "count": c,
                                 "exposure": n, "units": int(s.sum()), "per10k": c / max(n, 1) * 1e4,
                                 "per_unit": c / s.sum()}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=BAND_COLS)


SHAPE_COLS = ["gene", "best", "aic_flat", "aic_step", "aic_exp", "aic_loglin", "step_d0", "step_ratio",
              "exp_lambda", "exp_ratio", "r2_exp", "r2_step", "r2_loglin"]


def shape_fits(prof_counts, prof_tot, dmid, gene_names, offset=XFORM_OFFSET_UM):
    """Per gene: weighted least-squares fits of the band profile y(d) = per10k (weights = band exposure share):
    flat; step at d0 (scanned); exponential A_inf + (A0 - A_inf) exp(-d / lambda) (lambda scanned; linear in
    (1, exp(-d / lambda))); log-linear in x(d). AIC-like scores n log(RSS / n) + 2k and the best shape, its step
    position and ratio (inner / outer level), the exponential length scale and ratio ((A0) / A_inf), and R2 against
    flat. Source: islet_distance.py shape_fits."""
    rows = []
    prof_tot = np.asarray(prof_tot, float)
    dmid = np.asarray(dmid, float)
    w = prof_tot / prof_tot.sum()
    lam_grid = np.array(LAMBDA_GRID, float)
    d0_grid = np.array(STEP_GRID, float)
    n = len(dmid)

    def aic(r, k):
        return n * np.log(max(r, 1e-12) / n) + 2 * k

    for gi, gname in enumerate(gene_names):
        y = prof_counts[:, gi] / np.maximum(prof_tot, 1) * 1e4
        if y.max() <= 0:
            continue

        def wrss(fv):
            return float((w * (y - fv) ** 2).sum())

        f0 = np.full(n, (w * y).sum() / w.sum())
        r_flat = wrss(f0)
        best_step = (np.inf, None, None)
        for d0 in d0_grid:
            m = dmid < d0
            if m.sum() == 0 or (~m).sum() == 0:
                continue
            fv = np.where(m, (w[m] * y[m]).sum() / w[m].sum(), (w[~m] * y[~m]).sum() / w[~m].sum())
            r = wrss(fv)
            if r < best_step[0]:
                best_step = (r, d0, fv[m][0] / max(fv[~m][0], 1e-9))
        best_exp = (np.inf, None, None)
        for lam in lam_grid:
            ev = np.exp(-dmid / lam)
            A = np.vstack([np.ones(n), ev]).T * np.sqrt(w)[:, None]
            coef, *_ = np.linalg.lstsq(A, y * np.sqrt(w), rcond=None)
            r = wrss(coef[0] + coef[1] * ev)
            if r < best_exp[0]:
                best_exp = (r, lam, (coef[0] + coef[1]) / max(coef[0], 1e-9))
        xl = xform(dmid, offset)
        A = np.vstack([np.ones(n), xl]).T * np.sqrt(w)[:, None]
        coef, *_ = np.linalg.lstsq(A, y * np.sqrt(w), rcond=None)
        r_log = wrss(coef[0] + coef[1] * xl)
        cands = {"flat": aic(r_flat, 1), "step": aic(best_step[0], 3), "exponential": aic(best_exp[0], 3),
                 "log-linear": aic(r_log, 2)}
        best = min(cands, key=cands.get)
        rows.append({"gene": gname, "best": best, "aic_flat": cands["flat"], "aic_step": cands["step"],
                     "aic_exp": cands["exponential"], "aic_loglin": cands["log-linear"], "step_d0": best_step[1],
                     "step_ratio": best_step[2], "exp_lambda": best_exp[1], "exp_ratio": best_exp[2],
                     "r2_exp": 1 - best_exp[0] / max(r_flat, 1e-12), "r2_step": 1 - best_step[0] / max(r_flat, 1e-12),
                     "r2_loglin": 1 - r_log / max(r_flat, 1e-12)})
    return pd.DataFrame(rows, columns=SHAPE_COLS)


def fine_profile(Xr, t, d, min_exposure, edges=SHAPE_EDGES):
    """Counts, exposures and median distances of the fine bands holding >= min_exposure host molecules."""
    b = band_index(d, edges)
    cnts, tots, mids = [], [], []
    for i in range(len(edges)):
        s = b == i
        if t[s].sum() < min_exposure:
            continue
        cnts.append(np.asarray(Xr[s].sum(axis=0)).ravel())
        tots.append(float(t[s].sum()))
        mids.append(float(np.median(d[s])))
    return np.array(cnts), np.array(tots), np.array(mids)


def factor_tables(units, d, edges, near_um, far_um, offset=XFORM_OFFSET_UM, min_units=5, min_share=0.005):
    """Host factor shares of the kept units by band (with units, mean molecules, host share and cells per unit),
    and per factor its mean share, slope of the share per doubling of distance (least squares on x(d); no test)
    and the mean share near (< near_um) and far (>= far_um). Source: islet_distance.py run_stats (factor composition;
    the Spearman test is left out)."""
    T = units.table
    Fm = units.F
    labels = band_labels(edges)
    b = band_index(d, edges)
    rows = []
    for i, lab in enumerate(labels):
        s = b == i
        if s.sum() < min_units:
            continue
        tot = Fm[s].sum()
        r = {"band": lab, "n_units": int(s.sum()), "molecules_per_unit": float(T["n_all"].to_numpy()[s].mean()),
             "host_frac": float(T["host_frac"].to_numpy()[s].mean()),
             "cells_per_unit": float(T["n_cells"].to_numpy()[s].mean())}
        for fi, k in enumerate(units.strata):
            r[f"F{k}"] = float(Fm[s][:, fi].sum() / max(tot, 1))
        rows.append(r)
    fs = Fm / np.maximum(Fm.sum(1, keepdims=True), 1)
    xc = xform(d, offset)
    trend = []
    for fi, k in enumerate(units.strata):
        if not len(fs) or fs[:, fi].mean() < min_share:
            continue
        slope = float(np.polyfit(xc, fs[:, fi], 1)[0]) if len(np.unique(xc)) > 1 else np.nan
        trend.append({"factor": int(k), "mean_share": float(fs[:, fi].mean()), "slope_per_doubling": slope,
                      f"share_lt{near_um:g}": float(fs[d < near_um, fi].mean()) if (d < near_um).any() else np.nan,
                      f"share_ge{far_um:g}": float(fs[d >= far_um, fi].mean()) if (d >= far_um).any() else np.nan})
    return pd.DataFrame(rows), pd.DataFrame(trend)


# ================================================================ meta-analysis

META_STAT_COLS = ["beta", "se", "z", "p", "q", "tau2", "I2", "n_donors", "donors_agree", "donor_betas"]


def estimates_in(df):
    """Estimate names with <name>_beta, <name>_se and <name>_z columns, in column order."""
    cols = list(df.columns)
    return [c[:-5] for c in cols if c.endswith("_beta") and f"{c[:-5]}_se" in cols and f"{c[:-5]}_z" in cols]


# Subset estimates that keep the structure distance and borrow the null sd of their parent test when they have none
# of their own (islet_meta.py dataset_meta specs: minor, clean, near300, smallislet, largeislet -> null_sd of frac;
# clean_dens -> null_sd of dens). The factor strata F<k> are subsets of the frac test in the same way.
CAL_FROM_FRAC = ("minor", "near", "clean", "sizeS", "sizeL")
CAL_FROM_DENS = ("clean_dens",)


def null_sd_column(name, columns):
    """The column whose null sd calibrates estimate `name` in a table with these columns, or None: its own
    <name>_null_sd, else frac_null_sd for minor, near, clean, sizeS, sizeL and F<k>, dens_null_sd for clean_dens."""
    cols = set(columns)
    if f"{name}_null_sd" in cols:
        return f"{name}_null_sd"
    if name in CAL_FROM_DENS:
        parent = "dens"
    elif name in CAL_FROM_FRAC or (name.startswith("F") and len(name) > 1):
        parent = "frac"
    else:
        return None
    return f"{parent}_null_sd" if f"{parent}_null_sd" in cols else None


def meta_estimate(frames, donors, name, calibrate=False):
    """One estimate across Samples: per gene, fixed effect within each donor (stats.fixed_effect over its Samples),
    then DerSimonian-Laird across donors (stats.dersimonian_laird, stats.heterogeneity for I2); q = stats.bh over the
    genes with a finite p. calibrate: each Sample's se multiplied by max(1, null sd), the null sd column chosen by
    null_sd_column (a table without one is left out of the calibrated estimate).
    frames: {label: per-gene stats DataFrame indexed by gene}; donors: {label: donor}.
    Source: islet_meta.py meta_column."""
    per_donor = {}
    for lab, df in frames.items():
        if f"{name}_beta" not in df or f"{name}_se" not in df:
            continue
        b, se, z = df[f"{name}_beta"], df[f"{name}_se"], df[f"{name}_z"]
        if calibrate:
            sd_col = null_sd_column(name, df.columns)
            if sd_col is None:
                continue
            se = se * np.maximum(df[sd_col].fillna(1.0), 1.0)
        ok = np.isfinite(z) & np.isfinite(b) & np.isfinite(se) & (se > 0)
        per_donor.setdefault(donors[lab], []).append(pd.DataFrame({"b": b[ok], "se": se[ok]}))
    if not per_donor:
        return None
    genes = sorted(set().union(*[set(t.index) for L in per_donor.values() for t in L]))
    rows = []
    for g in genes:
        bs, ses, dn = [], [], []
        for d, L in per_donor.items():
            bb = [t.at[g, "b"] for t in L if g in t.index]
            ss = [t.at[g, "se"] for t in L if g in t.index]
            if not bb:
                continue
            fb, fs = stats.fixed_effect(bb, ss)
            bs.append(fb)
            ses.append(fs)
            dn.append(d)
        if not bs:
            continue
        res = stats.dersimonian_laird(bs, ses)
        _, I2 = stats.heterogeneity(bs, ses)
        z = res.estimate / res.se if res.se > 0 else np.nan
        agree = int(sum(np.sign(bs) == np.sign(res.estimate))) if res.estimate != 0 else 0
        rows.append({"gene": g, "beta": res.estimate, "se": res.se, "z": z, "p": res.p, "tau2": res.tau2, "I2": I2,
                     "n_donors": len(bs), "donors_agree": agree,
                     "donor_betas": ";".join(f"{d}:{b:.3f}" for d, b in zip(dn, bs))})
    M = pd.DataFrame(rows).set_index("gene") if rows else pd.DataFrame(columns=META_STAT_COLS)
    if len(M):
        p = M["p"].to_numpy(float)
        q = np.full(len(p), np.nan)
        ok = np.isfinite(p)
        if ok.any():
            q[ok] = stats.bh(p[ok])
        M.insert(4, "q", q)
    return M


def meta_table(frames, donors):
    """Every estimate present in the per-Sample stats tables, plain and (where null_sd_column finds a null sd)
    calibrated, joined
    per gene as <estimate>_<beta|se|z|p|q|tau2|I2|n_donors|donors_agree|donor_betas>, plus the summed totals and the
    per-Sample frac z. Source: islet_meta.py dataset_meta (gene part)."""
    names = []
    for df in frames.values():
        for n in estimates_in(df):
            if n not in names:
                names.append(n)
    out = None
    for n in names:
        for cal in (False, True):
            if cal and not any(null_sd_column(n, df.columns) for df in frames.values()):
                continue
            m = meta_estimate(frames, donors, n, calibrate=cal)
            if m is None or not len(m):
                continue
            m.columns = [f"{n}{'_cal' if cal else ''}_{c}" for c in m.columns]
            out = m if out is None else out.join(m, how="outer")
    if out is None:
        return pd.DataFrame()
    tot = [df["total"].rename(lab) for lab, df in frames.items() if "total" in df]
    if tot:
        out["total_counts"] = pd.concat(tot, axis=1).sum(axis=1).reindex(out.index)
    zs = [df["frac_z"].rename(lab) for lab, df in frames.items() if "frac_z" in df]
    if zs:
        zs = pd.concat(zs, axis=1).reindex(out.index)
        out["frac_z_per_sample"] = zs.round(2).apply(lambda r: ";".join(f"{k}:{v}" for k, v in r.items()), axis=1)
        out["n_samples_frac_absz_gt3"] = (zs.abs() > 3).sum(axis=1)
    sort = next((c for c in ("excl_cal_z", "frac_cal_z", "frac_z") if c in out), None)
    if sort:
        out = out.sort_values(sort)
    return out.reset_index()


def pool_bands(bands, donors):
    """Band tables (BAND_COLS, with a 'label' column) pooled per donor: counts, exposures and units summed;
    per10k and per_unit recomputed. Source: islet_meta.py dataset_meta (band part)."""
    L = bands.copy()
    L["donor"] = L["label"].map(donors)
    D = L.groupby(["gene", "donor", "band", "d_start", "d_end"], as_index=False, sort=False).agg(
        count=("count", "sum"), exposure=("exposure", "sum"), units=("units", "sum"))
    D["per10k"] = D["count"] / D["exposure"].clip(lower=1) * 1e4
    D["per_unit"] = D["count"] / D["units"].clip(lower=1)
    return D


def rim_contrast(D, rim_um, far_um, min_counts=50):
    """Per gene: the donor-wise log2(rim / far) of per10k (pseudocount 0.1) and per_unit (0.01), rim = bands ending at
    or before rim_um, far = bands starting at or after far_um; mean, sd, min, max and the donors agreeing in sign
    with the mean (aggregation; the one-sample t test of the source is not in stats.py). Genes with fewer than
    min_counts rim + far molecules in a donor leave that donor out. Source: islet_meta.py dataset_meta (rim part)."""
    rim = D[D["d_end"] <= rim_um].groupby(["gene", "donor"]).agg(c=("count", "sum"), n=("exposure", "sum"),
                                                                   u=("units", "sum"))
    far = D[D["d_start"] >= far_um].groupby(["gene", "donor"]).agg(c=("count", "sum"), n=("exposure", "sum"),
                                                                     u=("units", "sum"))
    J = pd.merge(rim, far, left_index=True, right_index=True, suffixes=("_rim", "_far")).dropna()
    if not len(J):
        return pd.DataFrame()
    J["log2_frac"] = np.log2((J.c_rim / J.n_rim * 1e4 + 0.1) / (J.c_far / J.n_far * 1e4 + 0.1))
    J["log2_dens"] = np.log2((J.c_rim / J.u_rim.clip(lower=1) + 0.01) / (J.c_far / J.u_far.clip(lower=1) + 0.01))
    J["counts_total"] = J.c_rim + J.c_far
    out = []
    for g, grp in J.groupby(level=0):
        grp = grp[grp.counts_total >= min_counts]
        if not len(grp):
            continue
        r = {"gene": g, "n_donors": len(grp), "counts": float(grp.counts_total.sum()),
             "donor_log2_frac": ";".join(f"{d}:{v:.3f}" for (_, d), v in grp["log2_frac"].items())}
        for col in ("log2_frac", "log2_dens"):
            v = grp[col].to_numpy()
            r[f"{col}_mean"] = float(v.mean())
            r[f"{col}_sd"] = float(v.std(ddof=1)) if len(v) > 1 else np.nan
            r[f"{col}_min"], r[f"{col}_max"] = float(v.min()), float(v.max())
            r[f"{col}_agree"] = int((np.sign(v) == np.sign(v.mean())).sum())
        out.append(r)
    R = pd.DataFrame(out)
    return R.sort_values("log2_frac_mean") if len(R) else R


def shape_summary(shapes):
    """Best-shape counts per gene over Samples, with median length scale, step position and R2 values.
    Source: islet_meta.py dataset_meta (shape part)."""
    if not len(shapes):
        return pd.DataFrame()
    return shapes.groupby("gene").agg(
        n_samples=("best", "size"), n_flat=("best", lambda s: int((s == "flat").sum())),
        n_step=("best", lambda s: int((s == "step").sum())),
        n_exp=("best", lambda s: int((s == "exponential").sum())),
        n_loglin=("best", lambda s: int((s == "log-linear").sum())),
        median_lambda_um=("exp_lambda", "median"), median_step_d0=("step_d0", "median"),
        median_r2_exp=("r2_exp", "median"), median_r2_step=("r2_step", "median"),
        median_r2_loglin=("r2_loglin", "median")).reset_index()


# ================================================================ band coordinates (curved layered tissue)

def polar_band(cx, cy, x, y, theta0, theta1, nbins=180, q=(0.01, 0.99)):
    """Inner and outer boundary radii of a band around (cx, cy), per angle bin, from the points (x, y) of the band
    mask. Returns (edges, r_in, r_out), smoothed over 5 bins; angles in degrees, counter-clockwise from +x (y up).
    theta1 < theta0 wraps through 180. Bins with fewer than 5 points are interpolated.
    Source: roi_story.py polar_band."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    th = np.degrees(np.arctan2(y - cy, x - cx))
    theta0, theta1 = float(theta0), float(theta1)
    if theta1 < theta0:                     # wrap through 180
        th = np.where(th < theta0, th + 360, th)
        theta1 += 360
    r = np.hypot(x - cx, y - cy)
    edges = np.linspace(theta0, theta1, nbins + 1)
    rin, rout = np.full(nbins, np.nan), np.full(nbins, np.nan)
    b = np.digitize(th, edges) - 1
    for k in range(nbins):
        m = b == k
        if m.sum() >= 5:
            rin[k], rout[k] = np.quantile(r[m], q[0]), np.quantile(r[m], q[1])
    for a in (rin, rout):
        ok = ~np.isnan(a)
        if not ok.any():
            raise UserFixableError("no angle bin holds 5 band points: check --center, --theta and the band mask")
        a[~ok] = np.interp(np.flatnonzero(~ok), np.flatnonzero(ok), a[ok])
        a[:] = np.convolve(np.pad(a, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    return edges, rin, rout


def band_coords(cx, cy, edges, rin, rout, x, y):
    """Per point: angle (deg, the unwrapping of polar_band), arc position (um along the band's mid-line from
    edges[0]), relative depth (0 = outer surface, 1 = inner surface) and the local thickness (um). Points outside
    the angular range get NaN arc and depth. Source: roi_story.py band_coords."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    th = np.degrees(np.arctan2(y - cy, x - cx))
    if edges[-1] > 180:
        th = np.where(th < edges[0], th + 360, th)
    r = np.hypot(x - cx, y - cy)
    centers = (edges[:-1] + edges[1:]) / 2
    ri = np.interp(th, centers, rin)
    ro = np.interp(th, centers, rout)
    depth = (ro - r) / np.maximum(ro - ri, 1e-6)
    mid = (rin + rout) / 2
    seg = np.radians(np.diff(edges)) * mid
    arc_edges = np.concatenate([[0], np.cumsum(seg)])
    arc = np.interp(th, edges, arc_edges)
    out = (th < edges[0]) | (th > edges[-1])
    depth[out] = np.nan
    arc[out] = np.nan
    return th, arc, depth, ro - ri


def band_polygon(cx, cy, edges, rin, rout):
    """The band as a polygon (outer boundary along the angles, then the inner one back), um."""
    from shapely.geometry import Polygon
    centers = np.radians((edges[:-1] + edges[1:]) / 2)
    outer = np.c_[cx + rout * np.cos(centers), cy + rout * np.sin(centers)]
    inner = np.c_[cx + rin * np.cos(centers), cy + rin * np.sin(centers)][::-1]
    poly = Polygon(np.r_[outer, inner])
    return poly if poly.is_valid else poly.buffer(0)


def parse_depth(spec):
    """--depth N (N equal relative-depth bins) or E0,E1,.. (relative-depth edges in 0..1) -> edges."""
    s = str(spec).strip()
    try:
        if "," not in s:
            n = int(s)
            if n < 1:
                raise ValueError
            return np.linspace(0.0, 1.0, n + 1)
        v = np.array([float(t) for t in s.split(",") if t.strip()])
    except ValueError:
        raise UserFixableError(f"--depth needs a number of bins N or relative-depth edges E0,E1,.. in 0..1, got "
                               f"'{spec}'") from None
    if len(v) < 2 or v[0] < 0 or v[-1] > 1 or (np.diff(v) <= 0).any():
        raise UserFixableError(f"--depth edges must increase within 0..1, got '{spec}'")
    return v


def parse_pair(spec, what):
    try:
        a, b = (float(t) for t in str(spec).split(","))
    except ValueError:
        raise UserFixableError(f"{what} needs two numbers A,B, got '{spec}'") from None
    return a, b
