"""The peel-and-refit loop: Tissue regions (beds) that return across seed fits, on a `fit prep` directory.

Library only (the tissue-domains pipeline wires it). Ported from carto-ops cartoops/peel.py (see PROVENANCE.tsv).

Round 0 segments the whole-slide seed fits of the domain model (punkst results.tsv over the prep's hex.txt rows, argmax;
usually three, K = peel.k): 6-NN majority vote (kit.smooth_iters), then equal-label connected components at 1.6 pitch;
the reference (seed 1) domains are its components holding >= floor rows. Gene-count profiles per domain are streamed from
hex.txt; classes = average linkage on sqrt-profile cosine cut at the domain kit's cut. A class is STABLE when its
split-tolerant union Jaccard against each other seed's components is >= peel.bar; stable classes become beds. The
in-tissue rows no bed holds (the residue) are refitted alone (K = peel.k, one fit per seed) by an injectable `fit`
(default punkst_fit: punkst topic-model through tools.run), segmented and classed again at the same cut, and so on.

  rim       every residue fit carries one ring of peeled in-tissue rows (within 1.1 pitch) as context; a stable residue
            domain that matches a bed it touches (sqrt-cosine >= cut) EXTENDS that bed.
  merge     a domain's candidates are all beds holding >= peel.rim_share of its rim rows that it matches; same-tissue
            candidates merge into the largest (merge_same_tissue) and the domain extends the survivor.
  classveto two beds merge only when the modal record class (the kit's Tissue class) over each bed's in-tissue rows is the
            same and known.
  gate      in a residue round where the gap rule certifies no cut, no new bed opens (extensions still happen).
  stop      peel.empty consecutive rounds that peel nothing, residue < peel.min_share of the in-tissue rows, or round
            peel.maxr; the terminal residue is one RESIDUE bed, so every in-tissue row ends in exactly one bed.

In-tissue = molecules >= peel.dense_frac x the mean molecules per row of the row's Tissue section. Fits, classes, the
residue share and the stop rule stay slide-wide.

Two draws are mandatory (run_draw with draw 1 and 2, which can run as parallel jobs, then compare_draws): the draw of
record is the one with the larger stable share, and every bed of record is listed with its split-tolerant return in the
other draw; a bed is draw-dependent when it needed > 1 attempt or returns < peel.bar. Round 0 is the same in both draws
(the same seed fits); the residue refits of draw n use seeds (n - 1) x S + 1 .. n x S for S seeds. carto-ops ran both
draws with seeds 1..S and relied on punkst's run-to-run variation; with --reproducible-init (on by default, ADR 0005) a
same-seed refit is identical, so the draws would not differ.

Values (docs/adr/0006-parameter-files.md): module `peel` (PEEL_KEYS, FIT_KEYS for the residue fits) plus the kit's
smoothing iterations and gap rule (module `kit`) and, for sections "auto", the `sections` module's hexagon_* keys; a
missing one exits 4. Stays in code: the hexagon area / pitch^2 and the one-ring rim radius (PHYSICAL lattice geometry:
one ring of a hexagonal lattice lies at 1 p, the next at sqrt(3) p, and 1 p < 1.1 p < sqrt(3) p), the majority rules of
the returns (> 0.5 / >= 0.5 of a component or bed: CONVENTION), the top-6 genes label (UI).

Known risk (open for a ruling, kept as ported): ret_split scores the other draw's RESIDUE bed like any bed, so a stable bed
holding most of a small residue returns 1.0 there.
"""
import csv
import functools
import inspect
import json
import logging
import os
import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial import cKDTree
from scipy.spatial.distance import squareform

from cartoagent import fitprep, hexgrid, tools
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tissue.kit import (KitError, as_params, gap_cut, gate_class, kit_params, read_hex_index, read_labels,
                                   read_report, record_cls, resolve, section_ids, segment)

_LOG = logging.getLogger("cartoagent")

HEX_UM2 = 3 ** 0.5 / 2       # hexagon area / pitch^2 (PHYSICAL)
RIM_RING = 1.1               # rim = peeled in-tissue rows within one ring (x pitch, PHYSICAL)
MODULE = "peel"
PEEL_KEYS = ("bar", "k", "empty", "maxr", "min_share", "dense_frac", "rim_share", "floor_hex18", "result_missing_max")
FIT_KEYS = ("fit_min_count_train", "fit_minibatch", "fit_unit_epochs", "fit_min_epochs")
DRAWS = (1, 2)
UNITS_PER_UM = 1.0           # CONVENTION: `fit prep` writes Catalog micrometres
T0 = time.time()


class PeelError(UserFixableError, ValueError):
    """A peel input the user can fix (exit 4)."""


def log(msg):
    _LOG.info(f"[{time.time() - T0:7.0f}s] {msg}")


# ------------------------------------------------------------------ values ------------------------------------------
def peel_params(params=None, flags=None):
    """The peel's gate values: every key of PEEL_KEYS at once (a missing one exits 4, naming peel.<key>), plus floor_um2 =
    floor_hex18 x HEX_UM2 x 18^2 (the area of floor_hex18 hexagons at 18 um). -> {key: value, '_params', '_module'}."""
    if isinstance(params, dict) and params.get("_module") == MODULE and not flags:
        return params
    p, P = resolve(params, MODULE, PEEL_KEYS, flags)
    p["floor_um2"] = float(p["floor_hex18"]) * HEX_UM2 * 18.0 ** 2
    p["_params"], p["_module"] = P, MODULE
    return p


def fit_settings(params=None, flags=None):
    """The punkst residue-fit settings (peel.fit_* keys): {min_count_train, minibatch, unit_epochs, min_epochs}. A missing
    key exits 4."""
    if isinstance(params, dict) and params.get("_module") == "peel_fit":
        return params
    p, _ = resolve(params, MODULE, FIT_KEYS, flags)
    s = {k[len("fit_"):]: v for k, v in p.items()}
    s["_module"] = "peel_fit"
    return s


def _gate(prm, key, msg):
    _LOG.info(f"GATE peel.{key}={prm[key]} ({gate_class(prm['_params'], MODULE, key)}) {msg}")


def floor_hexagons(min_area_um2, pitch_um):
    """The domain floor as a hexagon count on a lattice of nominal pitch pitch_um."""
    return int(round(min_area_um2 / (HEX_UM2 * pitch_um ** 2)))


