"""cartoagent.tissue.kit on a synthetic slide (ported from carto-ops tests/test_kit.py; offline, no punkst).

A hexagon lattice of 6 x 6 blocks (18 x 18 hexagons each), 12 tissues covering two blocks each and 12 tissues alone, written
as a `fit prep`-format hex.txt + feature stats + three K=24 results files.

  - the gap cut lands between the alone-in-tissue and the same-tissue nearest-neighbour cosines; classes = tissues
  - record_cls re-derives the same classes from prof_genes_x_domains.tsv.gz (the peel's kit-class source)
  - the area floor across lattices (200 at 18 um = 450 at 12 um = 50 at 36 um); a 12 um build of the same blocks has no
    domain at the floor -> NO-CLEAN-CUT (a result): kit_report cut None, no classes.tsv, record_cls refuses
  - units_per_um = 2 (coordinates doubled) gives the same kit byte for byte apart from x, y
  - gap_cut: < 20 domains in the band and a gapless band are NO-CLEAN-CUT
  - segment and components give the same components; smooth repairs a lone flip
  - nearest neighbour within each Tissue section: one section == no ids file for file; two exact copies give the
    single-section cut and classes (slide-wide: NO-CLEAN-CUT); two copies under a per-gene batch shift give the
    single-section class count and partition (slide-wide: a cut between the copies, twice the classes)
  - floor descent: rung table per lattice; descent on == off file for file wherever >= 20 domains reach the band; small
    pieces descend to rung 1 with report-only reads; a gapless band never descends; patches under every rung exhaust at
    rung 2; G2 on an empty overlap is n/a, never 1.000
  - one seed (a Catalog model): seed ARIs 'not measured'; a missing Parameter-file value exits 4 before any file is read

The gate values are the carto-ops pup_xenium5k profile's (every assertion was written for them): test data only, never a
package default.
"""
import contextlib
import functools
import gzip
import hashlib
import io
import json
import os

import numpy as np
import pytest

from cartoagent import params as params_mod
from cartoagent.tissue import kit

NB, BS, F, K = 6, 18, 60, 24
QUIET = lambda m: None  # noqa: E731

# carto-ops data/profiles/pup_xenium5k (kit.json, peel.json, sections.json hexagon_*), copied as test data
import copy  # noqa: E402

from helpers.tissue import KIT_PUP  # noqa: E402  (shared with the other tissue tests)

PUP_VALUES = copy.deepcopy(KIT_PUP)


def pup_params(drop=()):
    """A Params holding the pup's values (INHERITED, source carto-ops); `drop`: (module, key) pairs left out."""
    data = {m: {k: {"value": v, "class": "INHERITED", "source": "carto-ops data/profiles/pup_xenium5k"}
                for k, v in kv.items() if (m, k) not in drop} for m, kv in PUP_VALUES.items()}
    return params_mod.Params(["pup_xenium5k (test data)"], data)


PUP = pup_params()
GAP_CUT = functools.partial(kit.gap_cut, params=PUP)
GAP_RULE = functools.partial(kit.gap_rule, params=PUP)


def tissue_profiles(rng, n):
    B = np.ones((n, F))
    for t in range(n):
        B[t, rng.choice(F, 8, replace=False)] += 6.0
    return B / B.sum(1, keepdims=True)


def slide(d, pitch_raw, seed=7, copy=None, bs=BS):
    """Write hex.txt, feat.tsv, s1..s3.results.tsv into d; return (x, y, tissue, molecules) per results row. The fits drop
    every 97th hexagon and the hex file's centres sit 0.3 pitch off the results'. copy: None, "exact" or a batch-shift
    sigma -> a second copy of the section 600 um (raw units) to the right, after it in every file, with the same labels
    and either the same counts or counts redrawn under a per-gene batch shift exp(N(0, sigma))."""
    rng = np.random.default_rng(seed)
    n = NB * bs
    ii, jj = (a.ravel() for a in np.meshgrid(np.arange(n), np.arange(n)))
    x = (ii + 0.5 * (jj % 2)) * pitch_raw
    y = jj * (pitch_raw / 18.0 * 15.588)               # row spacing exact in decimal, so doubling pitch doubles every coordinate
    blk = (jj // bs) * NB + ii // bs
    lab = (blk % K).astype(np.int16)                   # neighbouring blocks never share a label
    tis_of_blk = rng.permutation(np.r_[np.repeat(np.arange(12), 2), np.arange(12, 24)])
    tis = tis_of_blk[blk]
    base = tissue_profiles(rng, 24)
    jit = np.exp(rng.normal(0, 0.12, (NB * NB, F)))    # per-domain profile jitter: same-tissue NN cos ~0.99, not 1
    lam = base[tis] * jit[blk] * 50
    cnt = rng.poisson(lam)
    n1 = len(x)
    if copy is not None:
        r2 = np.random.default_rng(seed + 1000)
        cnt2 = cnt.copy() if copy == "exact" else r2.poisson(lam * np.exp(r2.normal(0, float(copy), F)))
        off = n * pitch_raw + 600.0 * pitch_raw / 18.0
        x, y, cnt = np.r_[x, x + off], np.r_[y, y], np.vstack([cnt, cnt2])
        lab, tis = np.r_[lab, lab], np.r_[tis, tis]
    keys = [f"{i:08x}" for i in range(len(x))]
    kept = np.arange(len(x)) % n1 % 97 != 5
    with open(f"{d}/hex.txt", "w") as fh:
        for i in range(len(x)):
            nz = np.flatnonzero(cnt[i])
            fh.write(f"{keys[i]}\t{x[i] + 0.3 * pitch_raw:.4f}\t{y[i]:.4f}\t{len(nz)}\t{cnt[i].sum()}\t"
                     + "\t".join(f"{g} {cnt[i, g]}" for g in nz) + "\n")
    with open(f"{d}/feat.tsv", "w") as fh:
        fh.write("#feature\tcount\n" + "".join(f"g{g}\t{cnt[:, g].sum()}\n" for g in range(F)))
    for s in (1, 2, 3):
        flip = rng.random(n1) < 0.02
        ls = lab[:n1].copy(); ls[flip] = rng.integers(0, K, flip.sum())
        ls = np.resize(ls, len(x))                     # the copy carries the same label noise
        with open(f"{d}/s{s}.results.tsv", "w") as fh:
            fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(K))) + "\n")
            for i in np.flatnonzero(kept):
                p = np.full(K, 0.01); p[ls[i]] = 0.77
                fh.write(f"{keys[i]}\t{x[i]:.4f}\t{y[i]:.4f}\t" + "\t".join(f"{v:.3f}" for v in p) + "\n")
    return x[kept], y[kept], tis[kept], cnt[kept].sum(1)


