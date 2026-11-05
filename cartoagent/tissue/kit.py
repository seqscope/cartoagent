"""The domain kit: coarse tissue domains and their Tissue classes from a small-K punkst domain model on a `fit prep` directory.

Library only (the tissue-domains pipeline wires it). Ported from carto-ops cartoops/kit.py (see PROVENANCE.tsv).

  1 labels      argmax factor per hexagon of each seed fit's results.tsv (the COARSE domain model, K about 24, never the
                fine program model: program-level argmax shatters tissues into program patches)
  2 smooth      6-NN majority vote (kit.smooth_iters rounds) on the first seed (the reference); the other seeds only feed
                the seed-stability report (G2 ARI)
  3 domains     equal-label connected components linked within 1.6 x pitch, kept at >= FLOOR hexagons
  4 floor       an AREA: kit.area_floor_hex18 hexagons of 280.6 um^2 (an 18 um hexagon) / this lattice's hexagon area,
                never under kit.area_floor_min_hex. Floor descent (kit.floor_descent): when fewer than kit.band_min domains
                reach the gap rule's band at the floor, steps 3-5 are redone at the area / each of kit.floor_rungs (e.g.
                1, 2, 4) and the rung is recorded (kit_report floor_rung, floor_area_um2). Only a band failure descends; a
                ratio or sides failure of the cut never does
  5 profiles    per-domain gene COUNTS from one pass over hex.txt (each hex row onto its results row within 0.6 pitch)
  6 cut         the gap rule on the per-domain NEAREST-NEIGHBOUR cosine of sqrt-profiles: the largest gap in kit.band with
                >= kit.gap_sides_frac of the domains on each side, accepted when >= kit.gap_ratio x the median gap; else
                NO-CLEAN-CUT. NO-CLEAN-CUT is a result, not an error: no classes are built and kit_report says cut None.
                With section ids (sections.hexagon_sections), each domain's nearest neighbour is searched among the
                domains of its own Tissue section only
  7 classes     average linkage on 1 - cosine, cut at 1 - CUT, over every domain on the slide (the Tissue classes)

Outputs in <out>/: kit_report.txt, domain_map.npz (x, y, raw, sm10, dom, tot), classes.tsv (only with a cut),
prof_genes_x_domains.tsv.gz (gene rows x DOM<id> columns, integer counts), seeds.tsv (role, path, bytes, md5 of every
seed results.tsv the kit read), kit.provenance.json. A descended kit with a cut adds two report-only reads (nothing gated):
class_sections.tsv (domains per class per Tissue section) and class_seed_ari.tsv (each other seed as the kit's reference
at the chosen floor, its own cut and classes, class ARI against seed 1 over hexagons classed in both).

One seed is allowed (a kit from a Catalog model of K about 24 written by `fit prep`): the seed-stability ARI and the class
ARI are then 'not measured', and kit_report says so (seed_ari line).

The kit is slide-wide: components cannot cross glass wider than 1.6 pitch, the floor is an absolute area, and the classes
pool every domain. The one per-section step is the gap rule's nearest-neighbour search; the cut it finds is applied
slide-wide, so classes still link domains across Tissue sections. One section (or no ids) is the slide-wide rule exactly.
A domain alone in its section has no neighbour (cosine -1: below the band, counted in the sides rule).

Values (docs/adr/0006-parameter-files.md): every gate value is a Parameter-file key of module `kit` (KEYS); a missing one
exits 4 (params.ParamsRequired) before any file is read. Stays in code (PHYSICAL lattice geometry): the 1.6 x pitch
component link (first ring of a hexagonal lattice: 1 p < 1.6 p < sqrt(3) p), the 0.6 x pitch hex-row -> results-row join
and the 280.6 um^2 area of an 18 um hexagon. UI only: the top-6 genes of classes.tsv and the 1 % class log line.
Coordinates: a `fit prep` directory is in Catalog micrometres, so units_per_um defaults to 1 (CONVENTION).
"""
import gzip
import hashlib
import logging
import os
import time

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from cartoagent import hexgrid, tools
from cartoagent import params as params_mod
from cartoagent.errors import UserFixableError

_LOG = logging.getLogger("cartoagent")

HEX_AREA_18 = 280.6                       # um^2 of one hexagon at an 18 um pitch: (sqrt 3 / 2) 18^2 = 280.59, rounded to 0.1 as
                                          # the kit of record used it (PHYSICAL; the area -> hexagon roundings depend on it)
LINK, JOIN = 1.6, 0.6                     # x pitch: component link, results join (PHYSICAL, see the module docstring)
MODULE = "kit"
KEYS = ("k_dom", "smooth_iters", "smooth_ladder", "floor_sweep", "knee_frac", "area_floor_hex18", "area_floor_min_hex",
        "floor_rungs", "floor_descent", "band", "band_min", "gap_sides_frac", "gap_ratio", "seed_unstable_ari")
UNITS_PER_UM = 1.0                        # CONVENTION: `fit prep` writes Catalog micrometres
NOT_MEASURED = "not measured"


class KitError(UserFixableError, ValueError):
    """A kit input or kit directory the user can fix (exit 4)."""


def _log_default(msg):
    _LOG.info(msg)


# ------------------------------------------------------------------ values ------------------------------------------
def as_params(params):
    """A cartoagent.params.Params from a Params, a dict returned by kit_params / peel_params, or None (no Parameter file)."""
    if params is None:
        return params_mod.Params.none()
    if isinstance(params, params_mod.Params):
        return params
    if isinstance(params, dict) and "_params" in params:
        return params["_params"]
    raise TypeError(f"params must be a cartoagent.params.Params, got {type(params).__name__}")


def flag_of(flags, key):
    """flags: {key: (option string, value) or value} from the caller (the pipeline's command line); None when not given."""
    f = (flags or {}).get(key)
    if f is None:
        return None
    name, value = f if isinstance(f, (tuple, list)) and len(f) == 2 and isinstance(f[0], str) else (f"{key} argument", f)
    return None if value is None else (name, value)


def resolve(params, module, keys, flags=None):
    """{key: value} of module.keys: the caller's flag, else the Parameter files; a missing one exits 4 (ParamsRequired)."""
    P = as_params(params)
    return {k: P.get(module, k, flag=flag_of(flags, k)) for k in keys}, P


