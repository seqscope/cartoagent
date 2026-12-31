"""cartoagent.tissue.kit on a synthetic slide (ported from the earlier analysis code; offline, no punkst).

A hexagon lattice of 6 x 6 blocks (18 x 18 hexagons each), 12 tissues covering two blocks each and 12 tissues alone, written
as a `fit prep`-format hex.txt + feature stats + three K=24 results files.

  - the gap cut lands between the alone-in-tissue and the same-tissue nearest-neighbour cosines; classes = tissues
  - record_cls re-derives the same classes from prof_genes_x_domains.tsv.gz (the peel's kit-class source)
  - the area floor across lattices (200 at 18 um = 450 at 12 um = 50 at 36 um); a 12 um build of the same blocks has no
    domain at the floor -> NO-CLEAN-CUT (a result): kit_report cut None, no classes.tsv, record_cls refuses
  - units_per_um = 2 (coordinates doubled) gives the same kit byte for byte apart from x, y
  - sections auto: two copies 600 um apart are two Tissue sections, as passing the ids; exit 4 without the glass rule
  - one seed (a Catalog model): seed ARIs 'not measured'; a missing Parameter-file value exits 4 before any file is read

The algorithm itself (gap rule, segment and smooth, floor descent, sections, profiles) is tested in lite
(lite/tests/test_kit.py); the tests here cover what cartoagent's copy adds: its Parameter file, its exit codes and one
end-to-end build.

The gate values are the earlier pup_xenium5k profile's (every assertion was written for them): test data only, never a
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

# the earlier analysis code (kit.json, peel.json, sections.json hexagon_*), copied as test data
import copy  # noqa: E402

from helpers.tissue import KIT_PUP  # noqa: E402  (shared with the other tissue tests)

PUP_VALUES = copy.deepcopy(KIT_PUP)


def pup_params(drop=()):
    """A Params holding the pup's values (INHERITED, source the earlier analysis); `drop`: (module, key) pairs left out."""
    data = {m: {k: {"value": v, "class": "INHERITED", "source": "the earlier analysis code"}
                for k, v in kv.items() if (m, k) not in drop} for m, kv in PUP_VALUES.items()}
    return params_mod.Params(["pup_xenium5k (test data)"], data)


PUP = pup_params()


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