# ------------------------------------------------- returns ----------------------------------------------------------
def union_jaccard(ca, cb):
    """Split-tolerant return. Every component of cb is assigned to the component of ca that holds MORE THAN HALF of its
    rows, if any; a's match is the union of the components assigned to it. ca/cb on one row index, -1 = absent."""
    sa, sb = np.bincount(ca[ca >= 0]), np.bincount(cb[cb >= 0])
    m = (ca >= 0) & (cb >= 0)
    key = ca[m].astype(np.int64) * len(sb) + cb[m]
    u, inter = np.unique(key, return_counts=True)
    a, b = u // len(sb), u % len(sb)
    own = inter > 0.5 * sb[b]                       # at most one a per b can hold its majority
    I = np.bincount(a[own], weights=inter[own], minlength=len(sa))
    U = np.bincount(a[own], weights=sb[b[own]], minlength=len(sa))
    return I / np.maximum(sa + U - I, 1)


# ------------------------------------------------------------------- I/O ---------------------------------------------
def labels_on(path, K, keys, x, y, tol=hexgrid.JOIN_TOL):
    """Argmax labels of a results file placed on the rows (keys, x, y); rows the fit dropped get -1. tol: join_tol(pitch)."""
    ks, rx, ry, lab = read_labels(path, K)
    idx = hexgrid.to_master(ks, rx, ry, keys, x, y, tol=tol)
    out = np.full(len(keys), -1, np.int16)
    out[idx] = lab
    return out


def _line_tokens(line):
    """(n, 2) int64 [gene index, count] of one hex.txt line."""
    p = line.rstrip("\n").split("\t", 5)
    if len(p) < 6 or not p[5]:
        return np.zeros((0, 2), np.int64)
    return np.array(p[5].replace("\t", " ").split(), dtype=np.int64).reshape(-1, 2)


def _add(prof, d, tk):
    if len(tk):
        np.add.at(prof[d], tk[:, 0], tk[:, 1])


def profiles_from_lines(lines, dom, ndom, F):
    """Per-domain gene profile from hex lines aligned with `dom` (-1 = no domain)."""
    prof = np.zeros((ndom, F), np.int64)
    for line, d in zip(lines, dom):
        if d >= 0:
            _add(prof, d, _line_tokens(line))
    return prof


def profiles_from_file(hexfile, dom, ndom, F):
    """Same, streaming hex.txt through hexgrid.iter_hex (row i of the file <-> dom[i])."""
    prof = np.zeros((ndom, F), np.int64)
    for i, (_, _, _, _, tk) in enumerate(hexgrid.iter_hex(hexfile)):
        if dom[i] >= 0:
            _add(prof, dom[i], tk)
    return prof


def composition_on(path, K, keys, x, y, dom, ndom, tol=hexgrid.JOIN_TOL):
    """Composition profile per domain (ndom, K): the mean K posterior of a results file over each domain's rows that have a
    result. The factors are this fit's own, so the profile is comparable within its round only."""
    r = hexgrid.read_results(path)
    P = r.theta
    if P.shape[1] != K:
        raise PeelError(f"{path}: {P.shape[1]} topics, expected {K}")
    idx = hexgrid.to_master(None, r.xy[:, 0], r.xy[:, 1], keys, x, y, tol=tol)
    d = dom[idx]; m = d >= 0
    prof = np.zeros((ndom, K)); np.add.at(prof, d[m], P[m])
    n = np.bincount(d[m], minlength=ndom)
    if not (n > 0).all():
        raise PeelError(f"{path}: a domain without any posterior row")
    prof /= n[:, None]
    if not np.allclose(prof.sum(1), 1, atol=1e-2):
        raise PeelError(f"{path}: composition profiles do not sum to 1: not posteriors")
    return prof


read_kit = read_report                          # kit_report.txt as a dict of strings (one reader: tissue.kit)


def record_classes(source, keys, x, y, kit_dir=None, tol=hexgrid.JOIN_TOL):
    """Record Tissue class per master row (-1 = none). source = "kit": the domain kit's classes re-derived from its
    profiles at its cut (kit.record_cls; fcluster ids, 1-based) and placed on the rows through domain_map.npz; otherwise
    a path to an npz holding one `cls` per master row."""
    N = len(keys)
    if source != "kit":
        cls = np.load(source)["cls"].astype(np.int64)
        if len(cls) != N:
            raise PeelError(f"{source}: {len(cls)} record classes for {N} hex rows")
        return cls
    z = np.load(f"{kit_dir}/domain_map.npz")
    return record_cls(kit_dir, z["dom"], N, hexgrid.to_master(None, z["x"], z["y"], keys, x, y, tol=tol))


# ------------------------------------------------------- same-tissue tests ---------------------------------------------
def sqrt_cos(a, b):
    """Cosine between two profiles under the kit's sqrt transform (the metric gap_cut / classes_at use)."""
    assert len(a) == len(b), f"profiles of different spaces ({len(a)} vs {len(b)})"
    pa = np.sqrt(a / max(a.sum(), 1e-300)); pb = np.sqrt(b / max(b.sum(), 1e-300))
    return float(pa @ pb / max(np.linalg.norm(pa) * np.linalg.norm(pb), 1e-300))


def classes_at(C, cut):
    """0-based class per domain: average linkage on the symmetrised 1 - C, cut at 1 - cut."""
    D = np.clip(1 - C, 0, None); np.fill_diagonal(D, 0)
    if len(C) == 1:
        return np.zeros(1, np.int64)
    return fcluster(linkage(squareform((D + D.T) / 2, checks=False), method="average"),
                    t=1 - cut, criterion="distance") - 1


def merge_same_tissue(bed, beds, bed_prof, cands, cut, klass=None):
    """Beds a residue domain touches and matches are one tissue already cut apart. The largest candidate survives
    (ties -> lowest id); every other candidate whose profile passes the same-tissue test against the survivor (sqrt-cosine
    >= cut) is merged into it (rows relabelled, profile summed, `merged_into` logged). klass: bed -> record class; a
    candidate of a different or unknown (-1) class never merges. Returns (survivor, merged ids)."""
    size = {b: int((bed == b).sum()) for b in cands}
    kc = {b: klass(b) for b in cands} if klass else {}
    surv = max(cands, key=lambda b: (size[b], -b))
    merged = []
    for b in cands:
        if klass and (kc[b] < 0 or kc[b] != kc[surv]):
            continue
        if b != surv and sqrt_cos(bed_prof[surv], bed_prof[b]) >= cut:
            bed[bed == b] = surv; pb = bed_prof.pop(b)
            bed_prof[surv] = bed_prof[surv] + pb
            beds[surv]["n_hex"] += beds[b]["n_hex"]; beds[b]["n_hex"] = 0; beds[b]["merged_into"] = surv
            merged.append(b)
    return surv, merged