def gate_class(P, module, key):
    for r in P.report():
        if r["module"] == module and r["key"] == key:
            return r.get("class") or "?"
    return "?"


def kit_params(params=None, flags=None):
    """The kit's gate values: every key of KEYS at once (a missing one exits 4, naming kit.<key>), plus area_floor_um2 =
    280.6 um^2 x area_floor_hex18. Returns {key: value, '_params': Params, '_module': 'kit'}; a dict this function returned
    is passed through."""
    if isinstance(params, dict) and params.get("_module") == MODULE and not flags:
        return params
    p, P = resolve(params, MODULE, KEYS, flags)
    try:
        p["band"] = tuple(float(v) for v in p["band"])
        p["floor_rungs"] = tuple(int(v) for v in p["floor_rungs"])
        p["smooth_ladder"] = tuple(int(v) for v in p["smooth_ladder"])
        p["floor_sweep"] = tuple(int(v) for v in p["floor_sweep"])
    except (TypeError, ValueError):
        raise KitError("kit.band, kit.floor_rungs, kit.smooth_ladder and kit.floor_sweep must be lists of numbers") from None
    if len(p["band"]) != 2 or not p["band"][0] < p["band"][1]:
        raise KitError(f"kit.band: [low, high] with low < high, got {list(p['band'])}")
    if not p["floor_rungs"] or any(r <= 0 for r in p["floor_rungs"]):
        raise KitError(f"kit.floor_rungs: positive divisors, got {list(p['floor_rungs'])}")
    p["area_floor_um2"] = HEX_AREA_18 * float(p["area_floor_hex18"])
    p["_params"], p["_module"] = P, MODULE
    return p


def _band_txt(band):
    """The search band as the logs print it ([0.50, 0.999])."""
    return f"[{band[0]:.2f}, {band[1]:g}]"


def _gate(prm, key, msg):
    """A gate report line in the cartoagent log (never into an output file, so the outputs do not depend on it)."""
    _LOG.info(f"GATE kit.{key}={prm[key]} ({gate_class(prm['_params'], MODULE, key)}) {msg}")


# ------------------------------------------------------------------ segmentation ------------------------------------
def smooth(lab, nbr, iters, nlab):
    """Iterated majority vote over each row's neighbours (nbr (N, 6)) and itself; ties -> the lowest label."""
    cur = lab.copy()
    N = len(cur)
    base = np.arange(N, dtype=np.int64) * nlab
    for _ in range(iters):
        flat = (cur[nbr].astype(np.int64) + base[:, None]).ravel()
        cnt = np.bincount(flat, minlength=N * nlab).reshape(N, nlab)
        cnt[np.arange(N), cur] += 1
        cur = cnt.argmax(1).astype(cur.dtype)
    return cur


def segment(x, y, raw, nlab=None, *, pitch, sm=None, iters=None, params=None):
    """6-NN majority x iters -> components at 1.6 pitch (raw units). Returns sm, comp, adjacency (all pairs within 1.6
    pitch). `sm` given -> the smoothing step is skipped. nlab / iters None -> kit.k_dom / kit.smooth_iters (read only when
    smoothing runs)."""
    xy = np.column_stack([x, y])
    tree = cKDTree(xy)
    if sm is None:
        if nlab is None or iters is None:
            prm = kit_params(params)
            nlab = prm["k_dom"] if nlab is None else nlab
            iters = prm["smooth_iters"] if iters is None else iters
        nbr = tree.query(xy, k=7)[1][:, 1:]
        sm = smooth(raw, nbr, iters, nlab)
    pr = tree.query_pairs(r=pitch * LINK, output_type="ndarray")
    n = len(x)
    adj = csr_matrix((np.ones(2 * len(pr), np.int8),
                      (np.r_[pr[:, 0], pr[:, 1]], np.r_[pr[:, 1], pr[:, 0]])), shape=(n, n))
    same = pr[sm[pr[:, 0]] == sm[pr[:, 1]]]
    g = csr_matrix((np.ones(len(same)), (same[:, 0], same[:, 1])), shape=(n, n))
    comp = connected_components(g, directed=False)[1]
    return sm, comp, adj


def components(lab, tree, floor, pitch):
    """(component id or -1 below floor, number kept, sizes) of equal-label components linked within 1.6 pitch."""
    pairs = tree.query_pairs(r=pitch * LINK, output_type="ndarray")
    same = pairs[lab[pairs[:, 0]] == lab[pairs[:, 1]]]
    Gm = csr_matrix((np.ones(len(same)), (same[:, 0], same[:, 1])),
                    shape=(len(lab),) * 2)
    n, comp = connected_components(Gm, directed=False)
    sizes = np.bincount(comp)
    keep = sizes >= floor
    return np.where(keep[comp], comp, -1), int(keep.sum()), sizes


def area_floor(pitch_um, area_um2=None, *, params=None):
    """Minimum domain size in hexagons on this lattice: area_um2 (None = the kit area floor) / hexagon area, at least
    kit.area_floor_min_hex."""
    prm = kit_params(params)
    area_um2 = prm["area_floor_um2"] if area_um2 is None else area_um2
    hex_area = HEX_AREA_18 * (pitch_um / 18.0) ** 2
    return max(prm["area_floor_min_hex"], int(round(area_um2 / hex_area)))


# ------------------------------------------------------------------ the cut and classes -----------------------------
def sqrt_cosine(prof):
    """Domain x domain cosine of sqrt-transformed share profiles (prof: domains x genes, counts; or domains x K, mean
    posteriors: the composition profile goes through the same transform, so every caller shares one metric)."""
    P = np.sqrt(prof / np.maximum(prof.sum(1, keepdims=True), 1e-300))
    Pn = P / np.maximum(np.linalg.norm(P, axis=1, keepdims=True), 1e-300)
    return Pn @ Pn.T