def ari(a, b):
    return kit.adjusted_rand(a, b)


def run(d, pitch_um, upu, out, seeds=(1, 2, 3), **kw):
    return kit.build(f"{d}/hex.txt", f"{d}/feat.tsv", [f"{d}/s{s}.results.tsv" for s in seeds],
                     pitch_um, out, "synthetic", units_per_um=upu, **dict(dict(log=QUIET, params=PUP), **kw))


def read(p):
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt") as fh:
        return fh.read()


def compare_kits(a, b, label, fails):
    """kit_report.txt and classes.tsv identical (or absent in both), every domain_map array identical (dtype too)."""
    for f in ("kit_report.txt", "classes.tsv"):
        pa, pb = f"{a}/{f}", f"{b}/{f}"
        if os.path.exists(pa) != os.path.exists(pb):
            fails.append(f"{label}: {f} present in one kit only")
        elif os.path.exists(pa) and read(pa) != read(pb):
            fails.append(f"{label}: {f} differs")
    za, zb = np.load(f"{a}/domain_map.npz"), np.load(f"{b}/domain_map.npz")
    if sorted(za.files) != sorted(zb.files):
        fails.append(f"{label}: domain_map arrays {sorted(za.files)} vs {sorted(zb.files)}")
    for k in set(za.files) & set(zb.files):
        if za[k].dtype != zb[k].dtype or not np.array_equal(za[k], zb[k]):
            fails.append(f"{label}: domain_map[{k}] differs")


def test_build_record_and_units(tmp_path):
    tmp = str(tmp_path)
    d1, d2 = f"{tmp}/u1", f"{tmp}/u2"
    os.makedirs(d1); os.makedirs(d2)
    x, y, tis, mol = slide(d1, 18.0)
    r = run(d1, 18.0, 1.0, f"{d1}/kit")
    assert r["floor"] == 200 and r["n_domains"] == NB * NB, r
    assert r["cut"] is not None and 0.92 < r["cut"] < 0.99, r["cut"]
    assert len(r["seed_ari"]) == 2 and all(a > 0.9 for a in r["seed_ari"]), r["seed_ari"]
    rep = dict(l.rstrip("\n").split("\t") for l in open(f"{d1}/kit/kit_report.txt"))
    assert rep["lattice_um"] == "18.0" and rep["floor"] == "200" and rep["n_domains"] == "36", rep
    assert float(rep["cut"]) == r["cut"] and "seed_ari" not in rep
    seeds = [l.rstrip("\n").split("\t") for l in open(f"{d1}/kit/seeds.tsv")]   # the seeds that built the kit, by md5
    assert [s[0] for s in seeds] == ["role", "reference", "other", "other"] and seeds[1][1] == os.path.abspath(f"{d1}/s1.results.tsv")
    assert seeds[1][3] == hashlib.md5(open(f"{d1}/s1.results.tsv", "rb").read()).hexdigest(), seeds[1]
    prov = json.load(open(f"{d1}/kit/kit.provenance.json"))
    assert {(g["module"], g["key"]) for g in prov["params"]["gates"]} >= {("kit", "k_dom"), ("kit", "band")}
    try:                                       # a failed rebuild into the same dir keeps the old seed record
        with contextlib.redirect_stdout(io.StringIO()):
            kit.build("/nonexistent/hex.txt", "/nonexistent/f.tsv", ["/nonexistent/s.tsv"], 18.0, f"{d1}/kit", "x", params=PUP)
    except Exception:
        pass
    assert [l.split("\t")[1] for l in open(f"{d1}/kit/seeds.tsv")][1] == os.path.abspath(f"{d1}/s1.results.tsv")
    cls_rows = [l.rstrip("\n").split("\t") for l in open(f"{d1}/kit/classes.tsv")][1:]
    assert sorted(int(c[1]) for c in cls_rows) == [1] * 12 + [2] * 12, cls_rows
    z = np.load(f"{d1}/kit/domain_map.npz")
    dom = z["dom"]
    assert (dom >= 0).mean() > 0.95, (dom >= 0).mean()
    assert np.array_equal(z["tot"], mol) and rep["section_molecules"] == str(int(mol.sum()))   # dropped rows skipped
    assert np.allclose(z["x"], x, atol=1e-3)
    pids, prof = kit.read_profiles(f"{d1}/kit/prof_genes_x_domains.tsv.gz")
    assert pids == sorted(np.unique(dom[dom >= 0]).tolist())
    assert prof.sum(1).tolist() == [int(mol[dom == p].sum()) for p in pids]   # every molecule, of its own row only
    kc = kit.record_cls(f"{d1}/kit", dom)          # the same classes, one per tissue, from the persisted profiles
    m = dom >= 0
    assert (kc[~m] == -1).all()
    ds = np.unique(dom[m])
    dcls = np.array([kc[dom == d][0] for d in ds])
    dtis = np.array([np.bincount(tis[dom == d]).argmax() for d in ds])
    assert all(len(np.unique(kc[dom == d])) == 1 for d in ds) and ari(dcls, dtis) == 1.0
    ridx = np.arange(len(dom)) * 2                      # placement on a master twice as long
    km = kit.record_cls(f"{d1}/kit", dom, 2 * len(dom), ridx)
    assert (km[ridx] == kc).all() and (km[1::2] == -1).all()
    # units_per_um = 2: the same kit apart from coordinates
    slide(d2, 36.0)
    run(d2, 18.0, 2.0, f"{d2}/kit")
    for f in ("kit_report.txt", "classes.tsv", "prof_genes_x_domains.tsv.gz"):
        assert read(f"{d1}/kit/{f}") == read(f"{d2}/kit/{f}"), f
    z2 = np.load(f"{d2}/kit/domain_map.npz")
    for k in ("dom", "tot", "raw", "sm10"):
        assert np.array_equal(z[k], z2[k]), k
    assert np.allclose(z2["x"], 2 * z["x"], atol=1e-3)
    # 12 um lattice: floor 450 > every 324-hexagon block -> no domain, NO-CLEAN-CUT (a result, not an error)
    r12 = run(d1, 12.0, 1.5, f"{d1}/kit12", floor_descent=False)
    rep12 = dict(l.rstrip("\n").split("\t") for l in open(f"{d1}/kit12/kit_report.txt"))
    assert r12["floor"] == 450 and r12["n_domains"] == 0 and r12["cut"] is None
    assert rep12["cut"] == "None" and not os.path.exists(f"{d1}/kit12/classes.tsv")
    with pytest.raises(ValueError) as e:
        kit.record_cls(f"{d1}/kit12", np.load(f"{d1}/kit12/domain_map.npz")["dom"])
    assert e.value.exit_code == 4 and "NO-CLEAN-CUT" in str(e.value)