# ------------------------------------------------------------- one round ---------------------------------------------
def segment_round(x, y, labs, K, pitch, floor, iters):
    """labs: per-seed argmax arrays over the same rows (-1 = dropped); iters: majority-vote iterations (kit.smooth_iters).
    Returns per seed (sm, comp) and, for the reference (seed 0), dom (-1 sub-floor) + ndom."""
    maps = []
    for lab in labs:
        lab = lab.copy()
        miss = lab < 0
        if miss.any():                         # rows the fit dropped: borrow the nearest labelled row
            t = cKDTree(np.column_stack([x[~miss], y[~miss]]))
            lab[miss] = lab[~miss][t.query(np.column_stack([x[miss], y[miss]]))[1]]
        maps.append(segment(x, y, lab, K, pitch=pitch, iters=iters)[:2])
    comp0 = maps[0][1]
    sizes = np.bincount(comp0)
    keep = np.where(sizes >= floor)[0]
    remap = np.full(len(sizes), -1, np.int64); remap[keep] = np.arange(len(keep))
    return maps, remap[comp0], len(keep)


def matched_classes(cls_rows, comp):
    """Per row of another seed's map: the reference class its component is matched to by the return rule (a component
    goes to the class holding more than half of its rows; -1 = matched to none)."""
    ok = (cls_rows >= 0) & (comp >= 0)
    ncomp = int(comp.max()) + 1 if comp.size else 0
    best = np.full(max(ncomp, 1), -1, np.int64)
    if ok.any():
        key = comp[ok].astype(np.int64) * (int(cls_rows.max()) + 1) + cls_rows[ok]
        u, n = np.unique(key, return_counts=True)
        b, c = u // (int(cls_rows.max()) + 1), u % (int(cls_rows.max()) + 1)
        size = np.bincount(comp[comp >= 0], minlength=ncomp)
        win = n > 0.5 * size[b]
        best[b[win]] = c[win]
    return np.where(comp >= 0, best[np.maximum(comp, 0)], -1)


def dump_round(path, r, K, rx, ry, maps, cls_rows, stable, rets, isrim):
    """dump=True: one round's seed maps for a process figure (cls1 = the reference classes; cls2.. = each row's component
    matched to a reference class by the return rule). Nothing the run reads."""
    rim = isrim if len(isrim) == len(rx) else np.zeros(len(rx), bool)
    arrs = dict(round=r, K=K, x=np.asarray(rx, np.float32), y=np.asarray(ry, np.float32), cls1=cls_rows.astype(np.int16),
                stable=np.asarray(stable, bool), rets=np.asarray(rets, np.float32), rim=rim)
    for s, (sm, comp) in enumerate(maps, 1):
        arrs[f"sm{s}"] = sm.astype(np.int16)
        if s > 1:
            arrs[f"cls{s}"] = matched_classes(cls_rows, comp).astype(np.int16)
    np.savez_compressed(path, **arrs)


def stability(cls_rows, maps, bar):
    """Per class: return under every other seed (union Jaccard against that seed's components)."""
    rets = np.column_stack([union_jaccard(cls_rows, comp) for _, comp in maps[1:]])
    return rets, rets.min(1) >= bar


def in_tissue(tot, sec, dense_frac=None, *, params=None):
    """Rows with molecules >= dense_frac x the mean molecules per row of their Tissue section; the per-section cut values.
    dense_frac None -> peel.dense_frac (exit 4 when no Parameter file gives it)."""
    if dense_frac is None:
        dense_frac = peel_params(params)["dense_frac"]
    S = int(sec.max()) + 1
    dense = np.array([dense_frac * tot[sec == s].mean() for s in range(S)])
    return tot >= dense[sec], dense