def nn_cosines(C, sections=None):
    """Each domain's nearest-neighbour cosine (C = sqrt_cosine), sorted DESCENDING. sections: one id per domain -> the
    neighbour among the domains of its own Tissue section only (a domain alone in its section scores -1)."""
    Cnn = C.copy()
    np.fill_diagonal(Cnn, -1.0)
    if sections is not None:
        sections = np.asarray(sections)
        if sections.shape != (len(C),):
            raise KitError(f"sections: one id per domain ({len(C)}), got {sections.shape}")
        if len(np.unique(sections)) > 1:
            Cnn[sections[:, None] != sections[None, :]] = -1.0
    return np.sort(Cnn.max(1))[::-1] if len(C) else np.zeros(0)


def band_count(pv, *, params=None):
    """Domains whose nearest-neighbour cosine is in the gap rule's search band (kit.band)."""
    lo, hi = kit_params(params)["band"]
    return int(((pv >= lo) & (pv <= hi)).sum())


def gap_cut(prof, log=None, sections=None, *, params=None):
    """The same-tissue cut re-measured from the data: (cut or None = NO-CLEAN-CUT, C = sqrt_cosine(prof)); the rule on each
    domain's NEAREST-NEIGHBOUR cosine (nn_cosines) is gap_rule. `log` given -> the kit's diagnostic lines. sections: one
    Tissue section id per domain -> each domain's nearest neighbour among the domains of its own section only; None or one
    section = the slide-wide rule exactly. C stays the slide-wide cosine (the classes are clustered on it)."""
    prm = kit_params(params)
    C = sqrt_cosine(prof)
    if len(C) == 0:                                         # no domain at the floor
        if log:
            log("** NO-CLEAN-CUT: no domain at the floor **")
        return None, C
    pv = nn_cosines(C, sections)
    if sections is not None and log:
        us, cnt = np.unique(np.asarray(sections), return_counts=True)
        if len(us) > 1:
            log(f"nearest neighbour within each domain's Tissue section: {len(us)} sections, domains per "
                f"section {cnt.tolist()}; {int((cnt == 1).sum())} section(s) with a single domain (no neighbour)")
    if log:
        iu = np.triu_indices(len(C), 1)
        pa = np.sort(C[iu])[::-1]
        if len(pa):
            log(f"domain-pair cos_sqrtP: n={len(pa):,} max {pa[0]:.3f} median {np.median(pa):.3f} min {pa[-1]:.3f}")
        log(f"nearest-neighbour cos per domain: n={len(pv)} max {pv[0]:.3f} median {np.median(pv):.3f} min {pv[-1]:.3f}")
    return gap_rule(pv, log, params=prm), C


def gap_rule(pv, log=None, *, params=None):
    """Cut (or None) from nearest-neighbour cosines pv sorted DESCENDING. Gap search in kit.band (same-tissue fragments vs
    domains alone in their tissue; over all pairs the structure is invisible); both sides of a gap must hold
    >= kit.gap_sides_frac of the domains; the largest admissible gap must be >= kit.gap_ratio x the median positive gap in
    the band. Fewer than kit.band_min domains in the band -> None."""
    prm = kit_params(params)
    (lo, hi), bmin, sides, bar = prm["band"], prm["band_min"], prm["gap_sides_frac"], prm["gap_ratio"]
    band = pv[(pv >= lo) & (pv <= hi)]
    if len(band) < bmin:
        if log:
            log(f"** NO-CLEAN-CUT: {len(band)} domains in {_band_txt(prm['band'])} (< {bmin}) **")
        return None
    gaps = band[:-1] - band[1:]
    n_hi = np.searchsorted(-pv, -band[:-1], side="left") + 1
    ok = (n_hi >= sides * len(pv)) & ((len(pv) - n_hi) >= sides * len(pv))
    cand = np.where(ok, gaps, -1)
    gi = int(cand.argmax())
    med = float(np.median(gaps[gaps > 0])) if (gaps > 0).any() else 0.0
    ratio = cand[gi] / med if med > 0 else 0.0
    cut = float((band[gi] + band[gi + 1]) / 2) if ratio >= bar else None
    if log:
        log("top gaps in the search band (width: hi -> lo | domains above):")
        for j in np.argsort(cand)[::-1][:5]:
            if cand[j] > 0:
                log(f"    {gaps[j]:.4f}: {band[j]:.3f} -> {band[j+1]:.3f} | {int(n_hi[j]):,} of {len(pv):,} domains")
        log(f"largest gap {cand[gi]:.4f} vs median gap {med:.5f} -> ratio {ratio:.1f}x (bar {bar:g}x)")
        log(f"CUT = {cut:.3f} (re-derived from this dataset's own nearest-neighbour distribution)" if cut is not None else
            f"** NO-CLEAN-CUT: largest gap < {bar:g}x median spacing (or <{sides * 100:g}% of domains on a side) in "
            f"[{lo:g},{hi:g}] - no class map is built for this dataset **")
    return cut


def kit_classes(C, cut):
    """Class id (1-based, fcluster) per domain: average linkage on 1 - C, cut at distance 1 - cut (the kit's own call; the
    distance matrix is not symmetrised, unlike record_cls's re-derivation)."""
    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import squareform
    D = np.clip(1 - C, 0, None)
    np.fill_diagonal(D, 0)
    Z = linkage(squareform(D, checks=False), method="average")
    return fcluster(Z, t=1 - cut, criterion="distance")


def adjusted_rand(a, b):
    """ARI from the contingency table."""
    ua, ia = np.unique(a, return_inverse=True)
    ub, ib = np.unique(b, return_inverse=True)
    C = np.zeros((len(ua), len(ub)), np.int64)
    np.add.at(C, (ia, ib), 1)
    n = C.sum()

    def c2(x):
        return (x.astype(np.float64) * (x - 1) / 2).sum()

    sij, sa, sb = c2(C), c2(C.sum(1)), c2(C.sum(0))
    exp = sa * sb / max(c2(np.array([n])), 1e-300)
    mx = (sa + sb) / 2
    return float((sij - exp) / (mx - exp)) if mx != exp else 1.0


# ------------------------------------------------------------------ inputs (fit prep files) -------------------------
def read_features(path):
    """Feature names in hex-file index order: the first column of the prep's own hex.feature.stats.tsv."""
    return hexgrid.read_features(path)