def test_build_from_prep(tmp_path):
    """A `fit prep` directory's file names (hex.txt, hex.json, hex.feature.stats.tsv) feed build_from_prep."""
    d = str(tmp_path)
    slide(d, 18.0)
    os.replace(f"{d}/feat.tsv", f"{d}/hex.feature.stats.tsv")
    json.dump({"offset_data": 3, "n_features": F, "dictionary": {f"g{g}": g for g in range(F)}}, open(f"{d}/hex.json", "w"))
    r = kit.build_from_prep(d, [f"{d}/s{s}.results.tsv" for s in (1, 2, 3)], 18.0, f"{d}/kit", "prep", log=QUIET,
                            params=PUP)
    assert r["cut"] is not None and r["n_domains"] == NB * NB
    with pytest.raises(kit.KitError):
        kit.prep_inputs(f"{d}/kit")


def test_area_floor():
    P = kit.kit_params(PUP)
    af = functools.partial(kit.area_floor, params=P)
    assert af(18.0) == 200
    assert af(12.0) == 450
    assert af(36.0) == 50
    assert af(14.0) == 331                     # 330.6 rounds up
    assert af(100.0) == 20                     # never under area_floor_min_hex
    for p in (12.0, 18.0, 24.0, 36.0):
        assert af(p) == af(p, P["area_floor_um2"])
    rungs = {12.0: (450, 225, 113), 18.0: (200, 100, 50), 24.0: (113, 56, 28), 36.0: (50, 25, 20)}
    for p, want in rungs.items():                          # floor descent: area / (1, 2, 4), never under 20
        assert tuple(af(p, P["area_floor_um2"] / r) for r in P["floor_rungs"]) == want, (p, want)
    assert P["band_min"] == 20 and P["floor_rungs"] == (1, 2, 4)
    assert P["area_floor_um2"] == 280.6 * 200


def test_missing_param_exits_4():
    """No Parameter file: the kit refuses with exit 4 (ParamsRequired naming kit.<key>) before reading any file; one missing
    key is named; a flag from the caller fills it."""
    for call in (lambda: kit.area_floor(18.0), lambda: kit.gap_rule(np.linspace(0.95, 0.6, 40)),
                 lambda: kit.band_count(np.ones(3)), lambda: kit.build("/nonexistent/hex.txt", "/nonexistent/f.tsv", [],
                                                                     18.0, "/nonexistent/out", "x")):
        with pytest.raises(params_mod.ParamsRequired) as e:
            call()
        assert e.value.exit_code == 4 and "kit." in str(e.value) and "--params" in str(e.value)
    assert not os.path.exists("/nonexistent/out")
    P = pup_params(drop={("kit", "gap_ratio")})
    with pytest.raises(params_mod.ParamsRequired) as e:
        kit.kit_params(P)
    assert e.value.key == "gap_ratio" and e.value.module == "kit"
    p = kit.kit_params(pup_params(drop={("kit", "gap_ratio")}), flags={"gap_ratio": ("--gap-ratio", 4.0)})
    assert p["gap_ratio"] == 4.0
    rep = {r["key"]: r for r in p["_params"].report()}
    assert rep["gap_ratio"]["origin"] == "flag" and rep["band"]["origin"] == "params-file"


def test_gap_cut_rules():
    rng = np.random.default_rng(7)
    base = tissue_profiles(rng, 24)
    tis = np.r_[np.repeat(np.arange(12), 2), np.arange(12, 24)]
    prof = np.array([rng.poisson(base[t] * np.exp(rng.normal(0, 0.12, F)) * 16000) for t in tis]).astype(float)
    cut, C = GAP_CUT(prof)
    Cn = C.copy(); np.fill_diagonal(Cn, -1); nn = Cn.max(1)
    assert nn[24:].max() < cut < nn[:24].min(), (cut, nn[24:].max(), nn[:24].min())
    assert GAP_CUT(prof[:15])[0] is None               # < 20 domains in the band
    assert GAP_CUT(np.zeros((0, F)))[0] is None        # no domain at all
    A, B = base[0], base[1]                            # a gapless band: a chain of mixtures A -> B
    chain = np.array([(1 - a) * A + a * B for a in np.linspace(0, 1, 40)]) * 1e6
    assert GAP_CUT(chain)[0] is None


def test_gap_rule():
    even = np.linspace(0.95, 0.60, 40)                     # evenly spaced: ratio 1
    assert GAP_RULE(even) is None

    def with_gap(width):                                   # 20 high + 20 low, one gap of `width` between them
        hi = 0.95 - 0.005 * np.arange(20)
        return np.r_[hi, hi[-1] - width - 0.005 * np.arange(20)]
    assert GAP_RULE(with_gap(0.02)) is None            # 4x the 0.005 spacing
    c = GAP_RULE(with_gap(0.03))                       # 6x
    assert c is not None and abs(c - (0.855 + 0.825) / 2) < 1e-9, c
    edge = np.r_[0.99, 0.95 - 0.005 * np.arange(39)]       # a wide gap with one domain above it (< 5 % of 40)
    assert GAP_RULE(edge) is None
    low = np.r_[0.95 - 0.005 * np.arange(39), 0.70]        # one domain below (< 5 % of 40)
    assert GAP_RULE(low) is None
    assert GAP_RULE(with_gap(0.03)[:19]) is None       # < 20 in the band
    assert GAP_RULE(np.r_[np.full(10, 0.9995), with_gap(0.03)]) is not None   # above 0.999: outside the band, counted