# --------------------------------------------------------------- the loop --------------------------------------------
def run(hexfile, meta, features, seeds, kit_cut, record_cls, out, fit=None, *, pitch_um, units_per_um=UNITS_PER_UM,
        min_area_um2=None, name="peel", sections="auto", bar=None, k=None, empty=None, maxr=None, rim=True, merge=True,
        gate=True, classveto=True, master=None, dump=False, floor_hex=None, profile="gene", cut_gene=None, params=None,
        flags=None, fit_seeds=None):
    """The peel-and-refit loop (one draw). hexfile / meta / features: a `fit prep` directory's hex.txt, hex.json and the
    features file passed to the residue fits; seeds: >= 2 whole-slide K = k results.tsv over the hex rows (round 0, seed 1
    the reference); kit_cut: the domain kit's cut (round 0 and every round); record_cls: one record class per hex row (-1 =
    none; record_classes), used by classveto and the record tables; fit(hex, meta, features, K, seed, prefix) ->
    results.tsv path (default punkst_fit with the peel.fit_* settings; tests inject a mock); fit_seeds: the residue-fit
    seeds (default 1..len(seeds); run_draw sets them per draw). params: a cartoagent.params.Params (modules peel, kit,
    sections): min_area_um2 / bar / k / empty / maxr None -> peel.floor_um2 / bar / k / empty / maxr, and every other
    value comes from it (a missing one exits 4 before any file is read). Writes
    <out>/peel_<name>_{rows.npz,rounds.tsv,record.tsv,beds.tsv}, peel_<name>.provenance.json (and dump_rNN.npz when dump)
    and returns (bed per hex row, bed records, round records). floor_hex: the domain floor in hexagons, taken as is (a
    descended kit's integer floor). profile "composition" (a composition kit): each round's classes and its gap-rule gate
    use the mean seed-1 posterior per domain of that round's own fit, at the kit's cut; every test between rounds
    (extension to a bed, same-tissue merge) stays on gene profiles at cut_gene."""
    fl = dict(flags or {})
    for key, v in (("bar", bar), ("k", k), ("empty", empty), ("maxr", maxr)):
        if v is not None:
            fl[key] = (f"{key} argument", v)
    prm = peel_params(params, fl)                      # every peel value, read once, before any work
    kprm = kit_params(prm)                             # the kit's smoothing iterations and gap rule
    if fit is None:
        fit = make_punkst_fit(prm)                     # reads peel.fit_* now: a missing value exits 4 before any work
    min_area_um2 = prm["floor_um2"] if min_area_um2 is None else min_area_um2
    bar, k, empty, maxr = prm["bar"], prm["k"], prm["empty"], prm["maxr"]
    MIN_SHARE, RIM_SHARE, MISS = prm["min_share"], prm["rim_share"], prm["result_missing_max"]
    if len(seeds) < 2:
        raise PeelError(f"the peel needs at least two seed fits (stability is a return across seeds), got {len(seeds)}")
    fit_seeds = tuple(range(1, len(seeds) + 1)) if fit_seeds is None else tuple(int(s) for s in fit_seeds)
    if len(fit_seeds) != len(seeds):
        raise PeelError(f"{len(fit_seeds)} residue-fit seeds for {len(seeds)} seed fits")
    if profile not in ("gene", "composition"):
        raise PeelError(f"profile must be 'gene' or 'composition', not {profile!r}")
    if profile == "composition" and cut_gene is None:
        raise PeelError("a composition peel needs the kit's gene cut (cut_gene) for its cross-round tests")
    os.makedirs(out, exist_ok=True)
    meta_d = json.load(open(meta)); F = int(meta_d["n_features"])
    genes = [None] * F
    for g, i in meta_d["dictionary"].items():
        genes[i] = g
    pitch = pitch_um * units_per_um
    floor = floor_hexagons(min_area_um2, pitch_um) if floor_hex is None else int(floor_hex)
    tol = hexgrid.join_tol(pitch)
    log(f"{name}: master pass"); keys, x, y, tot = master or read_hex_index(hexfile); N = len(keys)
    sec = section_ids(sections, x, y, pitch_um, units_per_um, params=prm)
    intis, dense = in_tissue(tot, sec, prm["dense_frac"])
    _gate(prm, "dense_frac", f"in-tissue cut: {N - int(intis.sum()):,} of {N:,} rows below it ({len(dense)} section(s)); "
          f"floor {floor} hexagons (peel.floor_hex18 {prm['floor_hex18']} at 18 um)")
    log(f"{name}: {N:,} rows, in-tissue {intis.sum():,} (molecules >= {', '.join(f'{d:.1f}' for d in dense)} in "
        f"{len(dense)} section(s)); floor {floor} pitch {pitch}")
    record_cls = np.asarray(record_cls, np.int64)
    if len(record_cls) != N:
        raise PeelError(f"{len(record_cls)} record classes for {N} hex rows")
    bed = np.full(N, -1, np.int64); bed_round = np.full(N, -1, np.int64)
    beds, rounds = [], []
    # ---- round 0: the whole-slide seeds ----
    labs = [labels_on(p, k, keys, x, y, tol=tol) for p in seeds]
    for i, lab in enumerate(labs):                      # punkst --transform results are FILTERED, not 1:1
        miss = lab < 0
        log(f"r0 seed {i + 1}: {miss.sum()} rows without a result ({miss[intis].sum()} in-tissue); nearest label borrowed")
        if miss.mean() >= MISS:
            raise PeelError(f"seed {i + 1}: {miss.sum()} of {N} rows without a result (peel.result_missing_max {MISS})")
    maps, dom, ndom = segment_round(x, y, labs, k, pitch, floor, kprm["smooth_iters"])
    log(f"r0: {ndom} domains >= floor in the reference; sub-floor/unassigned {(dom < 0).sum():,}")
    prof = profiles_from_file(hexfile, dom, ndom, F)
    comp = profile == "composition"
    gcut, C = gap_cut(composition_on(seeds[0], k, keys, x, y, dom, ndom, tol=tol) if comp else prof, params=kprm)
    cut = kit_cut
    xcut = cut_gene if comp else cut               # cross-round tests: gene profiles, gene cut
    log(f"r0: gap-rule cut {gcut} vs kit cut of record {kit_cut:.4f} -> CUT_0 = {cut:.4f}"
        + (f" (composition profile; cross-round gene cut {xcut:.4f})" if comp else ""))
    cl = classes_at(C, cut)
    residue = intis.copy()                    # rows still to be explained
    lines = None                              # hex lines of the residue rows (kept in memory from round 1 on)
    rx, ry = x, y                             # the rows of the current round's maps
    r, Kr, streak = 0, k, 0                   # streak = consecutive rounds that peeled nothing
    bed_prof = {}                             # bed id -> aggregate gene profile
    isrim = np.zeros(0, bool)                 # per fit row of the current round: True = rim context row
    fit_records = []
    while True:
        cls_rows = np.where(dom >= 0, cl[np.maximum(dom, 0)], -1)
        ncls = int(cl.max()) + 1
        rets, stable = stability(cls_rows, maps, bar)
        if dump:
            dump_round(f"{out}/dump_r{r:02d}.npz", r, Kr, rx, ry, maps, cls_rows, stable, rets, isrim)
        share_before = residue.sum() / intis.sum()
        n_peel = n_gate = n_ext = n_merge = 0
        for c in range(ncls):
            members = np.where(cl == c)[0]
            rows = np.where(cls_rows == c)[0]
            agg = prof[members].sum(0); top = np.argsort(agg)[::-1][:6]
            topg = ";".join(f"{genes[g]}:{agg[g] / max(agg.sum(), 1) * 1e4:.0f}" for g in top)
            rec = dict(round=r, K=Kr, cls=c, n_domains=len(members), n_rows=len(rows), attempts=streak + 1,
                       returns=" ".join(f"{v:.3f}" for v in rets[c]), stable=int(stable[c]), top_genes=topg, extends="",
                       cos_to_bed="", rim_share="")
            if rim and r > 0 and stable[c]:                     # contiguity + identity: extend the bed a domain touches
                ext, keep_d, coss = {}, [], []
                for d in members:
                    drows = np.where(dom == d)[0]
                    rb = bed[res_idx[drows[isrim[drows]]]]
                    if merge:
                        cnt = np.bincount(rb) if len(rb) else np.zeros(0, int)
                        cands = [b for b in np.nonzero(cnt >= RIM_SHARE * len(rb))[0].tolist()
                                 if b in bed_prof and sqrt_cos(prof_res[d], bed_prof[b]) >= xcut]
                        coss.append(",".join(f"{b}:{sqrt_cos(prof_res[d], bed_prof[b]):.3f}" for b in cands) or "-")
                        if not cands:
                            keep_d.append(d); continue
                        kfn = None
                        if classveto:
                            def kfn(b):
                                rc = record_cls[(bed == b) & intis & (record_cls >= 0)]
                                return int(np.bincount(rc).argmax()) if len(rc) else -1
                        tb, mg = merge_same_tissue(bed, beds, bed_prof, cands, xcut, klass=kfn)
                        if mg:
                            n_merge += len(mg)
                            rec["merged"] = ";".join(f"{b}>{tb}" for b in mg) + (";" + rec["merged"] if rec.get("merged") else "")
                    else:
                        tb = int(np.bincount(rb).argmax()) if len(rb) else -1
                        cs = sqrt_cos(prof_res[d], bed_prof[tb]) if tb in bed_prof else 0.0
                        coss.append(f"{cs:.3f}")
                        if cs < xcut:
                            keep_d.append(d); continue
                    gl = res_idx[drows[~isrim[drows]]]; gl = gl[intis[gl] & (bed[gl] < 0)]
                    bed[gl] = tb; bed_round[gl] = r; beds[tb]["n_hex"] += len(gl)
                    bed_prof[tb] += prof_res[d]
                    ext[tb] = ext.get(tb, 0) + len(gl)
                rec["rim_share"] = f"{isrim[rows].mean():.3f}"; rec["cos_to_bed"] = " ".join(coss)
                if ext:
                    rec["extends"] = ";".join(f"{b}:{n}" for b, n in sorted(ext.items(), key=lambda t: -t[1])); n_ext += 1
                    if not keep_d:                              # every domain extended: nothing left to open a bed
                        rec["bed"] = -2; rec["n_hex"] = sum(ext.values()); n_peel += 1; beds.append(rec); continue
                    members = np.array(keep_d); rows = np.where(np.isin(dom, members))[0]
                    agg = prof_res[members].sum(0)
            if stable[c]:
                if gate and r > 0 and gcut is None:             # no certified cut -> no new bed; an extension still moved rows
                    rec["bed"] = -3; rec["n_hex"] = 0; n_gate += 1; n_peel += bool(rec.get("extends"))
                    beds.append(rec); continue
                gl = rows if r == 0 else res_idx[rows]          # residue-local -> master rows
                gl = gl[intis[gl] & (bed[gl] < 0)]
                bid = len(beds)
                bed[gl] = bid; bed_round[gl] = r
                rec["bed"] = bid; rec["n_hex"] = len(gl); bed_prof[bid] = agg.astype(np.float64).copy()
                n_peel += 1
            else:
                rec["bed"] = -1; rec["n_hex"] = 0
            beds.append(rec)
        residue = intis & (bed < 0)
        share_after = residue.sum() / intis.sum()
        streak = streak + 1 if n_peel == 0 else 0
        rounds.append(dict(round=r, K=Kr, n_domains=ndom, n_classes=ncls, peeled=n_peel, consolidated=0, gated=n_gate,
                           empty_streak=streak, extended=n_ext, merged=n_merge, rim_rows=int(isrim.sum()),
                           share_before=f"{share_before:.4f}", share_after=f"{share_after:.4f}",
                           gap_cut=f"{gcut:.4f}" if gcut else "none", cut_used=f"{cut:.4f}"))
        log(f"r{r}: K={Kr} classes {ncls} peeled {n_peel} (gated {n_gate}) residue {share_before:.3f} -> {share_after:.3f}")
        if streak >= empty or share_after < MIN_SHARE or r >= maxr:
            why = (("no class peeled" if empty == 1 else f"{streak} consecutive empty rounds") if streak >= empty
                   else (f"residue < {MIN_SHARE * 100:g} %" if share_after < MIN_SHARE else f"MAXR {maxr}"))
            log(f"STOP after round {r}: {why}"); rounds[-1]["stop"] = why
            break
        # ---- next round: residue fit ----
        r += 1
        res_idx = np.where(residue)[0]
        if rim:                                # one ring of peeled in-tissue rows around the residue, as context
            pe = np.where(intis & (bed >= 0))[0]
            dd, _ = cKDTree(np.column_stack([x[res_idx], y[res_idx]])).query(np.column_stack([x[pe], y[pe]]), k=1,
                                                                            distance_upper_bound=RIM_RING * pitch)
            fitm = residue.copy(); fitm[pe[np.isfinite(dd)]] = True
            res_idx = np.where(fitm)[0]; isrim = ~residue[res_idx]
            with open(hexfile) as fh:          # one file pass per round
                lines = [l for i, l in enumerate(fh) if fitm[i]]
            line_idx = res_idx.copy()
        elif lines is None:                    # one more file pass: keep the residue rows' hex lines
            with open(hexfile) as fh:
                lines = [l for i, l in enumerate(fh) if residue[i]]
            line_idx = res_idx.copy()
        else:                                  # shrink the in-memory lines to the new residue
            sel = residue[line_idx]
            lines = [l for l, s in zip(lines, sel) if s]; line_idx = line_idx[sel]
        assert np.array_equal(line_idx, res_idx)
        Kr = k
        rdir = f"{out}/r{r}"; os.makedirs(rdir, exist_ok=True)
        hexr = f"{rdir}/hex_res.txt"
        with open(hexr, "w") as fh:
            fh.writelines(lines)
        m2 = dict(meta_d); m2["n_units"] = len(lines)
        with open(f"{rdir}/hex_res.json", "w") as fh:
            json.dump(m2, fh)
        rx, ry, rkeys = x[res_idx], y[res_idx], [keys[i] for i in res_idx]
        log(f"r{r}: residue {residue.sum():,} rows ({share_after:.3f}) + rim {int(isrim.sum()):,}; fitting K={Kr} x "
            f"{len(fit_seeds)} seeds {list(fit_seeds)}")
        labs = []
        with ThreadPoolExecutor(seed_workers(fit, n_seeds=len(fit_seeds))) as ex:   # the seeds at once when cores allow
            fits = list(ex.map(lambda s: fit(hexr, f"{rdir}/hex_res.json", features, Kr, s, f"{rdir}/s{s}"), fit_seeds))
        for s, res in zip(fit_seeds, fits):
            fit_records.append({"round": r, "seed": s, "results": res})
            lab = labels_on(res, Kr, rkeys, rx, ry, tol=tol)
            log(f"  r{r} s{s}: {(lab < 0).sum()} rows without a result; nearest label borrowed")
            if (lab < 0).mean() >= MISS:
                raise PeelError(f"r{r} s{s}: {(lab < 0).sum()} rows without a result (peel.result_missing_max {MISS})")
            labs.append(lab)
        maps, dom, ndom = segment_round(rx, ry, labs, Kr, pitch, floor, kprm["smooth_iters"])
        prof = profiles_from_lines(lines, dom, ndom, F)
        prof_res = profiles_from_lines(lines, np.where(isrim, -1, dom), ndom, F) if rim else prof   # residue rows only
        if ndom >= 2:
            gcut, C = gap_cut(composition_on(fits[0], Kr, rkeys, rx, ry, dom, ndom, tol=tol) if comp else prof,
                              params=kprm)
        else:
            gcut, C = None, np.ones((max(ndom, 1), max(ndom, 1)))
        cl = classes_at(C, cut) if ndom >= 1 else np.zeros(0, np.int64)
        log(f"r{r}: {ndom} residue domains >= floor; gap-rule diagnostic {gcut}")
        if ndom == 0:
            rounds.append(dict(round=r, K=Kr, n_domains=0, n_classes=0, peeled=0, share_before=f"{share_after:.4f}",
                               share_after=f"{share_after:.4f}", gap_cut="none", cut_used=f"{cut:.4f}",
                               stop="no domain >= floor"))
            log(f"STOP after round {r}: no residue domain reaches the floor"); break
    # ---- terminal residue = one bed ----
    res_bid = len(beds)
    bed[residue] = res_bid; bed_round[residue] = r + 1
    beds.append(dict(round=r + 1, K=0, cls=-1, n_domains=0, n_rows=int(residue.sum()), returns="", stable=0,
                     top_genes="RESIDUE", bed=res_bid, n_hex=int(residue.sum())))
    assert (bed[intis] >= 0).all(), "an in-tissue row has no bed"
    _write_outputs(out, name, x, y, bed, bed_round, intis, rounds, beds, res_bid, record_cls)
    stable_share = float(((bed >= 0) & (bed != res_bid) & intis).sum() / intis.sum())
    tools.write_provenance(f"{out}/peel_{name}", inputs={"hex": os.path.abspath(hexfile), "meta": os.path.abspath(meta),
                                                         "seeds": [os.path.abspath(s) for s in seeds]},
                           outputs=[f"{out}/peel_{name}_{s}" for s in ("rows.npz", "rounds.tsv", "record.tsv", "beds.tsv")],
                           params={"gates": prm["_params"].report(), "kit_cut": kit_cut, "pitch_um": pitch_um,
                                   "units_per_um": units_per_um, "floor_hex": floor, "fit_seeds": list(fit_seeds),
                                   "switches": dict(rim=rim, merge=merge, gate=gate, classveto=classveto),
                                   "profile": profile, "cut_gene": cut_gene},
                           notes={"residue_fits": fit_records, "stable_share": round(stable_share, 4)})
    log(f"DONE {name}: {len(beds) - 1} peeled beds, stable share {stable_share:.3f}, "
        f"residue {residue.sum() / intis.sum():.3f}")
    div = 2**30 if sys.platform == "darwin" else 2**20   # ru_maxrss: bytes on macOS, KiB on Linux
    log(f"PEAK_RSS self {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / div:.2f} GiB, "
        f"fits {resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / div:.2f} GiB")
    return bed, beds, rounds