def read_hex_index(path):
    """(keys, x, y, molecules int64) per hex.txt row, through hexgrid.iter_hex (which checks every line)."""
    ks, xs, ys, tot = [], [], [], []
    for k, hx, hy, nm, _ in hexgrid.iter_hex(path):
        ks.append(k); xs.append(hx); ys.append(hy); tot.append(nm)
    return ks, np.array(xs, np.float64), np.array(ys, np.float64), np.array(tot, np.int64)


def read_labels(path, k, box=None):
    """(keys, x, y, argmax factor int16) of a K-factor results.tsv (hexgrid.read_results). `box` = (xmin, xmax, ymin, ymax):
    rows outside are skipped (a spatial pilot). The label is the factor's column position 0..K-1."""
    r = hexgrid.read_results(path)
    if r.theta.shape[1] != k:
        raise KitError(f"{path}: not a K={k} model ({r.theta.shape[1]} factors)")
    x, y = r.xy[:, 0], r.xy[:, 1]
    keep = np.ones(len(x), bool) if not box else ((box[0] <= x) & (x <= box[1]) & (box[2] <= y) & (y <= box[3]))
    lab = r.theta.argmax(1).astype(np.int16) if len(x) else np.zeros(0, np.int16)
    ks = [kk for kk, m in zip(r.keys, keep) if m]
    return ks, x[keep].copy(), y[keep].copy(), lab[keep]


def crop_box(path, frac, log=_log_default):
    """Central sub-box holding ~frac of the bounding-box AREA of a results file (one coarse pass)."""
    xs, ys = [], []
    with open(path) as fh:
        fh.readline()
        for i, line in enumerate(fh):
            if i % 37:
                continue
            p = line.split("\t", 3)
            xs.append(float(p[1])); ys.append(float(p[2]))
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hw, hh = (x1 - x0) * np.sqrt(frac) / 2, (y1 - y0) * np.sqrt(frac) / 2
    log(f"pilot crop: x [{cx-hw:.0f},{cx+hw:.0f}] y [{cy-hh:.0f},{cy+hh:.0f}] "
        f"of extent x [{x0:.0f},{x1:.0f}] y [{y0:.0f},{y1:.0f}]")
    return (cx - hw, cx + hw, cy - hh, cy + hh)


def _last_wins(target, idx, vals):
    """target[idx] = vals where a repeated index keeps its LAST value (in idx order)."""
    if not len(idx):
        return
    r = idx[::-1]
    u, first = np.unique(r, return_index=True)
    target[u] = vals[::-1][first]


def domain_profiles(hexfile, tree, dom, F, pitch, box=None, hex_sec=None, chunk=50000):
    """One hex.txt pass: (prof (n_domains, F) float64 gene counts, tot (N,) molecules per results row, dom_ids, n_line),
    plus row_sec (N,) when hex_sec is given. Each hex row goes to its nearest results row within 0.6 pitch; rows without
    one are skipped. A second hex row on one results row adds to the profile and its total replaces the first's (the last
    row wins). hex_sec: one section id per hex-file line -> row_sec = the section of the hex row placed on each results row
    (the last row wins, as for tot; -1 = none)."""
    dom = np.asarray(dom)
    dom_ids = {int(d): i for i, d in enumerate(sorted(set(dom[dom >= 0].tolist())))}
    lut = np.full(int(dom.max()) + 1 if len(dom) and dom.max() >= 0 else 1, -1, np.int64)
    for d, i in dom_ids.items():
        lut[d] = i
    prof = np.zeros((len(dom_ids), F))
    tot = np.zeros(len(dom))
    row_sec = None if hex_sec is None else np.full(len(dom), -1, np.int64)
    state = {"n_line": 0, "li": -1}
    buf = []

    def flush():
        if not buf:
            return
        li = np.array([b[0] for b in buf], np.int64)
        xy = np.array([[b[1], b[2]] for b in buf], np.float64)
        dd, ii = tree.query(xy, distance_upper_bound=pitch * JOIN)
        ok = np.isfinite(dd)
        toks = [b[3] for b in buf]
        s = np.array([int(t[:, 1].sum()) if len(t) else 0 for t in toks], np.float64)
        for t in toks:
            if len(t) and int(t[:, 0].max()) >= F:
                raise KitError(f"{hexfile}: gene index {int(t[:, 0].max())} >= F={F}: the feature list does not match "
                               "the hex build")
        oi = np.flatnonzero(ok)
        if row_sec is not None:
            _last_wins(row_sec, ii[oi], np.asarray(hex_sec)[li[oi]])
        _last_wins(tot, ii[oi], s[oi])
        dsel = [j for j in oi if dom[ii[j]] >= 0 and len(toks[j])]
        if dsel:
            rows = np.concatenate([np.full(len(toks[j]), lut[dom[ii[j]]], np.int64) for j in dsel])
            tk = np.concatenate([toks[j] for j in dsel])
            np.add.at(prof, (rows, tk[:, 0]), tk[:, 1].astype(np.float64))
        buf.clear()

    for li, (_, hx, hy, _, tk) in enumerate(hexgrid.iter_hex(hexfile)):
        state["li"] = li
        if box and not (box[0] <= hx <= box[1] and box[2] <= hy <= box[3]):
            continue
        state["n_line"] += 1
        buf.append((li, hx, hy, tk))
        if len(buf) >= chunk:
            flush()
    flush()
    if hex_sec is not None:
        if state["li"] + 1 != len(hex_sec):
            raise KitError(f"sections: {len(hex_sec)} ids for {state['li'] + 1} hex rows")
        return prof, tot, dom_ids, state["n_line"], row_sec
    return prof, tot, dom_ids, state["n_line"]


def domain_sections(dom, dom_ids, row_sec):
    """Tissue section per domain (in dom_ids order): the majority section of its rows that carry one (ties: the lower id)."""
    out = np.empty(len(dom_ids), np.int64)
    for d, i in dom_ids.items():
        s = row_sec[(dom == d) & (row_sec >= 0)]
        if not len(s):
            raise KitError(f"domain {d}: no row with a Tissue section")
        out[i] = np.bincount(s).argmax()
    return out