def chain_kit(d):
    """Three domains on a chain: cos(A, B) = cos(B, C) = 0.95, cos(A, C) = 0.81. Average linkage at cut 0.92 keeps C apart
    (2 classes); single linkage would chain all three."""
    phi = np.radians([10.0, 10.0 + 18.19, 10.0 + 2 * 18.19])
    u = np.column_stack([np.cos(phi), np.sin(phi)])
    prof = np.round(u ** 2 * 1e6).astype(np.int64)
    with gzip.open(f"{d}/prof_genes_x_domains.tsv.gz", "wt") as fh:
        fh.write("gene\tDOM4\tDOM7\tDOM9\n")
        for g in range(2):
            fh.write(f"g{g}\t" + "\t".join(map(str, prof[:, g])) + "\n")
    open(f"{d}/kit_report.txt", "w").write("dataset\tchain\ncut\t0.92\n")
    open(f"{d}/classes.tsv", "w").write("class\tn_domains\tn_hex\ttop_genes\n1\t2\t0\t-\n2\t1\t0\t-\n")
    return prof


def test_classes_average_linkage(tmp_path):
    d = str(tmp_path)
    prof = chain_kit(d)
    cl = kit.kit_classes(kit.sqrt_cosine(prof.astype(float)), 0.92)
    assert len(set(cl)) == 2 and cl[0] == cl[1] != cl[2], cl
    kc = kit.record_cls(d, np.array([4, 4, -1, 7, 9, 9, 3]))
    assert kc[0] == kc[1] == kc[3] != kc[4] == kc[5] and kc[2] == kc[6] == -1, kc


def test_segment_matches_components_and_smooth():
    from scipy.spatial import cKDTree
    n = 30
    ii, jj = (a.ravel() for a in np.meshgrid(np.arange(n), np.arange(n)))
    x, y = ii + 0.5 * (jj % 2), jj * np.sqrt(3) / 2
    lab = np.where(ii < 15, 0, 1).astype(np.int16)
    lab[(jj == 10) & (ii == 5)] = 1                        # a lone flip inside block 0
    xy = np.column_stack([x, y]); tree = cKDTree(xy)
    nbr = tree.query(xy, k=7)[1][:, 1:]
    sm = kit.smooth(lab, nbr, 1, 2)
    assert sm[(jj == 10) & (ii == 5)][0] == 0 and (sm == np.where(ii < 15, 0, 1)).all()
    sm2, comp, adj = kit.segment(x, y, lab, nlab=2, pitch=1.0, params=PUP)
    assert np.array_equal(comp, kit.components(sm2, tree, 1, 1.0)[0])
    assert len(np.unique(comp)) == 2 and adj.nnz > 0
    gap = np.where(ii == 15, 1, 0).astype(np.int16)        # label 0 both sides of a one-column label-1 seam: the closest
    dom, nk, sizes = kit.components(gap, tree, 30, 1.0)   # pairs across it are sqrt(3) pitch apart, beyond the 1.6 link
    assert nk == 3 and sorted(sizes) == [30, 420, 450] and (dom >= 0).all()
    assert kit.components(gap, tree, 31, 1.0)[1] == 2
    assert len(np.unique(kit.segment(x, y, None, nlab=2, pitch=1.0, sm=gap)[1])) == 3


def kit_classes_by_domain(kdir):
    """{domain id: class} from a kit directory (record_cls on its own domain map)."""
    dom = np.load(f"{kdir}/domain_map.npz")["dom"]
    kc = kit.record_cls(kdir, dom)
    return {int(d): int(c) for d, c in zip(dom, kc) if d >= 0}, dom