def _write_outputs(out, name, x, y, bed, bed_round, intis, rounds, beds, res_bid, record_cls):
    np.savez_compressed(f"{out}/peel_{name}_rows.npz", x=x.astype(np.float32), y=y.astype(np.float32),
                        bed=bed.astype(np.int32), round=bed_round.astype(np.int8), intissue=intis)
    with open(f"{out}/peel_{name}_rounds.tsv", "w") as fh:
        cols = ["round", "K", "n_domains", "n_classes", "peeled", "consolidated", "gated", "extended", "merged", "rim_rows",
                "empty_streak", "share_before", "share_after", "gap_cut", "cut_used", "stop"]
        fh.write("\t".join(cols) + "\n")
        for rr in rounds:
            fh.write("\t".join(str(rr.get(c, "")) for c in cols) + "\n")
    # record classes: best bed per record class, best record class per bed
    rec_line = {}
    m = intis & (record_cls >= 0)
    for c in np.unique(record_cls[m]):
        rows = m & (record_cls == c)
        bb = np.bincount(bed[rows], minlength=len(beds))
        b = int(bb.argmax()); inter = bb[b]; union = rows.sum() + (bed == b).sum() - inter
        rec_line[int(c)] = (b, inter / union, int(rows.sum()))
    with open(f"{out}/peel_{name}_record.tsv", "w") as fh:
        fh.write("record_cls\tn_rows\tbest_bed\tjaccard\tbed_round\n")
        for c, (b, j, n) in sorted(rec_line.items()):
            fh.write(f"{c}\t{n}\t{b}\t{j:.3f}\t{beds[b]['round'] if b != res_bid else 'RESIDUE'}\n")
    with open(f"{out}/peel_{name}_beds.tsv", "w") as fh:
        fh.write("bed\tround\tK\tcls\tn_domains\tn_rows\tn_hex\tstable\treturns\ttop_genes\tbest_record_cls\trecord_jaccard\t"
                 "attempts\textends\tcos_to_bed\trim_share\tmerged\tmerged_into\n")
        for rec in beds:
            brc, bj = "", ""
            if rec["bed"] >= 0 and rec["n_hex"] > 0:
                rows = bed == rec["bed"]
                cc = np.bincount(record_cls[rows & (record_cls >= 0)], minlength=1)
                if cc.sum():
                    c = int(cc.argmax()); inter = cc[c]
                    union = rows.sum() + ((record_cls == c) & intis).sum() - inter
                    brc, bj = str(c), f"{inter / union:.3f}"
            fh.write("\t".join(str(rec[k]) for k in ["bed", "round", "K", "cls", "n_domains", "n_rows", "n_hex", "stable",
                                                     "returns", "top_genes"])
                     + f"\t{brc}\t{bj}\t{rec.get('attempts', '')}\t{rec.get('extends', '')}\t{rec.get('cos_to_bed', '')}"
                     f"\t{rec.get('rim_share', '')}\t{rec.get('merged', '')}\t{rec.get('merged_into', '')}\n")