def section_values(params=None):
    """(hexagon_gap_um, hexagon_min_mm2, hexagon_small_slide_share or UNMEASURED) of module sections: the values
    sections="auto" reads. build() reads them before any file, so a missing one exits 4 before the seeds are read."""
    P = as_params(params)
    return (P.get("sections", "hexagon_gap_um"), P.get("sections", "hexagon_min_mm2"),
            P.get("sections", "hexagon_small_slide_share", default=params_mod.UNMEASURED))


def section_ids(sections, x, y, pitch_um, units_per_um=UNITS_PER_UM, params=None):
    """Tissue section id per hex row: "auto" = sections.hexagon_sections (pieces apart by more than
    sections.hexagon_gap_um of glass; sections.hexagon_min_mm2 and, when needed, sections.hexagon_small_slide_share from
    the Parameter files); an (N,) array of ids 0..S-1; None = one section."""
    if isinstance(sections, str):
        if sections != "auto":
            raise KitError(f"sections must be 'auto', an array of section ids or None, not {sections!r}")
        from cartoagent.sections import hexagon_sections
        gap, min_mm2, share = section_values(params)
        return hexagon_sections(np.column_stack([x, y]) / units_per_um, pitch_um, gap_um=gap, min_mm2=min_mm2,
                                small_slide_share=None if params_mod.is_unmeasured(share) else share)
    sec = np.zeros(len(x), np.int64) if sections is None else np.asarray(sections, np.int64)
    if len(sec) != len(x) or (len(sec) and (sec.min() < 0 or len(np.unique(sec)) != sec.max() + 1)):
        raise KitError("sections: one id per hex row, ids 0..S-1 with no empty id")
    return sec


def _hex_classes(dom, dom_ids, cl):
    """Class per kit row (-1 = sub-floor) from the domain map and the class of each domain (dom_ids order)."""
    lut = np.full(int(dom.max()) + 2 if len(dom) else 1, -1, np.int64)
    for d, i in dom_ids.items():
        lut[d] = cl[i]
    return np.where(dom >= 0, lut[dom], -1)


def descended_reads(out, dom, dom_ids, cl, dsec, others, hexfile, tree, F, pitch, box, sec_arr, floor, log, params=None):
    """Report-only reads of a descended kit (no threshold, nothing gated): class_sections.tsv (domains per class per Tissue
    section) and class_seed_ari.tsv (each other seed's components at the same floor taken as the kit's reference: its own
    profiles, cut and classes; class ARI against seed 1 over the hexagons classed in both). One extra hex pass per other
    seed. One seed: class_seed_ari.tsv has no rows and the class ARI is 'not measured'."""
    kc = _hex_classes(dom, dom_ids, cl)
    ds = np.zeros(len(cl), np.int64) if dsec is None else np.asarray(dsec, np.int64)
    secs = sorted(set(ds.tolist()))
    multi_hex = 0
    with open(f"{out}/class_sections.tsv", "w") as fh:
        fh.write("class\tn_domains\tn_hex\tn_sections\t" + "\t".join(f"s{v}" for v in secs) + "\n")
        for c in sorted(set(cl.tolist())):
            m = cl == c
            per = [int((ds[m] == v).sum()) for v in secs]
            nh = int((kc == c).sum())
            ns = sum(1 for v in per if v)
            multi_hex += nh if ns >= 2 else 0
            fh.write(f"{c}\t{int(m.sum())}\t{nh}\t{ns}\t" + "\t".join(map(str, per)) + "\n")
    share = multi_hex / max(int((kc >= 0).sum()), 1)
    aris = []
    with open(f"{out}/class_seed_ari.tsv", "w") as fh:
        fh.write("seed\tfloor\tn_domains\tcut\tn_classes\tn_hex_both\tclass_ari_vs_s1\n")
        for si, od in enumerate(others, 2):
            if sec_arr is None:
                po, _, oids, _ = domain_profiles(hexfile, tree, od, F, pitch, box)
                osec = None
            else:
                po, _, oids, _, rs = domain_profiles(hexfile, tree, od, F, pitch, box, sec_arr)
                osec = domain_sections(od, oids, rs)
            ocut, oC = gap_cut(po, None, osec, params=params)
            ari, ncl, nboth = "n/a", 0, 0
            if ocut is not None:
                ocl = kit_classes(oC, ocut)
                ncl = len(set(ocl.tolist()))
                okc = _hex_classes(od, oids, ocl)
                both = (kc >= 0) & (okc >= 0)
                nboth = int(both.sum())
                if nboth >= 2:
                    ari = f"{adjusted_rand(kc[both], okc[both]):.3f}"
            aris.append(ari)
            fh.write(f"s{si}\t{floor}\t{len(oids)}\t{ocut}\t{ncl}\t{nboth}\t{ari}\n")
    log(f"descended kit (report only): classes in >=2 sections: {share:.3f} of classed hexagons; class ARI "
        + (" / ".join(f"s1-s{si} {a}" for si, a in enumerate(aris, 2)) if aris else f"{NOT_MEASURED} (one seed)")
        + " (class_sections.tsv, class_seed_ari.tsv)")
    return share, aris if aris else NOT_MEASURED


# ------------------------------------------------------------------ build -------------------------------------------
def composition_profiles(results, dom, dom_ids, k):
    """Composition profile per domain (n_domains, k): the mean K=k posterior over the domain's rows of one results.tsv
    whose rows are the kit's rows in order (read_labels without a crop). Rows sum to 1 up to the posterior's rounding."""
    P = hexgrid.read_results(results).theta
    if P.shape != (len(dom), k):
        raise KitError(f"{results}: {P.shape} posteriors vs {len(dom)} kit rows x K={k}")
    prof = np.zeros((len(dom_ids), k))
    m = dom >= 0
    idx = np.array([dom_ids[int(d)] for d in dom[m]], np.int64)
    np.add.at(prof, idx, P[m])
    prof /= np.maximum(np.bincount(idx, minlength=len(dom_ids)), 1)[:, None]
    if not np.allclose(prof.sum(1), 1, atol=1e-2):
        raise KitError(f"{results}: composition profiles do not sum to 1: not posteriors")
    return prof