def test_sections_gap_rule(tmp_path):
    """The gap rule's nearest neighbour within each domain's Tissue section.
    - one section (all-zero ids) == no ids, every file
    - two EXACT copies: the single-section cut and its 24 classes, each class spanning both copies; slide-wide, every
      domain's twin sits at cosine 1, above the band: NO-CLEAN-CUT
    - two copies, the second under a per-gene batch shift (sigma 0.35): the single-section class count and partition per
      copy; slide-wide the cut falls between the copies and doubles the classes"""
    def build(d, out, sections=None):
        return kit.build(f"{d}/hex.txt", f"{d}/feat.tsv", [f"{d}/s{s}.results.tsv" for s in (1, 2, 3)], 18.0, out,
                         "synthetic", log=QUIET, sections=sections, params=PUP)
    tmp = str(tmp_path)
    d1 = f"{tmp}/one"; os.makedirs(d1)
    slide(d1, 18.0)
    n1 = sum(1 for _ in open(f"{d1}/hex.txt"))
    r0 = build(d1, f"{d1}/kit")
    r0z = build(d1, f"{d1}/kit_zero", np.zeros(n1, int))
    fails = []
    compare_kits(f"{d1}/kit", f"{d1}/kit_zero", "one section vs none", fails)
    assert not fails and read(f"{d1}/kit/prof_genes_x_domains.tsv.gz") == read(f"{d1}/kit_zero/prof_genes_x_domains.tsv.gz"), fails
    assert r0z["cut"] == r0["cut"] and r0z["n_sections"] == r0["n_sections"] == 1
    assert "nn_sections" not in read(f"{d1}/kit/kit_report.txt")
    c0, dom0 = kit_classes_by_domain(f"{d1}/kit")
    n_cls = len(set(c0.values()))
    assert n_cls == 24, n_cls
    for copy in ("exact", 0.35):
        d = f"{tmp}/{copy}"; os.makedirs(d)
        slide(d, 18.0, copy=copy)
        sec = (np.arange(2 * n1) >= n1).astype(int)          # hex rows: the copy after the original
        rw = build(d, f"{d}/kit_within", sec)
        rs = build(d, f"{d}/kit_slide")
        assert rw["n_domains"] == 2 * r0["n_domains"] and rw["n_sections"] == 2, rw
        assert "nn_sections\t2" in read(f"{d}/kit_within/kit_report.txt")
        cw, dom = kit_classes_by_domain(f"{d}/kit_within")
        assert len(set(cw.values())) == n_cls, (copy, len(set(cw.values())))
        nk = len(dom) // 2
        assert np.array_equal(dom[:nk], dom0)
        pairs = {(int(a), int(b)) for a, b in zip(dom[:nk], dom[nk:]) if a >= 0 and b >= 0}
        assert len(pairs) == r0["n_domains"] and all(cw[a] == cw[b] for a, b in pairs), "each class spans both copies"
        for half in (dom[:nk], dom[nk:]):                     # per copy: the single-section partition of domains
            ds = sorted(set(half[half >= 0].tolist()))
            orig = [int(dom0[half == x][0]) for x in ds]
            assert ari([cw[x] for x in ds], [c0[o] for o in orig]) == 1.0, copy
        if copy == "exact":
            assert abs(rw["cut"] - r0["cut"]) <= 1e-12 * abs(r0["cut"]), (rw["cut"], r0["cut"])
            assert rs["cut"] is None, "slide-wide on exact copies: every twin above the band, NO-CLEAN-CUT"
        else:
            assert abs(rw["cut"] - r0["cut"]) < 0.01, (rw["cut"], r0["cut"])
            ncl_s = sum(1 for _ in open(f"{d}/kit_slide/classes.tsv")) - 1
            assert rs["cut"] is not None and ncl_s == 2 * n_cls, (rs["cut"], ncl_s)
    # gap_cut directly: ids per domain; a domain alone in its section scores -1 (below the band, counted on a side)
    rng = np.random.default_rng(7)
    base = tissue_profiles(rng, 24)
    tis = np.r_[np.repeat(np.arange(12), 2), np.arange(12, 24)]
    prof = np.array([rng.poisson(base[t] * np.exp(rng.normal(0, 0.12, F)) * 16000) for t in tis]).astype(float)
    cut = GAP_CUT(prof)[0]
    assert GAP_CUT(prof, sections=np.zeros(len(prof), int))[0] == cut
    assert GAP_CUT(np.vstack([prof, prof]), sections=np.repeat([0, 1], len(prof)))[0] == cut
    assert GAP_CUT(np.vstack([prof, prof]))[0] is None
    lone = np.r_[np.zeros(len(prof), int), 1]
    assert GAP_CUT(np.vstack([prof, prof[:1]]), sections=lone)[0] is not None


def test_sections_auto(tmp_path):
    """sections="auto": sections.hexagon_sections on the hex rows with the sections.hexagon_* Parameter-file values; two
    copies 600 um apart are two Tissue sections, the same as passing the ids."""
    d = str(tmp_path)
    slide(d, 18.0, copy=0.35)
    n = sum(1 for _ in open(f"{d}/hex.txt"))
    ra = run(d, 18.0, 1.0, f"{d}/auto", sections="auto")
    ri = run(d, 18.0, 1.0, f"{d}/ids", sections=(np.arange(n) >= n // 2).astype(int))
    assert ra["n_sections"] == ri["n_sections"] == 2 and ra["cut"] == ri["cut"]
    with pytest.raises(params_mod.ParamsRequired) as e:    # exit 4 without the glass rule, before any file is read
        kit.build(f"{d}/hex.txt", f"{d}/feat.tsv", [f"{d}/s1.results.tsv"], 18.0, f"{d}/x", "x", log=QUIET,
                  sections="auto", params=pup_params(drop={("sections", "hexagon_gap_um")}))
    assert e.value.exit_code == 4 and "hexagon_gap_um" in str(e.value)
    # the same with input paths that do not exist: the missing value is named first, nothing is read or written
    with pytest.raises(params_mod.ParamsRequired, match="hexagon_min_mm2"):
        kit.build(f"{d}/none.hex.txt", f"{d}/none.tsv", [f"{d}/none.results.tsv"], 18.0, f"{d}/y", "y", log=QUIET,
                  sections="auto", params=pup_params(drop={("sections", "hexagon_min_mm2")}))
    assert not os.path.exists(f"{d}/y")


def write_prep(d, x, y, lab, cnt, seed=3):
    """A prep of the given rows (hex.txt, feat.tsv) and three K=24 results files of `lab` under 2 % label noise each."""
    rng = np.random.default_rng(seed)
    keys = [f"{i:08x}" for i in range(len(x))]
    with open(f"{d}/hex.txt", "w") as fh:
        for i in range(len(x)):
            nz = np.flatnonzero(cnt[i])
            fh.write(f"{keys[i]}\t{x[i]:.4f}\t{y[i]:.4f}\t{len(nz)}\t{cnt[i].sum()}\t"
                     + "\t".join(f"{g} {cnt[i, g]}" for g in nz) + "\n")
    with open(f"{d}/feat.tsv", "w") as fh:
        fh.write("#feature\tcount\n" + "".join(f"g{g}\t{cnt[:, g].sum()}\n" for g in range(cnt.shape[1])))
    for s in (1, 2, 3):
        flip = rng.random(len(x)) < 0.02
        ls = lab.copy(); ls[flip] = rng.integers(0, K, flip.sum())
        with open(f"{d}/s{s}.results.tsv", "w") as fh:
            fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(K))) + "\n")
            for i in range(len(x)):
                p = np.full(K, 0.01); p[ls[i]] = 0.77
                fh.write(f"{keys[i]}\t{x[i]:.4f}\t{y[i]:.4f}\t" + "\t".join(f"{v:.3f}" for v in p) + "\n")