# --------------------------------------------------------------- residue fits ----------------------------------------
def usable_cores():
    """CPUs this process may run on (a SLURM / cgroup allocation, not the whole node)."""
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)


def seed_workers(fit, cores=None, n_seeds=3):
    """Seed fits to run at once in a peel round: as many of the n_seeds as fit in the usable cores at the fit's threads
    each, at least 1. Each fit is the same command either way; only the wall clock changes. A fit without a `threads`
    setting counts one thread; punkst_fit with threads None counts tools.threads()."""
    kw = getattr(fit, "keywords", {}) or {}
    target = getattr(fit, "func", fit)
    try:
        dflt = inspect.signature(target).parameters["threads"].default
        has = True
    except (KeyError, TypeError, ValueError):
        dflt, has = 1, False
    t = kw.get("threads", dflt)
    if t is None and has:
        t = tools.threads()
    threads = max(1, int(t if isinstance(t, int) else 1))
    return max(1, min(int(n_seeds), (cores or usable_cores()) // threads))


def punkst_fit(hexr, metar, feat, K, seed, prefix, threads=None, reproducible_init=True, *, settings=None):
    """punkst topic-model on a residue, through tools.run: epochs = max(min_epochs, round(unit_epochs / n)),
    --minibatch-size minibatch, --min-count-train min_count_train, --transform, --seed seed and --reproducible-init (on:
    without it --seed does not identify a fit); settings = fit_settings(params) (peel.fit_* keys; read only when punkst
    actually runs, a missing one exits 4). threads None -> tools.threads(). An existing non-empty <prefix>.results.tsv is
    REUSED (a changed setting needs a new output directory). punkst writes under <prefix>.partial and its files are
    renamed to <prefix>.* only after it exits 0 (results last), so a fit killed mid-write leaves nothing to reuse.
    Writes <prefix>.fit.json (command, punkst version, seed, epochs, settings)."""
    n = fitprep.n_units(metar)
    os.makedirs(os.path.dirname(prefix) or ".", exist_ok=True)
    res = f"{prefix}.results.tsv"
    if os.path.exists(res) and os.path.getsize(res) > 0:
        log(f"  reuse {res}"); return res
    fs = fit_settings(settings)                       # no Parameter file value -> exit 4 (peel.fit_*)
    epochs = fitprep.epochs(n, fs["unit_epochs"], fs["min_epochs"])
    threads = tools.threads() if threads is None else int(threads)
    t = time.time()
    # the canonical command, built in one place (fitprep.topic_model): partial files, publish, ToolFailure on no output
    r = fitprep.topic_model(hexr, metar, feat, K, seed, prefix, epochs, minibatch=fs["minibatch"],
                            min_count_train=fs["min_count_train"], reproducible_init=reproducible_init, threads=threads)
    if tools.is_dry_run() or r["reused"]:
        return res
    cmd = [str(c) for c in r["command"]]
    rec = {"command": ["punkst"] + cmd[1:], "punkst_version": tools.tool_version("punkst"), "seed": int(seed), "K": int(K),
           "n_units": int(n), "n_epochs": int(epochs), "threads": threads, "reproducible_init": bool(reproducible_init),
           "settings": {k: v for k, v in fs.items() if not k.startswith("_")}, "seconds": round(time.time() - t, 1)}
    with open(f"{prefix}.fit.json", "w") as fh:
        json.dump(rec, fh, indent=1)
        fh.write("\n")
    log(f"  fit K={K} seed={seed} n={n:,} epochs={epochs} {time.time() - t:.0f}s")
    return res


def make_punkst_fit(params=None, threads=None, reproducible_init=True):
    """punkst_fit bound to the peel.fit_* settings of `params` (read now: a missing one exits 4 before the loop starts)."""
    return functools.partial(punkst_fit, threads=threads, reproducible_init=reproducible_init,
                             settings=fit_settings(params))


# ---------------------------------------------------------- the peel on a kit, one draw ------------------------------
def kit_floor(kit, pitch_um, min_area_um2=None, descended_kit_proceed=False):
    """The peel's floor for a kit (kit = read_report): None (the area floor) for a kit at the default area; the kit's
    integer floor for a descended kit (only with descended_kit_proceed; else exit 3, the user rules) or a kit built at a
    set area. A min_area_um2 that disagrees with that integer floor exits 4."""
    rung = int(kit.get("floor_rung", 0) or 0)
    if rung > 0:
        if not descended_kit_proceed:
            raise AmbiguousError(f"the kit floor descended to rung {rung} ({kit['floor']} hexagons): its class map is not "
                                 "of record until the user rules (read class_sections.tsv and class_seed_ari.tsv)",
                                 choices=["proceed at the descended floor (descended_kit_proceed)", "stop"])
    elif "floor_area_um2" not in kit:
        return None
    floor_hex = int(kit["floor"])                # the kit's integer, not a second rounding of the area
    if min_area_um2 is not None and floor_hexagons(min_area_um2, pitch_um) != floor_hex:
        raise PeelError(f"min_area_um2 {min_area_um2} gives {floor_hexagons(min_area_um2, pitch_um)} hexagons but the "
                        f"{'descended ' if rung else ''}kit's floor is {floor_hex}: the peel and kit floors would disagree")
    return floor_hex


def run_with_kit(hexfile, meta, features, seeds, kit_dir, record, out, fit=None, *, pitch_um, units_per_um=UNITS_PER_UM,
                 min_area_um2=None, descended_kit_proceed=False, sections="auto", name="peel", params=None, flags=None,
                 threads=None, **kw):
    """One peel draw on a domain kit directory: refuses a NO-CLEAN-CUT kit (exit 4), a descended kit without
    descended_kit_proceed (exit 3) and a floor that disagrees with the kit's (exit 4); record = "kit" (the kit's Tissue
    classes) or an npz with one `cls` per hex row; a composition kit runs the composition peel at its cut_gene. fit None ->
    punkst_fit (threads; peel.fit_* from params). Other keywords go to run(). Returns run()'s (bed, beds, rounds)."""
    prm = peel_params(params, flags)                   # every value (and the fit settings) before any file is read
    kit_params(prm)
    if fit is None:
        fit = make_punkst_fit(prm, threads=threads)
    kit = read_kit(kit_dir)
    if kit.get("cut") in (None, "None"):
        raise KitError(f"{kit_dir}: the kit has no clean cut (NO-CLEAN-CUT): no class map, the peel cannot run")
    floor_hex = kit_floor(kit, pitch_um, min_area_um2, descended_kit_proceed)
    min_area = prm["floor_um2"] if min_area_um2 is None else min_area_um2
    for f in [hexfile, meta, features] + list(seeds):
        if not os.path.exists(f):
            raise PeelError(f"missing input {f}")
    master = read_hex_index(hexfile)
    if not isinstance(sections, str) and sections is not None:
        sections = np.asarray(sections, np.int64)
    rec = record_classes(record, *master[:3], kit_dir=kit_dir, tol=hexgrid.join_tol(pitch_um * units_per_um))
    profile = kit.get("profile", "gene")
    if profile == "composition" and kit.get("cut_gene") in (None, "None"):
        raise KitError(f"{kit_dir}: composition kit without a gene cut (cut_gene): the cross-round tests have no cut")
    return run(hexfile, meta, features, seeds, float(kit["cut"]), rec, out, fit, pitch_um=pitch_um,
               units_per_um=units_per_um, min_area_um2=min_area, floor_hex=floor_hex, name=name, sections=sections,
               master=master, profile=profile, cut_gene=float(kit["cut_gene"]) if profile == "composition" else None,
               params=prm, **kw)


def draw_seeds(draw, n_seeds):
    """The residue-fit seeds of draw n: (n - 1) x S + 1 .. n x S (draw 1: 1..S)."""
    draw = int(draw)
    if draw < 1:
        raise PeelError(f"draw must be 1 or more, got {draw}")
    return tuple(range((draw - 1) * n_seeds + 1, draw * n_seeds + 1))


def draw_dir(out_root, draw):
    return os.path.join(out_root, f"draw{int(draw)}")


def run_draw(hexfile, meta, features, seeds, kit_dir, record, out_root, draw, fit=None, **kw):
    """One draw (the --draw option: draws 1 and 2 can run as parallel jobs) into <out_root>/draw<n>, with the draw's own
    residue-fit seeds (draw_seeds). Keywords as run_with_kit."""
    return run_with_kit(hexfile, meta, features, seeds, kit_dir, record, draw_dir(out_root, draw), fit,
                        fit_seeds=draw_seeds(draw, len(seeds)), **kw)


# ---------------------------------------------------- two draws: the draw of record -----------------------------------
def _tsv(path):
    with open(path) as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def load_draw(out, name):
    """(rows npz, {bed: beds.tsv row} for beds >= 0, RESIDUE bed id) of one draw."""
    for f in (f"{out}/peel_{name}_rows.npz", f"{out}/peel_{name}_beds.tsv"):
        if not os.path.exists(f):
            raise PeelError(f"{out}: no {os.path.basename(f)}: run that draw first")
    z = np.load(f"{out}/peel_{name}_rows.npz")
    beds = {int(b["bed"]): b for b in _tsv(f"{out}/peel_{name}_beds.tsv") if int(b["bed"]) >= 0}
    res = max(b for b, r in beds.items() if r["top_genes"] == "RESIDUE")
    return z, beds, res


def partners(bedA, resA, bedB, resB, intis):
    """For every stable bed of A: the B bed holding most of its rows, the Jaccard, and its rows."""
    m = intis & (bedA >= 0) & (bedA != resA)
    out = {}
    for a in np.unique(bedA[m]):
        rows = m & (bedA == a)
        cnt = np.bincount(bedB[rows][bedB[rows] >= 0], minlength=1)
        if not cnt.sum():
            out[int(a)] = (-1, 0.0, int(rows.sum())); continue
        b = int(cnt.argmax()); inter = cnt[b]
        union = rows.sum() + ((bedB == b) & intis).sum() - inter
        out[int(a)] = (b, inter / union, int(rows.sum()))
    return out


def ret_split(bedX, resX, bedY, resY, intis):
    """Split-tolerant return of every stable X bed in Y: the share of its rows lying in Y beds that are themselves mostly
    (>= 0.5) inside it. A bed Y splits still returns; a bed Y merges into a larger neighbour (or leaves in its residue) does
    not. Known risk, open for a ruling: resY is NOT excluded, so Y's RESIDUE bed is scored like any bed."""
    m = intis & (bedX >= 0) & (bedX != resX)
    out = {}
    for a in np.unique(bedX[m]):
        rows = m & (bedX == a)
        yb = bedY[rows]; yb = yb[yb >= 0]
        cnt = np.bincount(yb, minlength=1)
        tot = 0
        for b in np.nonzero(cnt)[0]:
            size_b = ((bedY == b) & intis).sum()
            if cnt[b] / size_b >= 0.5:
                tot += cnt[b]
        out[int(a)] = tot / rows.sum()
    return out


def draw_of_record(outA, outB, name, bar=None, *, params=None):
    """The bed set of record = the draw with the larger stable share (ties -> A). Returns (index of the record draw, 0 = A,
    rows, summary); rows = (bed, round, attempts, rows, return in the other draw, draw_dependent, top_genes) per stable bed
    of record, largest first; draw-dependent = needed > 1 attempt or returns < bar (None = peel.bar; exit 4 when missing)."""
    if bar is None:
        bar = as_params(params).get(MODULE, "bar")
    zA, bedsA, resA = load_draw(outA, name); zB, bedsB, resB = load_draw(outB, name)
    if not (np.allclose(zA["x"], zB["x"]) and np.array_equal(zA["intissue"], zB["intissue"])):
        raise PeelError(f"{outA} and {outB}: row order or in-tissue rows differ: not two draws of one peel")
    intis = zA["intissue"]; bA, bB = zA["bed"].astype(int), zB["bed"].astype(int)
    stA = intis & (bA >= 0) & (bA != resA); stB = intis & (bB >= 0) & (bB != resB)
    n = int(intis.sum())
    rec = 0 if stA.sum() >= stB.sum() else 1
    bedsR, bR, resR, bO, resO = (bedsA, bA, resA, bB, resB) if rec == 0 else (bedsB, bB, resB, bA, resA)
    ret = ret_split(bR, resR, bO, resO, intis)
    rows_of = {a: int((intis & (bR == a)).sum()) for a in ret}
    rows = []
    for a in sorted(ret, key=lambda a: -rows_of[a]):
        att = int(bedsR[a].get("attempts") or 1)
        rows.append((a, int(bedsR[a]["round"]), att, rows_of[a], ret[a], int(att > 1 or ret[a] < bar), bedsR[a]["top_genes"]))
    no_partner = [sum(1 for p in partners(bX, rX, bY, rY, intis).values() if p[1] < 0.5)
                  for bX, rX, bY, rY in ((bA, resA, bB, resB), (bB, resB, bA, resA))]
    dep_rows = sum(t[3] for t in rows if t[5])
    summary = dict(record=[outA, outB][rec], stable_share=[round(float(stA.sum() / n), 4), round(float(stB.sum() / n), 4)],
                   stable_both=round(float((stA & stB).sum() / n), 4), beds_of_record=len(rows),
                   draw_dependent_beds=sum(t[5] for t in rows), draw_dependent_rows=dep_rows,
                   draw_dependent_share=round(float(dep_rows / n), 4), needed_more_attempts=sum(1 for t in rows if t[2] > 1),
                   return_below_bar=sum(1 for t in rows if t[4] < bar), no_partner_beds=no_partner, bar=bar)
    return rec, rows, summary


def write_beds_of_record(path, rows):
    with open(path, "w") as fh:
        fh.write("bed\tround\tattempts\trows\treturn_other\tdraw_dependent\ttop_genes\n")
        for t in rows:
            fh.write("\t".join(str(v) if not isinstance(v, float) else f"{v:.4f}" for v in t) + "\n")


def compare_draws(out_root, name, bar=None, *, params=None, draws=DRAWS):
    """The two draws under <out_root>/draw1 and draw2 -> <out_root>/beds_of_record.tsv (every stable bed of record with its
    return in the other draw and its draw_dependent flag) and draw_of_record.json (summary, record = 'draw<n>').
    Returns the summary with record_draw."""
    a, b = (draw_dir(out_root, n) for n in draws)
    rec, rows, summ = draw_of_record(a, b, name, bar, params=params)
    write_beds_of_record(os.path.join(out_root, "beds_of_record.tsv"), rows)
    summ = dict(summ, record=os.path.basename(summ["record"]), record_draw=f"draw{draws[rec]}",
                draw_dependent=[int(t[0]) for t in rows if t[5]])
    with open(os.path.join(out_root, "draw_of_record.json"), "w") as fh:
        json.dump(summ, fh, indent=1)
        fh.write("\n")
    log(f"peel: draw of record draw{draws[rec]}; stable shares {summ['stable_share']}; draw-dependent share "
        f"{summ['draw_dependent_share']}")
    return summ