def write_seeds(results, out):
    """<out>/seeds.tsv: which seed files built this kit (role, absolute path, bytes, md5)."""
    with open(f"{out}/seeds.tsv", "w") as fh:
        fh.write("role\tpath\tbytes\tmd5\n")
        for i, r in enumerate(results):
            h = hashlib.md5()
            with open(r, "rb") as src:
                for b in iter(lambda: src.read(1 << 20), b""):
                    h.update(b)
            fh.write(f"{'reference' if i == 0 else 'other'}\t{os.path.abspath(r)}\t{os.path.getsize(r)}\t{h.hexdigest()}\n")


def prep_inputs(prep_dir):
    """(hex, meta, features) paths of a `fit prep` directory (hexgrid.prep_paths), checked to exist."""
    p = hexgrid.prep_paths(prep_dir)
    for key in ("hex", "meta", "features"):
        if not p[key].exists():
            raise KitError(f"{prep_dir}: no {p[key].name}: not a `cartoagent fit prep` directory")
    return str(p["hex"]), str(p["meta"]), str(p["features"])


def build(hexfile, features, results, pitch_um, out, name, units_per_um=UNITS_PER_UM, k=None, crop=0.0, log=None,
          sections=None, floor_descent=None, profile="gene", area_um2=None, *, params=None, flags=None):
    """Build the kit into `out`. hexfile / features: a `fit prep` directory's hex.txt and hex.feature.stats.tsv
    (prep_inputs); results = K=k results.tsv paths over its rows, the first is the reference seed (one seed is allowed:
    the seed ARIs are then 'not measured'). sections: one Tissue section id per hex-file row, "auto"
    (sections.hexagon_sections) or None (one section) -> the gap rule's nearest neighbour within each domain's section.
    floor_descent: fewer than kit.band_min domains in the gap rule's band -> the floor steps down kit.floor_rungs (False =
    the single floor). profile: "gene" (the gene count profile) or "composition" (the reference seed's mean K=k posterior
    per domain) for the cut and the classes; a composition kit also records the gene cut (cut_gene: the peel's cross-round
    tests compare beds of different rounds, whose refits share genes but not factors). area_um2: the rung-0 floor area.
    params: a cartoagent.params.Params (module kit); k / floor_descent / area_um2 None -> kit.k_dom / kit.floor_descent /
    the kit area floor; every other gate value comes from it, and a missing one exits 4 before any file is read. flags:
    {key: (option, value)} from the caller's command line, which win over the Parameter files. Returns a summary dict
    (cut None = NO-CLEAN-CUT; n_sections = sections holding a domain; floor_rung = the rung the kit stopped at; seed_ari:
    the G2 ARIs, or 'not measured' with one seed; gates)."""
    log = log or _log_default
    t0 = time.time()
    fl = dict(flags or {})
    for key, v in (("k_dom", k), ("floor_descent", floor_descent)):
        if v is not None:
            fl[key] = (f"{key} argument", v)
    prm = kit_params(params, fl)                            # every kit value, read once, before any work
    k = prm["k_dom"]
    floor_descent = prm["floor_descent"]
    area_um2 = prm["area_floor_um2"] if area_um2 is None else float(area_um2)
    FLOOR_RUNGS, BAND_MIN = prm["floor_rungs"], prm["band_min"]
    if profile not in ("gene", "composition"):
        raise KitError(f"profile must be 'gene' or 'composition', not {profile!r}")
    if crop and profile == "composition":
        raise KitError("a composition kit reads the reference posteriors uncropped: no crop")
    if not results:
        raise KitError("the kit needs at least one seed results.tsv")
    if isinstance(sections, str):
        if sections != "auto":
            raise KitError(f"sections must be 'auto', an array of section ids or None, not {sections!r}")
        section_values(prm)                                 # sections.* values: a missing one exits 4 before any read
    os.makedirs(out, exist_ok=True)
    pitch_um = float(pitch_um)
    pitch = pitch_um * units_per_um                         # raw units
    log(f"=== DOMAIN KIT: {name} === lattice {pitch_um:.0f}um (pitch {pitch} raw units), {len(results)} seed(s)"
        + (f"  SPATIAL PILOT crop={crop}" if crop else ""))
    featnames = read_features(features)
    F = len(featnames)
    log(f"features (from the hex build's own stats file): {F:,}")

    box = crop_box(results[0], crop, log) if crop else None
    maps, tree = [], None
    for si, rpath in enumerate(results):
        _, x, y, lab = read_labels(rpath, k, box)
        log(f"seed {si + 1}: {len(x):,} hexagons, {len(np.unique(lab))} live topics ({time.time()-t0:.0f}s)")
        if tree is None:
            xy0 = np.column_stack([x, y])
            tree = cKDTree(xy0)
            nbr = tree.query(xy0, k=7)[1][:, 1:]
            n_ref = len(x)
        if len(x) != n_ref:
            raise KitError(f"seed {si + 1}: hexagon count differs ({len(x)} vs {n_ref})")
        maps.append(dict(x=x, y=y, raw=lab, nbr=nbr))
    m0 = maps[0]
    if isinstance(sections, str):
        _, hx, hy, _ = read_hex_index(hexfile)
        sections = section_ids(sections, hx, hy, pitch_um, units_per_um, prm)

    log("-- smoothing sweep (components at each floor) --")
    sweep_rows = []
    ITERS = prm["smooth_iters"]
    sm10 = smooth(m0["raw"], m0["nbr"], ITERS, k) if ITERS not in prm["smooth_ladder"] else None
    for it in prm["smooth_ladder"]:
        sm = smooth(m0["raw"], m0["nbr"], it, k)
        for fl_ in prm["floor_sweep"]:
            _, ndom, _ = components(sm, tree, fl_, pitch)
            sweep_rows.append((it, fl_, ndom))
        log(f"  iters={it:<3} " + " ".join(f"floor{f_}:{n}" for (i_, f_, n) in sweep_rows if i_ == it))
        if it == ITERS:
            sm10 = sm

    _, _, sizes10 = components(sm10, tree, 1, pitch)
    sz = np.sort(sizes10[sizes10 > 0])[::-1]
    cum = np.cumsum(sz) / sz.sum()
    knee = int(sz[min(np.searchsorted(cum, prm["knee_frac"]), len(sz) - 1)])
    sec_arr = None if sections is None else np.asarray(sections, np.int64)
    sm_other = [smooth(m["raw"], m["nbr"], ITERS, k) for m in maps[1:]]
    seed_ari = NOT_MEASURED
    for rung in range(len(FLOOR_RUNGS)):                    # floor descent: rung 0 is the single-floor kit, line for line
        area = area_um2 / FLOOR_RUNGS[rung]
        FLOOR = area_floor(pitch_um, area, params=prm)
        log(f"floor: min domain area {area:,.0f} um^2 / hex area {HEX_AREA_18 * (pitch_um / 18.0) ** 2:.1f} um^2 -> "
            f"FLOOR = {FLOOR} hexagons (knee diagnostic {knee}; swept ladder {list(prm['floor_sweep'])} reported above)"
            + (f" [floor descent rung {rung}: {area_um2:,.0f} / {FLOOR_RUNGS[rung]}]" if rung else ""))
        dom, ndom, _ = components(sm10, tree, FLOOR, pitch)
        subfloor = int((dom < 0).sum())
        log(f"domains: {ndom} at floor {FLOOR}; sub-floor/unassigned hexagons {subfloor:,} ({100*subfloor/len(dom):.1f}% of section)")

        others = []
        if not sm_other:
            log(f"G2 seed stability: {NOT_MEASURED} (one seed)")
        else:
            seed_ari = []
        for si, smo in enumerate(sm_other, 2):              # G2 seed stability (report)
            other = components(smo, tree, FLOOR, pitch)[0]
            others.append(other)
            both = (dom >= 0) & (other >= 0)
            if both.sum() < 2:                              # adjusted_rand of an empty overlap is 1.0: never report it
                log(f"G2 seed stability ARI(s1, s{si}) = n/a (no hexagon in a domain on both seeds)  ** SEED-UNSTABLE **")
                seed_ari.append("n/a")
                continue
            ari = adjusted_rand(dom[both], other[both])
            seed_ari.append(round(ari, 4))
            log(f"G2 seed stability ARI(s1, s{si}) = {ari:.3f}" + ("  ** SEED-UNSTABLE **" if ari < prm["seed_unstable_ari"] else ""))

        log("-- streaming hex file for per-domain profiles + density --")
        dsec = None
        if sec_arr is None:
            prof, tot, dom_ids, n_line = domain_profiles(hexfile, tree, dom, F, pitch, box)
        else:
            prof, tot, dom_ids, n_line, row_sec = domain_profiles(hexfile, tree, dom, F, pitch, box, sec_arr)
            dsec = domain_sections(dom, dom_ids, row_sec)
        log(f"streamed {n_line:,} hex rows; section molecules {tot.sum():,.0f} ({time.time()-t0:.0f}s)")
        cprof = composition_profiles(results[0], dom, dom_ids, k) if profile == "composition" else prof
        nb = band_count(nn_cosines(sqrt_cosine(cprof), dsec), params=prm)
        if nb >= BAND_MIN or not floor_descent or rung == len(FLOOR_RUNGS) - 1:
            break
        log(f"floor descent: {nb} domains in the band (< {BAND_MIN}) at {FLOOR} hexagons -> rung {rung + 1} "
            f"({area_um2 / FLOOR_RUNGS[rung + 1]:.0f} um^2)")
    n_sec = 1 if dsec is None or not len(dsec) else len(np.unique(dsec))
    _gate(prm, "area_floor_hex18", f"-> {FLOOR} hexagons at {pitch_um:g} um (rung {rung}): {subfloor:,} of {len(dom):,} kit rows "
          f"in no domain; {ndom} domains kept")
    _gate(prm, "band_min", f"band {_band_txt(prm['band'])}: {nb} of {len(dom_ids)} domains in the band at the final floor")

    if profile == "composition":
        log("-- gene profile (cut_gene: the peel's cross-round tests) --")
        cut_gene = gap_cut(prof, log, dsec, params=prm)[0]
        log(f"-- composition profile (K={k} mean posterior, reference seed): the cut and the classes --")
    CUT, C = gap_cut(cprof, log, dsec, params=prm)
    class_ari = None
    if CUT is not None:
        cl = kit_classes(C, CUT)
        log(f"classes: {len(set(cl))} from {ndom} domains at cut {CUT:.3f}")
        with open(f"{out}/classes.tsv", "w") as fh:
            fh.write("class\tn_domains\tn_hex\ttop_genes\n")
            for c in sorted(set(cl)):
                members = [d for d, i in dom_ids.items() if cl[i] == c]
                nh = int(sum((dom == d).sum() for d in members))
                agg = prof[[dom_ids[d] for d in members]].sum(0)
                top_g = ";".join(f"{featnames[g]}:{agg[g]/max(agg.sum(),1)*1e4:.0f}"
                                 for g in np.argsort(agg)[::-1][:6])
                fh.write(f"{c}\t{len(members)}\t{nh}\t{top_g}\n")
                if nh >= 0.01 * len(dom):
                    log(f"  C{c}: {nh:,} hex, {len(members)} doms | {top_g}")
        if rung > 0 and profile == "composition":
            log("descended reads (class_sections, class_seed_ari) not computed: they classify on gene profiles")
        elif rung > 0:                                      # a descended kit: report-only reads for the user's ruling
            class_ari = descended_reads(out, dom, dom_ids, cl, dsec, others, hexfile, tree, F, pitch, box, sec_arr, FLOOR,
                                        log, params=prm)[1]

    np.savez_compressed(f"{out}/domain_map.npz", dom=dom, tot=tot, x=m0["x"], y=m0["y"], raw=m0["raw"], sm10=sm10)
    ids = sorted(dom_ids)
    iprof = prof.astype(np.int64)
    with gzip.open(f"{out}/prof_genes_x_domains.tsv.gz", "wt") as fh:
        fh.write("gene\t" + "\t".join(f"DOM{d}" for d in ids) + "\n")
        for gi in range(F):
            fh.write(featnames[gi] + "\t" + "\t".join(map(str, iprof[:, gi])) + "\n")
    if profile == "composition":
        with gzip.open(f"{out}/prof_comp_x_domains.tsv.gz", "wt") as fh:
            fh.write("factor\t" + "\t".join(f"DOM{d}" for d in ids) + "\n")
            for f in range(k):
                fh.write(f"{f}\t" + "\t".join(f"{v:.9g}" for v in cprof[:, f]) + "\n")
    with open(f"{out}/kit_report.txt", "w") as fh:
        fh.write(f"dataset\t{name}\nlattice_um\t{pitch_um}\nn_hex\t{len(dom)}\n")
        fh.write(f"n_domains\t{ndom}\nfloor\t{FLOOR}\nknee\t{knee}\n")
        fh.write(f"subfloor_hex\t{subfloor}\ncut\t{CUT}\n")
        fh.write(f"section_molecules\t{tot.sum():.0f}\n")
        for it, f_, n in sweep_rows:
            fh.write(f"sweep_iters{it}_floor{f_}\t{n}\n")
        if n_sec > 1:                                       # one section: the single-section report byte for byte
            fh.write(f"nn_sections\t{n_sec}\n")
        if rung > 0 or (floor_descent and CUT is None):     # a rung-0 kit with a cut: the single-floor report byte for byte
            fh.write(f"floor_rung\t{rung}\n")
        if rung > 0 or area_um2 != prm["area_floor_um2"]:
            fh.write(f"floor_area_um2\t{area_um2 / FLOOR_RUNGS[rung]:.1f}\n")
        if profile == "composition":                        # a gene kit: the report byte for byte
            fh.write(f"profile\tcomposition\ncut_gene\t{cut_gene}\n")
        if len(results) == 1:                               # several seeds: the report byte for byte
            fh.write(f"seed_ari\t{NOT_MEASURED}\n")
    gates = prm["_params"].report()
    outputs = [f"{out}/{f}" for f in ("kit_report.txt", "domain_map.npz", "prof_genes_x_domains.tsv.gz", "seeds.tsv")]
    tools.write_provenance(f"{out}/kit", inputs={"hex": os.path.abspath(hexfile), "features": os.path.abspath(features),
                                                  "results": [os.path.abspath(r) for r in results]},
                           outputs=outputs, params={"gates": gates, "pitch_um": pitch_um, "units_per_um": units_per_um,
                                                    "profile": profile, "crop": crop},
                           notes="domain kit (cartoagent.tissue.kit)")
    write_seeds(results, out)                               # last: a failed rebuild never pairs old outputs with new seeds
    log(f"WROTE {out}/")
    return dict(cut=CUT, floor=FLOOR, n_domains=ndom, n_hex=len(dom), knee=knee, subfloor_hex=subfloor,
                section_molecules=float(tot.sum()), n_sections=n_sec, floor_rung=rung, seed_ari=seed_ari,
                class_seed_ari=class_ari, gates=gates, out=out)