def calibrated_chain(A, B, targets):
    """Mixtures (1 - a) A + a B, a from 0 upwards, each step's sqrt-profile cosine to the previous one = the next target."""
    def cos(a, b):
        u, v = np.sqrt((1 - a) * A + a * B), np.sqrt((1 - b) * A + b * B)
        return u @ v / np.linalg.norm(u) / np.linalg.norm(v)
    al = [0.0]
    for t in targets:
        lo, hi = al[-1], 1.0
        assert cos(lo, hi) < t, "chain: the two profiles are too alike for this target"
        for _ in range(60):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if cos(al[-1], m) > t else (lo, m)
        al.append((lo + hi) / 2)
    return np.array([(1 - a) * A + a * B for a in al])


def patch_slide(d, ps, n_pieces=9, grid=3, n_tis=6, seed=11, chain=False, pitch_raw=18.0):
    """n_pieces pieces (one Tissue section each, 600 um of glass apart) of grid x grid patches of ps x ps hexagons. Each
    patch has its own K=24 label; per piece the patches carry tissues [a, a, b, b, c, c, d, e, f] (a permutation of 6
    tissues), with a per-patch profile jitter and no batch shift. chain (grid 2): each piece is instead a chain of mixtures
    of two contrasting profiles, calibrated so the nearest-neighbour cosines are evenly spaced in [0.90, 0.995]. Returns
    (section id per hex row, tissue per hex row)."""
    rng = np.random.default_rng(seed)
    n = grid * ps
    ii, jj = (a.ravel() for a in np.meshgrid(np.arange(n), np.arange(n)))
    pat = (jj // ps) * grid + ii // ps
    base = tissue_profiles(rng, n_tis)
    if chain:
        B = np.ones((2 * n_pieces, F))
        for t in range(len(B)):
            B[t, rng.choice(F, 8, replace=False)] += 100.0
        B /= B.sum(1, keepdims=True)
        T = np.linspace(0.995, 0.90, n_pieces * (grid * grid - 1))
    xs, ys, labs, tis_all, secs, lams = [], [], [], [], [], []
    for p in range(n_pieces):
        perm = rng.permutation(n_tis)
        tis_of_pat = perm[[0, 0, 1, 1, 2, 2, 3, 4, 5]] if grid == 3 else perm[np.arange(grid * grid) % n_tis]
        off = p * (n * pitch_raw + 600.0 * pitch_raw / 18.0)
        xs.append((ii + 0.5 * (jj % 2)) * pitch_raw + off); ys.append(jj * (pitch_raw / 18.0 * 15.588))
        labs.append(((p * grid * grid + pat) % K).astype(np.int16))
        if chain:
            prof = calibrated_chain(B[2 * p], B[2 * p + 1], T[p::n_pieces])[pat]
            tis_all.append(p * grid * grid + pat)
        else:
            jit = np.exp(rng.normal(0, 0.12, (grid * grid, F)))
            prof = base[tis_of_pat[pat]] * jit[pat]
            tis_all.append(tis_of_pat[pat])
        lams.append(prof * 50); secs.append(np.full(len(ii), p))
    x, y, lab, tis, sec = (np.concatenate(v) for v in (xs, ys, labs, tis_all, secs))
    cnt = rng.poisson(np.vstack(lams))
    write_prep(d, x, y, lab, cnt, seed)
    return sec, tis


def build_on(d, out, pitch_um=18.0, upu=1.0, seeds=(1, 2, 3), **kw):
    return kit.build(f"{d}/hex.txt", f"{d}/feat.tsv", [f"{d}/s{s}.results.tsv" for s in seeds], pitch_um, out,
                     "synthetic", units_per_um=upu, **dict(dict(log=QUIET, params=PUP), **kw))


def same_kit(a, b):
    fails = []
    compare_kits(a, b, f"{a} vs {b}", fails)
    return not fails and read(f"{a}/prof_genes_x_domains.tsv.gz") == read(f"{b}/prof_genes_x_domains.tsv.gz"), fails


def test_descent_identity_lattices(tmp_path):
    """Floor descent off and on give the same kit, file for file, wherever >= 20 domains reach the band at the area floor:
    12 um (blocks of 576 hexagons over the 450 floor), 18 um and 36 um (blocks of 324); no floor_rung line."""
    for pitch, bs in ((12.0, 24), (18.0, 18), (36.0, 18)):
        d = f"{tmp_path}/p{pitch:.0f}"; os.makedirs(d)
        slide(d, pitch, bs=bs)
        r_on = build_on(d, f"{d}/on", pitch)
        r_off = build_on(d, f"{d}/off", pitch, floor_descent=False)
        ok, fails = same_kit(f"{d}/on", f"{d}/off")
        assert ok, (pitch, fails)
        assert r_on["floor"] == kit.area_floor(pitch, params=PUP) and r_on["floor_rung"] == r_off["floor_rung"] == 0, (pitch, r_on)
        assert r_on["cut"] is not None and "floor_rung" not in read(f"{d}/on/kit_report.txt"), pitch
        assert not os.path.exists(f"{d}/on/class_sections.tsv")


def test_descent_identity_units(tmp_path):
    """18 um at 1 unit/um and the same slide with coordinates x 2 at 2 units/um: floor 200 in both, the same reports,
    descent on and off."""
    d1, d2 = f"{tmp_path}/u1", f"{tmp_path}/u2"
    os.makedirs(d1); os.makedirs(d2)
    slide(d1, 18.0); slide(d2, 36.0)
    reps = []
    for d, upu in ((d1, 1.0), (d2, 2.0)):
        for fd in (True, False):
            r = build_on(d, f"{d}/kit_{fd}", 18.0, upu, floor_descent=fd)
            assert r["floor"] == 200 and r["floor_rung"] == 0, r
            reps.append(read(f"{d}/kit_{fd}/kit_report.txt"))
    assert len(set(reps)) == 1 and "floor_rung" not in reps[0]
    assert same_kit(f"{d1}/kit_True", f"{d1}/kit_False")[0] and same_kit(f"{d2}/kit_True", f"{d2}/kit_False")[0]


SINGLE_FLOOR_REPORT_KEYS = ["dataset", "lattice_um", "n_hex", "n_domains", "floor", "knee", "subfloor_hex", "cut",
                            "section_molecules"] + \
    [f"sweep_iters{it}_floor{fl}" for it in (0, 2, 5, 10, 20) for fl in (50, 100, 200, 400)]


def test_small_pieces_descends(tmp_path):
    """9 pieces of 9 tissue patches of 144 hexagons each at 18 um (every patch under the 200 floor). Descent off: no domain
    at the floor, NO-CLEAN-CUT, the single-floor report. Descent on: rung 1 (100 hexagons), a cut, one class per tissue,
    every class with domains in >= 2 sections, and the report-only reads."""
    d = str(tmp_path)
    sec, tis = patch_slide(d, 12)
    off = build_on(d, f"{d}/off", sections=sec, floor_descent=False)
    assert off["cut"] is None and off["n_domains"] == 0 and off["floor_rung"] == 0, off
    assert [l.split("\t")[0] for l in read(f"{d}/off/kit_report.txt").splitlines()] == SINGLE_FLOOR_REPORT_KEYS
    msgs = []
    on = build_on(d, f"{d}/on", sections=sec, log=msgs.append)
    assert on["floor_rung"] == 1 and on["floor"] == 100 and on["cut"] is not None and on["n_domains"] == 81, on
    rep = kit.read_report(f"{d}/on")
    assert rep["floor_rung"] == "1" and rep["floor_area_um2"] == "28060.0" and rep["floor"] == "100", rep
    assert [l.split("\t")[0] for l in read(f"{d}/on/kit_report.txt").splitlines()] == \
        SINGLE_FLOOR_REPORT_KEYS + ["nn_sections", "floor_rung", "floor_area_um2"]
    assert any("floor descent: 0 domains in the band (< 20) at 200 hexagons -> rung 1 (28060 um^2)" in m for m in msgs), msgs
    c2d, dom = kit_classes_by_domain(f"{d}/on")
    assert len(set(c2d.values())) == 6, len(set(c2d.values()))
    cs = [l.rstrip("\n").split("\t") for l in open(f"{d}/on/class_sections.tsv")]
    assert cs[0][:4] == ["class", "n_domains", "n_hex", "n_sections"] and len(cs) == 7
    assert all(int(r[3]) >= 2 for r in cs[1:]) and sum(int(r[1]) for r in cs[1:]) == 81, cs
    sa = [l.rstrip("\n").split("\t") for l in open(f"{d}/on/class_seed_ari.tsv")]
    assert [r[0] for r in sa[1:]] == ["s2", "s3"] and all(float(r[6]) > 0.9 for r in sa[1:]), sa
    assert on["class_seed_ari"] == [r[6] for r in sa[1:]]
    assert any(m.startswith("descended kit (report only): classes in >=2 sections: 1.000") for m in msgs), msgs


def test_ratio_failure_no_descent(tmp_path):
    """A gapless band (9 pieces, each a calibrated chain of 4 patch profiles of 324 hexagons: 36 domains, every one in the
    band at the 18 um floor of 200): NO-CLEAN-CUT by the ratio, which never descends -> floor_rung 0 recorded."""
    d = str(tmp_path)
    sec, _ = patch_slide(d, 18, grid=2, chain=True)
    msgs = []
    r = build_on(d, f"{d}/kit", sections=sec, log=msgs.append)
    assert r["cut"] is None and r["floor_rung"] == 0 and r["n_domains"] == 36, (r, [m for m in msgs if "gap" in m])
    assert not any("floor descent:" in m for m in msgs) and any("largest gap" in m for m in msgs), msgs
    assert kit.read_report(f"{d}/kit")["floor_rung"] == "0"


def test_descent_exhausted(tmp_path):
    """Patches of 36 hexagons, under every rung (200 / 100 / 50 at 18 um): NO-CLEAN-CUT at rung 2, recorded."""
    d = str(tmp_path)
    sec, _ = patch_slide(d, 6)
    msgs = []
    r = build_on(d, f"{d}/kit", sections=sec, log=msgs.append)
    assert r["cut"] is None and r["floor_rung"] == 2 and r["floor"] == 50 and r["n_domains"] == 0, r
    rep = kit.read_report(f"{d}/kit")
    assert rep["floor_rung"] == "2" and rep["floor_area_um2"] == "14030.0" and rep["cut"] == "None", rep
    assert sum("floor descent:" in m for m in msgs) == 2 and not os.path.exists(f"{d}/kit/class_sections.tsv")


def test_g2_empty_overlap(tmp_path):
    """No domain at the floor on either seed: G2 reports n/a and SEED-UNSTABLE, never the 1.000 that adjusted_rand returns
    on an empty overlap."""
    d = str(tmp_path)
    sec, _ = patch_slide(d, 6, n_pieces=2)
    msgs = []
    r = build_on(d, f"{d}/kit", sections=sec, log=msgs.append, floor_descent=False)
    g2 = [m for m in msgs if m.startswith("G2 seed stability")]
    assert len(g2) == 2 and all("= n/a" in m and "SEED-UNSTABLE" in m for m in g2), g2
    assert not any("1.000" in m for m in g2) and r["seed_ari"] == ["n/a", "n/a"]


def test_one_seed_kit(tmp_path):
    """One seed (a kit from a Catalog model of K about 24): the same domains, cut and classes as the three-seed kit (they
    come from seed 1), seed ARIs 'not measured' (log, summary, kit_report seed_ari line); a descended one-seed kit writes
    class_seed_ari.tsv with no rows and reports the class ARI 'not measured'."""
    d1 = f"{tmp_path}/a"; os.makedirs(d1)
    slide(d1, 18.0)
    r3 = run(d1, 18.0, 1.0, f"{d1}/k3")
    msgs = []
    r1 = run(d1, 18.0, 1.0, f"{d1}/k1", seeds=(1,), log=msgs.append)
    assert r1["cut"] == r3["cut"] and r1["n_domains"] == r3["n_domains"] and r1["seed_ari"] == "not measured"
    assert any("G2 seed stability: not measured (one seed)" in m for m in msgs), msgs
    rep1, rep3 = read(f"{d1}/k1/kit_report.txt"), read(f"{d1}/k3/kit_report.txt")
    assert rep1 == rep3 + "seed_ari\tnot measured\n"
    assert read(f"{d1}/k1/classes.tsv") == read(f"{d1}/k3/classes.tsv")
    assert [l.split("\t")[0] for l in open(f"{d1}/k1/seeds.tsv")] == ["role", "reference"]
    d2 = f"{tmp_path}/b"; os.makedirs(d2)
    sec, _ = patch_slide(d2, 12)
    msgs = []
    on = build_on(d2, f"{d2}/on", seeds=(1,), sections=sec, log=msgs.append)
    assert on["floor_rung"] == 1 and on["cut"] is not None and on["class_seed_ari"] == "not measured", on
    assert read(f"{d2}/on/class_seed_ari.tsv").splitlines() == ["seed\tfloor\tn_domains\tcut\tn_classes\tn_hex_both\tclass_ari_vs_s1"]
    assert any("class ARI not measured (one seed)" in m for m in msgs), msgs


def test_domain_profiles(tmp_path):
    """Hex rows onto results rows within 0.6 pitch: a far row is skipped, a second row on one centre adds to the profile
    and its total replaces the first's (last row wins)."""
    from scipy.spatial import cKDTree
    d = str(tmp_path)
    x = np.array([0.0, 1.0, 2.0]); dom = np.array([0, -1, 5])
    with open(f"{d}/hex.txt", "w") as fh:
        fh.write("a\t0.1\t0\t1\t3\t0 3\n")              # -> row 0 (domain 0)
        fh.write("b\t1.0\t0.7\t1\t9\t1 9\n")            # 0.7 pitch from row 1: skipped
        fh.write("c\t2.0\t0\t2\t5\t1 2\t2 3\n")        # -> row 2 (domain 5)
        fh.write("d\t-0.1\t0\t1\t4\t2 4\n")             # -> row 0 again
    tree = cKDTree(np.column_stack([x, 0 * x]))
    for chunk in (50000, 1):                            # one chunk, or one row per chunk: the same answer
        prof, tot, ids, n = kit.domain_profiles(f"{d}/hex.txt", tree, dom, 3, 1.0, chunk=chunk)
        assert ids == {0: 0, 5: 1} and n == 4
        assert prof.tolist() == [[3, 0, 4], [0, 2, 3]] and tot.tolist() == [4, 0, 5]
    prof, tot, ids, n, rs = kit.domain_profiles(f"{d}/hex.txt", tree, dom, 3, 1.0, hex_sec=np.array([0, 1, 2, 3]))
    assert rs.tolist() == [3, -1, 2]
    with pytest.raises(kit.KitError):
        kit.domain_profiles(f"{d}/hex.txt", tree, dom, 2, 1.0)          # gene index 2 >= F = 2


def recompose(d, w=0.1, seed=3):
    """Rewrite s1's posteriors as (1 - w) x its block's composition-group profile plus w on the row's label (kept the
    argmax, so the domains do not move). Groups: blocks -> 12 pairs + 12 alone, drawn independently of the tissues."""
    rng = np.random.default_rng(seed)
    grp = rng.permutation(np.r_[np.repeat(np.arange(12), 2), np.arange(12, 24)])
    base = np.ones((24, K))
    for g in range(24):
        base[g, rng.choice(K, 8, replace=False)] += 6.0
    base /= base.sum(1, keepdims=True)
    jit = np.exp(rng.normal(0, 0.12, (NB * NB, K)))
    lines = open(f"{d}/s1.results.tsv").read().splitlines()
    out = [lines[0]]
    for line in lines[1:]:
        key, x, y, *p = line.split("\t")
        lab = int(np.argmax(np.array(p, float)))
        jj = int(round(float(y) / 15.588)); ii = int(round(float(x) / 18.0 - 0.5 * (jj % 2)))
        b = (jj // BS) * NB + ii // BS
        c = base[grp[b]] * jit[b]; c /= c.sum()
        q = (1 - w) * c; q[lab] = q.max() + w; q /= q.sum()
        out.append(f"{key}\t{x}\t{y}\t" + "\t".join(f"{v:.4f}" for v in q))
    open(f"{d}/s1.results.tsv", "w").write("\n".join(out) + "\n")
    return grp


def test_composition_profile(tmp_path):
    """profile="composition": the cut and classes come from the reference seed's mean posterior per domain. Posteriors
    whose composition groups cut across the tissues give classes that follow the groups (gene: they follow the tissues);
    the report adds profile + cut_gene (= the gene kit's cut), and record_cls re-derives the classes from prof_comp."""
    d = str(tmp_path)
    x, y, tis, _ = slide(d, 18.0)
    grp = recompose(d)
    bk = lambda xs, ys: ((np.round(ys / 15.588).astype(int) // BS) * NB    # noqa: E731
                         + np.round(xs / 18.0 - 0.5 * (np.round(ys / 15.588).astype(int) % 2)).astype(int) // BS)
    rg, rc = run(d, 18.0, 1.0, f"{d}/gene"), run(d, 18.0, 1.0, f"{d}/comp", profile="composition")
    assert rg["cut"] is not None and rc["cut"] is not None and rg["cut"] != rc["cut"], (rg["cut"], rc["cut"])
    rep = kit.read_report(f"{d}/comp")
    assert rep["profile"] == "composition" and float(rep["cut_gene"]) == rg["cut"], rep
    assert "profile" not in kit.read_report(f"{d}/gene")
    for prof, want_grp in (("gene", False), ("comp", True)):
        z = np.load(f"{d}/{prof}/domain_map.npz"); dom = z["dom"]
        kc = kit.record_cls(f"{d}/{prof}", dom)
        ds = np.unique(dom[dom >= 0])
        blk = bk(z["x"], z["y"])
        dcls = np.array([kc[dom == q][0] for q in ds])
        dgrp = np.array([grp[np.bincount(blk[dom == q]).argmax()] for q in ds])
        a = ari(dcls, dgrp)
        assert (a > 0.5) if want_grp else (a < 0.2), (prof, a)
    with pytest.raises(kit.KitError):
        run(d, 18.0, 1.0, f"{d}/bad", profile="composition", crop=0.25)