def build_from_prep(prep_dir, results, pitch_um, out, name, **kw):
    """build() on a `fit prep` directory: its hex.txt and hex.feature.stats.tsv, with `results` the seed fits over its rows
    (e.g. <prep>/<model>.results.tsv, or `fit lda` outputs)."""
    hexfile, _, features = prep_inputs(prep_dir)
    return build(hexfile, features, results, pitch_um, out, name, **kw)


# ------------------------------------------------------------------ record classes ----------------------------------
def read_profiles(path):
    """(domain ids, prof (n_domains, genes) float64, C-contiguous) from a prof_genes_x_domains.tsv.gz."""
    with gzip.open(path, "rt") as fh:
        cols = fh.readline().rstrip("\n").split("\t")[1:]
        rows = [l.rstrip("\n").split("\t")[1:] for l in fh]
    prof = np.ascontiguousarray(np.array(rows, dtype=np.float64).reshape(len(rows), len(cols)).T)
    return [int(c[3:]) for c in cols], prof


def read_report(kit_dir):
    """kit_report.txt of a domain kit as a dict of strings (cut 'None' = NO-CLEAN-CUT)."""
    path = os.path.join(kit_dir, "kit_report.txt")
    if not os.path.exists(path):
        raise KitError(f"{kit_dir}: no kit_report.txt: not a domain kit directory")
    with open(path) as fh:
        return dict(l.rstrip("\n").split("\t", 1) for l in fh if "\t" in l)


def profile_file(kit):
    """The profile file a kit's cut and classes were made on (kit = read_report)."""
    return "prof_comp_x_domains.tsv.gz" if kit.get("profile") == "composition" else "prof_genes_x_domains.tsv.gz"


def record_cls(kit_dir, dom, n_master=None, ridx=None):
    """Tissue class of record per kit row (-1 = sub-floor), re-derived from the kit's profiles at its own cut and checked
    against its classes.tsv (the kit does not persist its domain -> class map). dom = the kit's domain_map 'dom'; with
    n_master / ridx (rows' positions in a master, hexgrid.to_master) the classes are placed on the master instead.
    A NO-CLEAN-CUT kit has no classes: KitError (exit 4, also a ValueError)."""
    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import squareform
    kit = read_report(kit_dir)
    if kit.get("cut", "None") == "None":
        raise KitError(f"{kit_dir}: NO-CLEAN-CUT kit, no tissue classes to record")
    ids, prof = read_profiles(f"{kit_dir}/{profile_file(kit)}")
    D = np.clip(1 - sqrt_cosine(prof), 0, None)
    np.fill_diagonal(D, 0)
    if len(ids) == 1:
        cl = np.ones(1, np.int64)
    else:
        cl = fcluster(linkage(squareform((D + D.T) / 2, checks=False), method="average"),
                      t=1 - float(kit["cut"]), criterion="distance")
    d2c = {d: int(c) for d, c in zip(ids, cl)}
    with open(f"{kit_dir}/classes.tsv") as fh:
        n_ref = sum(1 for _ in fh) - 1
    if len(set(d2c.values())) != n_ref:
        raise KitError(f"{kit_dir}: the class map re-derived from {profile_file(kit)} does not reproduce classes.tsv "
                       f"({len(set(d2c.values()))} vs {n_ref} classes)")
    kc = np.array([d2c.get(int(d), -1) for d in dom], np.int64)
    return kc if ridx is None else hexgrid.on_master(n_master, ridx, kc)
