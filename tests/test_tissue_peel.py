"""cartoagent.tissue.peel on a synthetic hex lattice (ported from carto-ops tests/test_peel.py; offline: an injected fit or a
fake punkst through tools.run).

4 organs + a thin strip + background. Seed 2 has no strip topic in round 0, so the strip fails round 0 and must be recovered
by the residue fit (mocked: the strip is its own topic in every seed). Covers the dump returns, rim (an own-tissue strip
keeps its bed; a same-topic fragment extends the background bed), merge, classveto, gate, the stop rules, one RESIDUE bed,
the default switches, per-section in-tissue cuts, sections (one section = no-section path; two offset copies = the same
beds on both), units_per_um = 2, the kit record classes, the run on a kit directory (NO-CLEAN-CUT and descended kits), the
two draws and the draw of record, the punkst topic-model argv, and exit 4 for a missing value.
"""
import json
import os
import shutil

import numpy as np
import pytest

from cartoagent import fitprep, hexgrid, tools
from cartoagent import params as params_mod
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tissue import peel as P
from test_tissue_kit import pup_params

PUP = pup_params()
PP = P.peel_params(pup_params())

N_SIDE = 90
OFF = dict(rim=False, merge=False, gate=False, classveto=False, empty=1, maxr=6)   # the base run's switches


def slide(rng):
    ii, jj = np.meshgrid(np.arange(N_SIDE), np.arange(N_SIDE)); ii, jj = ii.ravel(), jj.ravel()
    x = ii + 0.5 * (jj % 2); y = jj * 0.8660254
    truth = np.full(len(x), 5, np.int16)                                   # 5 = background
    for k, (x0, y0) in enumerate([(8, 8), (52, 8), (8, 48), (52, 48)]):    # organs 0-3 (30 x 30 blocks)
        truth[(ii >= x0) & (ii < x0 + 30) & (jj >= y0) & (jj < y0 + 30)] = k
    truth[(jj >= 42) & (jj < 45)] = 4                                      # strip 4 (3 rows wide)
    F = 40; prof_t = np.ones((6, F)) * 0.2
    for t in range(6):
        prof_t[t, t * 6:(t + 1) * 6] = 5.0
    counts = rng.poisson(prof_t[truth] * 6)
    return ii, jj, x, y, truth, prof_t, counts


class World:
    """One synthetic slide (optionally `copies` copies offset in x, coordinates x `scale`) written as a prep + seeds."""

    def __init__(self, tmp, rng, copies=1, scale=1.0, gap=500.0, counts=None):
        ii, jj, x, y, truth, self.prof_t, c = slide(rng)
        x, y = np.round(x, 4), np.round(y, 4)      # as written (%.4f), so that x 2 scales the parsed coordinates exactly
        self.counts1 = c if counts is None else counts
        n1 = len(x)
        self.ii = np.tile(ii, copies); self.truth = np.tile(truth, copies)
        self.sec = np.repeat(np.arange(copies), n1)
        self.x = (np.concatenate([x + s * (N_SIDE + gap) for s in range(copies)])) * scale
        self.y = np.tile(y, copies) * scale
        self.counts = np.tile(self.counts1, (copies, 1))
        self.N = len(self.x); self.F = self.counts.shape[1]
        self.keys = [f"{i:08x}" for i in range(self.N)]
        self.kidx = {k: i for i, k in enumerate(self.keys)}
        self.tmp = tmp
        self.fit_seeds = []
        os.makedirs(tmp, exist_ok=True)
        self.hex = self.write_hex(f"{tmp}/hex.txt", self.counts)
        self.meta = f"{tmp}/hex.json"
        json.dump(dict(n_units=self.N, n_features=self.F, offset_data=3, dictionary={f"g{g}": g for g in range(self.F)}),
                  open(self.meta, "w"))
        ii_, t_ = self.ii, self.truth
        s1 = t_.copy(); s1[t_ == 5] = 5 + (ii_[t_ == 5] * 3 // N_SIDE)    # seed 1: everything, background = 3 bands
        s2 = t_.copy(); s2[t_ == 4] = 5                                  # seed 2: strip lost into background
        s3 = t_.copy(); flip = rng.random(n1) < 0.02                     # seed 3: 2 % noise (same rows in every copy)
        noise = rng.integers(0, 8, flip.sum()); fl = np.tile(flip, copies); s3[fl] = np.tile(noise, copies)
        self.seeds = []
        for s, lab in enumerate([s1, s2, s3], 1):
            p = f"{tmp}/k_s{s}.results.tsv"; self.write_results(p, self.keys, self.x, self.y, lab, 8); self.seeds.append(p)

    def write_hex(self, path, cnt):
        with open(path, "w") as fh:
            for i in range(len(cnt)):
                nz = np.where(cnt[i] > 0)[0]
                fh.write(f"{self.keys[i]}\t{self.x[i]:.4f}\t{self.y[i]:.4f}\t{len(nz)}\t{cnt[i].sum()}\t"
                         + "\t".join(f"{g} {cnt[i, g]}" for g in nz) + "\n")
        return path

    @staticmethod
    def write_results(path, ks, xs, ys, lab, K):
        with open(path, "w") as fh:
            fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(K))) + "\n")
            for i in range(len(lab)):
                p = np.full(K, 0.01); p[lab[i]] = 1 - 0.01 * (K - 1)   # a posterior: sums to 1
                fh.write(f"{ks[i]}\t{xs[i]:.4f}\t{ys[i]:.4f}\t" + "\t".join(f"{v:.3f}" for v in p) + "\n")

    def mock(self, ext=False):
        def fit(hexr, metar, feat, K, seed, prefix):
            self.fit_seeds.append(seed)
            rows = [l.split("\t", 3) for l in open(hexr)]
            rk = [p[0] for p in rows]; rx = np.array([float(p[1]) for p in rows]); ry = np.array([float(p[2]) for p in rows])
            gi = np.array([self.kidx[k] for k in rk])
            t, ii = self.truth[gi], self.ii[gi]
            if ext:                                          # a strip fragment shares the background's topic
                lab = np.where(((t == 4) & (ii < 10)) | (t == 5), 0, 1 + (ii * (K - 1) // N_SIDE))
            else:                                            # strip = topic 0 everywhere
                lab = np.where(t == 4, 0, 1 + (ii * (K - 1) // N_SIDE))
            os.makedirs(os.path.dirname(prefix), exist_ok=True)
            self.write_results(f"{prefix}.results.tsv", rk, rx, ry, lab.astype(np.int16), K)
            return f"{prefix}.results.tsv"
        return fit

    def run(self, tag, ext=False, hexfile=None, **kw):
        kw.setdefault("pitch_um", 1.0); kw.setdefault("min_area_um2", 30 * P.HEX_UM2)
        kw.setdefault("bar", 0.8); kw.setdefault("k", 8); kw.setdefault("sections", None); kw.setdefault("params", PUP)
        return P.run(hexfile or self.hex, self.meta, "", self.seeds, 0.9, self.truth.astype(np.int64), f"{self.tmp}/{tag}",
                     self.mock(ext), name="demo", **kw)


def files(d):
    return {f: open(f"{d}/{f}", "rb").read() for f in sorted(os.listdir(d)) if f.startswith("peel_") and f.endswith(".tsv")}


def npz(d):
    z = np.load(f"{d}/peel_demo_rows.npz")
    return {k: z[k] for k in z.files}


def same_npz(a, b):
    return a.keys() == b.keys() and all(np.array_equal(a[k], b[k]) for k in a)


def test_peel_loop(tmp_path):
    tmp = str(tmp_path); rng = np.random.default_rng(0)
    W = World(f"{tmp}/w1", rng)
    prof_t, truth, ii = W.prof_t, W.truth, W.ii
    FL = PP["floor_um2"]
    assert P.floor_hexagons(FL, 18.0) == 200 and P.floor_hexagons(FL, 12.0) == 450 \
        and P.floor_hexagons(FL, 18.0) == P.floor_hexagons(FL * 4, 36.0), "floor = 200 hexagons at 18 um, area-matched"

    # ---- base run (K = 8 in every round) + dump returns ----
    bed, beds, rounds = W.run("base", dump=True, **OFF)
    for f in sorted(os.listdir(f"{W.tmp}/base")):          # the dump's matched maps reproduce every logged return
        if f.startswith("dump_r"):
            z = np.load(f"{W.tmp}/base/{f}")
            for c in range(len(z["stable"])):
                for s, col in ((0, "cls2"), (1, "cls3")):
                    a, b = z["cls1"] == c, z[col] == c
                    assert abs((a & b).sum() / max((a | b).sum(), 1) - z["rets"][c, s]) < 1e-6, (f, c, s)
    assert all(int(rr["K"]) == 8 for rr in rounds), "every round fits at K = 8"
    r0 = [b for b in beds if b["round"] == 0 and b["bed"] >= 0]
    r1 = [b for b in beds if b["round"] == 1 and b["bed"] >= 0]
    assert len(r0) == 5, f"round 0 should peel 4 organs + background, got {len(r0)}"
    assert all(int(l.split("\t")[10]) in (0, 1, 2, 3, 5) for l in open(f"{W.tmp}/base/peel_demo_beds.tsv").readlines()[1:]
               if l.split("\t")[1] == "0" and l.split("\t")[0] != "-1"), "round-0 beds do not match the organs"
    assert len(r1) == 1 and (truth[bed == r1[0]["bed"]] == 4).mean() > 0.9, "round 1 should peel the strip"
    assert rounds[-1]["stop"].startswith("residue"), rounds[-1]
    rec = {int(l.split("\t")[0]): l.split("\t")[4].strip() for l in open(f"{W.tmp}/base/peel_demo_record.tsv").readlines()[1:]}
    assert rec[4] == "1" and all(rec[k] == "0" for k in (0, 1, 2, 3)), rec
    assert sum(b["top_genes"] == "RESIDUE" for b in beds) == 1 and beds[-1]["top_genes"] == "RESIDUE", "one RESIDUE bed, last"
    zb = npz(f"{W.tmp}/base")
    assert (zb["bed"][zb["intissue"]] >= 0).all() and (zb["bed"][~zb["intissue"]] == -1).all(), "every in-tissue row in one bed"
    prov = json.load(open(f"{W.tmp}/base/peel_demo.provenance.json"))
    assert prov["params"]["fit_seeds"] == [1, 2, 3] and prov["notes"]["residue_fits"][0]["seed"] == 1
    base_files = files(f"{W.tmp}/base")

    # ---- on a kit directory (run_with_kit), every residue fit REUSED from the base run (punkst never called) ----
    shutil.copytree(f"{W.tmp}/base", f"{W.tmp}/cli", ignore=shutil.ignore_patterns("peel_*", "dump_*"))
    np.savez(f"{W.tmp}/rec.npz", cls=truth.astype(np.int16))
    kd0 = f"{W.tmp}/kit0"; os.makedirs(kd0); open(f"{kd0}/kit_report.txt", "w").write("cut\t0.9\n")
    sw = {k: v for k, v in OFF.items()}
    common = dict(pitch_um=1.0, name="demo", bar=0.8, k=8, params=PUP, **sw)
    P.run_with_kit(W.hex, W.meta, W.meta, W.seeds, kd0, f"{W.tmp}/rec.npz", f"{W.tmp}/cli", min_area_um2=30 * P.HEX_UM2,
                   **common)
    assert files(f"{W.tmp}/cli") == base_files and same_npz(npz(f"{W.tmp}/cli"), zb), "sections auto + npz record = the base run"
    # a descended kit: exit 3 without descended_kit_proceed, exit 4 with a disagreeing min_area_um2, and with the flag the
    # peel runs at the kit's integer floor (here 30, = the base run)
    open(f"{kd0}/kit_report.txt", "w").write("cut\t0.9\nfloor\t30\nfloor_rung\t1\n")
    with pytest.raises(AmbiguousError) as e:
        P.run_with_kit(W.hex, W.meta, W.meta, W.seeds, kd0, f"{W.tmp}/rec.npz", f"{W.tmp}/cli3", **common)
    assert e.value.exit_code == 3 and len(e.value.choices) == 2
    with pytest.raises(UserFixableError) as e:
        P.run_with_kit(W.hex, W.meta, W.meta, W.seeds, kd0, f"{W.tmp}/rec.npz", f"{W.tmp}/cli3",
                       descended_kit_proceed=True, min_area_um2=60 * P.HEX_UM2, **common)
    assert "would disagree" in str(e.value) and e.value.exit_code == 4
    shutil.copytree(f"{W.tmp}/base", f"{W.tmp}/cli3", ignore=shutil.ignore_patterns("peel_*", "dump_*"))
    P.run_with_kit(W.hex, W.meta, W.meta, W.seeds, kd0, f"{W.tmp}/rec.npz", f"{W.tmp}/cli3", descended_kit_proceed=True,
                   **common)
    assert files(f"{W.tmp}/cli3") == base_files and same_npz(npz(f"{W.tmp}/cli3"), zb), \
        "a descended kit runs at the kit's floor (= the base run)"
    open(f"{kd0}/kit_report.txt", "w").write("cut\tNone\n")
    with pytest.raises(UserFixableError) as e:
        P.run_with_kit(W.hex, W.meta, W.meta, W.seeds, kd0, "kit", f"{W.tmp}/cli2", pitch_um=1.0, params=PUP)
    assert "NO-CLEAN-CUT" in str(e.value) and e.value.exit_code == 4

    # ---- same-tissue metric ----
    a = prof_t[0] * 1000
    assert P.sqrt_cos(a, a * 3.7) > 0.999 and P.sqrt_cos(a, prof_t[1] * 1000) < 0.9 and P.sqrt_cos(a, a + rng.poisson(a * 0.05)) >= 0.9

    # ---- rim ----
    bed4, _, rounds4 = W.run("rim", **dict(OFF, rim=True))
    assert np.array_equal(bed, bed4) and int(rounds4[1]["rim_rows"]) > 0, "rim: an own-tissue strip must still open its own bed"
    fr = (truth == 4) & (ii < 10)
    bed6, _, rounds6 = W.run("rimneg", ext=True, **dict(OFF, rim=True))
    bg6 = int(np.bincount(bed6[truth == 5][bed6[truth == 5] >= 0]).argmax())
    assert (bed6[fr] != bg6).all() and int(rounds6[1]["extended"]) == 0, "rim: strip tissue sharing a topic with its rim must NOT extend"
    c5 = W.counts.copy(); c5[fr] = rng.poisson(prof_t[5] * 6, size=(fr.sum(), W.F))   # 30 strip rows that are background tissue
    hex5 = W.write_hex(f"{W.tmp}/hex5.txt", c5)
    bed5, beds5, rounds5 = W.run("rimext", ext=True, hexfile=hex5, **dict(OFF, rim=True))
    bg = int(np.bincount(bed5[truth == 5][bed5[truth == 5] >= 0]).argmax())
    assert (bed5[fr] == bg).mean() > 0.9 and int(rounds5[1]["extended"]) >= 1, "rim: the fragment must extend the background bed"
    assert any(str(bb.get("extends", "")).startswith(f"{bg}:") for bb in beds5), "rim: the extension must be logged against its bed"

    # ---- merge + classveto, unit level ----
    tb_ = np.array([0, 0, 0, 1, 1, 2, 2, 2, 2, -1]); bd_ = [dict(n_hex=3), dict(n_hex=2), dict(n_hex=4)]
    bp_ = {0: prof_t[5] * 30, 1: prof_t[5] * 20, 2: prof_t[0] * 40}
    sv, mg = P.merge_same_tissue(tb_, bd_, bp_, [0, 1, 2], 0.9)
    assert sv == 2 and mg == [], "survivor = largest candidate; a different tissue never merges"
    sv, mg = P.merge_same_tissue(tb_, bd_, bp_, [0, 1], 0.9)
    assert sv == 0 and mg == [1] and (tb_ == 1).sum() == 0 and bd_[0]["n_hex"] == 5 and bd_[1]["merged_into"] == 0 and 1 not in bp_
    assert np.allclose(bp_[0], prof_t[5] * 50), "the survivor's profile absorbs the merged bed's"
    tbA = np.array([0, 0, 0, 1, 1]); bdA = [dict(n_hex=3), dict(n_hex=2)]; bpA = {0: prof_t[5] * 30, 1: prof_t[5] * 20}
    sv, mg = P.merge_same_tissue(tbA, bdA, bpA, [0, 1], 0.9, klass=lambda b: {0: 7, 1: 8}[b])
    assert mg == [] and (tbA == 1).sum() == 2, "classveto: different classes must not merge"
    sv, mg = P.merge_same_tissue(tbA, bdA, bpA, [0, 1], 0.9, klass=lambda b: 7)
    assert mg == [1], "classveto: same class merges as before"
    sv, mg = P.merge_same_tissue(np.array([0, 1]), [dict(n_hex=1), dict(n_hex=1)], {0: prof_t[5] * 3, 1: prof_t[5] * 3},
                                 [0, 1], 0.9, klass=lambda b: -1)
    assert mg == [], "classveto: unknown class never merges"
    bed7, _, _ = W.run("rimmerge", ext=True, hexfile=hex5, **dict(OFF, rim=True, merge=True))
    assert np.array_equal(bed7, bed5), "merge: with one candidate per domain the map equals the rim-only run"
    bed7v, _, _ = W.run("rimmergeveto", ext=True, hexfile=hex5, **dict(OFF, rim=True, merge=True, classveto=True))
    assert np.array_equal(bed7v, bed5), "classveto: nothing to merge in the demo -> the rim/merge map is unchanged"

    # ---- gate: residue rounds have < 20 domains -> no certified cut -> no new bed; extensions still move rows ----
    bedg, bedsg, roundsg = W.run("gate", **dict(OFF, gate=True))
    assert int(roundsg[1]["gated"]) >= 1 and roundsg[1]["gap_cut"] == "none", roundsg[1]
    assert not any(b["round"] >= 1 and b["bed"] >= 0 and b["top_genes"] != "RESIDUE" for b in bedsg), "gate: no bed opens after round 0"
    res_g = bedsg[-1]["bed"]
    assert (bedg[truth == 4] == res_g).mean() > 0.9, "gate: the strip stays in the residue"
    assert roundsg[-1]["stop"] == "no class peeled", roundsg[-1]
    bedge, _, roundsge = W.run("gate_ext", ext=True, hexfile=hex5, **dict(OFF, rim=True, gate=True))
    assert int(roundsge[1]["extended"]) >= 1 and (bedge[fr] == bg).mean() > 0.9, "gate: an extension still happens"

    # ---- stop rules: empty consecutive empty rounds, maxr ----
    _, _, rs3 = W.run("empty3", **dict(OFF, gate=True, empty=3))
    assert rs3[-1]["stop"] == "3 consecutive empty rounds" and [int(r["empty_streak"]) for r in rs3][-3:] == [1, 2, 3], rs3
    _, _, rsm = W.run("maxr1", ext=True, hexfile=hex5, **dict(OFF, rim=True, gate=True, empty=3, maxr=1))
    assert rsm[-1]["stop"] == "MAXR 1" and len(rsm) == 2, rsm

    # ---- the Parameter-file values with every switch on (bar 0.70, empty 3, maxr 12; K = 8 here) ----
    bedA9, bedsA9, rA9 = P.run(W.hex, W.meta, "", W.seeds, 0.9, truth.astype(np.int64), f"{W.tmp}/a9", W.mock(), name="demo",
                               pitch_um=1.0, min_area_um2=30 * P.HEX_UM2, k=8, sections=None, params=PUP)
    assert rA9[-1]["stop"] == "3 consecutive empty rounds" and sum(b["top_genes"] == "RESIDUE" for b in bedsA9) == 1
    norm = lambda b, bs: np.where(b == bs[-1]["bed"], -9, b)  # noqa: E731  (the RESIDUE id counts the bed records)
    assert np.array_equal(norm(bedA9, bedsA9), norm(bedg, bedsg)), "defaults on the demo = the gated run"

    # ---- sections: None == all-zero ids == auto (one section); per-section in-tissue cut ----
    W.run("sec0", sections=np.zeros(W.N, np.int64), **OFF)
    assert files(f"{W.tmp}/sec0") == base_files and same_npz(npz(f"{W.tmp}/sec0"), zb), "one section must reproduce sections=None"
    W.run("secauto", sections="auto", **OFF)
    assert files(f"{W.tmp}/secauto") == base_files and same_npz(npz(f"{W.tmp}/secauto"), zb), "auto on one section = sections=None"
    tot = np.r_[np.full(10, 100), np.full(10, 1000), 50, 50]; sec = np.r_[np.zeros(10, int), np.ones(10, int), 0, 1]
    DF = PP["dense_frac"]
    it, dense = P.in_tissue(tot, sec, params=PUP)
    assert it[-2] and not it[-1] and np.allclose(dense, [DF * tot[sec == 0].mean(), DF * tot[sec == 1].mean()])
    assert tot[-1] >= DF * tot.mean(), "the slide-wide cut would have taken the sparse row of the deep section"
    rnd = np.random.default_rng(3).integers(0, 500, 1000)
    assert np.array_equal(P.in_tissue(rnd, np.zeros(1000, int), params=PUP)[0], rnd >= DF * rnd.mean()), "one section = the slide mean"

    # ---- two offset copies (two sections; the second at 4x depth): the same beds on both ----
    W2 = World(f"{tmp}/w2", np.random.default_rng(0), copies=2)
    n1 = W2.N // 2
    deep = W2.counts.copy(); deep[n1:] *= 4
    W2.counts = deep; W2.hex = W2.write_hex(f"{W2.tmp}/hex.txt", deep)
    bed2, beds2, _ = W2.run("two", sections=W2.sec, **OFF)
    assert np.array_equal(bed2[:n1], bed2[n1:]), "two sections: the same bed on every copied row"
    z2 = npz(f"{W2.tmp}/two")
    assert np.array_equal(z2["intissue"][:n1], z2["intissue"][n1:]), "per-section cut: the deeper copy has the same tissue"
    sa = P.section_ids("auto", W2.x, W2.y, 1.0, 1.0, params=PUP)
    assert np.array_equal(sa, W2.sec), "auto: two copies 500 um apart are two sections"

    # ---- units_per_um = 2: coordinates x 2, pitch in um unchanged -> the same map ----
    W3 = World(f"{tmp}/w3", np.random.default_rng(0), scale=2.0, counts=W.counts1)
    bed3, _, rounds3 = W3.run("u2", units_per_um=2.0, **OFF)
    assert np.array_equal(bed3, bed), "units_per_um = 2 must reproduce the map"
    assert files(f"{W3.tmp}/u2") == base_files

    # ---- record classes from a kit directory ----
    import gzip
    kd = f"{tmp}/kit"; os.makedirs(kd)
    kdom = np.where(truth < 4, truth, -1).astype(np.int64)            # kit domains 0-3 = the organs; domain 3's twin = 7
    kdom[(truth == 3) & (ii >= 67)] = 7
    np.savez_compressed(f"{kd}/domain_map.npz", dom=kdom, x=W.x, y=W.y)
    prof_k = {d: W.counts[kdom == d].sum(0) for d in (0, 1, 2, 3, 7)}
    with gzip.open(f"{kd}/prof_genes_x_domains.tsv.gz", "wt") as fh:
        fh.write("gene\t" + "\t".join(f"DOM{d}" for d in prof_k) + "\n")
        for g in range(W.F):
            fh.write(f"g{g}\t" + "\t".join(str(prof_k[d][g]) for d in prof_k) + "\n")
    open(f"{kd}/kit_report.txt", "w").write("dataset\tdemo\ncut\t0.9\n")
    open(f"{kd}/classes.tsv", "w").write("class\tn_domains\tn_hex\ttop_genes\n" + "".join(f"{c}\t1\t1\tx\n" for c in range(4)))
    rc = P.record_classes("kit", W.keys, W.x, W.y, kit_dir=kd)
    org = [int(np.unique(rc[kdom == d])[0]) for d in (0, 1, 2, 3, 7)]
    assert len(set(org[:4])) == 4 and org[3] == org[4] and min(org) >= 1 and (rc[kdom < 0] == -1).all(), org
    assert np.array_equal(P.record_classes(f"{W.tmp}/rec.npz", W.keys, W.x, W.y), truth), "npz record source"

    # ---- two draws: draw of record + draw-dependent beds ----
    bA = np.array([0, 0, 0, 0, 1, 1, 1, 2, 2, 9, -1]); bB = np.array([5, 5, 6, 6, 7, 7, 7, 7, 9, 9, -1])
    it2 = bA >= 0
    assert P.ret_split(bA, 9, bB, 9, it2) == {0: 1.0, 1: 1.0, 2: 0.5}, "a split bed returns; a B bed half outside does not count"
    pt = P.partners(bA, 9, bB, 9, it2)
    assert pt[0][0] in (5, 6) and abs(pt[0][1] - 0.5) < 1e-9 and pt[1] == (7, 0.75, 3), pt
    dA, dB = f"{tmp}/drawA", f"{tmp}/drawB"
    for d, bb, att in ((dA, bA, {0: 1, 1: 2, 2: 1}), (dB, bB, {5: 1, 6: 1, 7: 1})):
        os.makedirs(d)
        np.savez(f"{d}/peel_t_rows.npz", x=np.arange(11.0), intissue=it2, bed=bb)
        with open(f"{d}/peel_t_beds.tsv", "w") as fh:
            fh.write("bed\tround\tattempts\ttop_genes\n")
            for b_, a_ in att.items():
                fh.write(f"{b_}\t0\t{a_}\tG{b_}:1\n")
            fh.write("-1\t0\t1\tX\n9\t1\t\tRESIDUE\n")
    rec_i, rows, summ = P.draw_of_record(dA, dB, "t", bar=0.7)
    assert rec_i == 0 and summ["stable_share"] == [0.9, 0.8], summ        # A: 9 stable of 10 in-tissue rows; B: 8
    assert [r_[0] for r_ in rows] == [0, 1, 2] and [r_[5] for r_ in rows] == [0, 1, 1], rows   # bed 1: attempts 2; bed 2: return 0.5
    assert summ["draw_dependent_rows"] == 5 and summ["draw_dependent_share"] == 0.5 and summ["needed_more_attempts"] == 1
    P.write_beds_of_record(f"{tmp}/bor.tsv", rows)
    assert open(f"{tmp}/bor.tsv").read().splitlines()[1] == "0\t0\t1\t4\t1.0000\t0\tG0:1"
    rec_s, _, summ_s = P.draw_of_record(dB, dA, "t", bar=0.7)              # the second draw has the larger stable share
    assert rec_s == 1 and summ_s["record"] == dA and summ_s["stable_share"] == [0.8, 0.9], summ_s
    assert P.draw_of_record(dA, dB, "t", params=PUP)[2]["bar"] == 0.70       # bar from peel.bar
    with pytest.raises(params_mod.ParamsRequired):
        P.draw_of_record(dA, dB, "t")


def test_draws_and_record(tmp_path):
    """run_draw: draw 1 and draw 2 (parallel jobs) write <out>/draw1, draw2 with the draw's own residue-fit seeds (1-3 and
    4-6; round 0 is the same); compare_draws writes beds_of_record.tsv and draw_of_record.json with the draw-dependent beds."""
    W = World(f"{tmp_path}/w", np.random.default_rng(0))
    np.savez(f"{W.tmp}/rec.npz", cls=W.truth.astype(np.int16))
    kd = f"{W.tmp}/kit"; os.makedirs(kd); open(f"{kd}/kit_report.txt", "w").write("cut\t0.9\n")
    seen = {}
    for n in (1, 2):
        W.fit_seeds = []
        P.run_draw(W.hex, W.meta, W.meta, W.seeds, kd, f"{W.tmp}/rec.npz", f"{W.tmp}/peel", n, W.mock(), pitch_um=1.0,
                   min_area_um2=30 * P.HEX_UM2, name="demo", bar=0.8, k=8, sections=None, params=PUP, **OFF)
        seen[n] = sorted(set(W.fit_seeds))
        assert os.path.exists(f"{W.tmp}/peel/draw{n}/peel_demo_beds.tsv")
    assert seen == {1: [1, 2, 3], 2: [4, 5, 6]}, seen
    assert P.draw_seeds(3, 3) == (7, 8, 9)
    with pytest.raises(UserFixableError):
        P.draw_seeds(0, 3)
    summ = P.compare_draws(f"{W.tmp}/peel", "demo", params=PUP)
    assert summ["record_draw"] == "draw1" and summ["record"] == "draw1"        # identical mock fits: a tie goes to draw 1
    assert summ["stable_share"][0] == summ["stable_share"][1] and summ["bar"] == 0.70
    rows = open(f"{W.tmp}/peel/beds_of_record.tsv").read().splitlines()
    assert rows[0] == "bed\tround\tattempts\trows\treturn_other\tdraw_dependent\ttop_genes" and len(rows) == summ["beds_of_record"] + 1
    dep = [int(r.split("\t")[0]) for r in rows[1:] if r.split("\t")[5] == "1"]
    js = json.load(open(f"{W.tmp}/peel/draw_of_record.json"))
    assert js["draw_dependent"] == dep and js["record_draw"] == "draw1"
    with pytest.raises(UserFixableError):
        P.compare_draws(f"{W.tmp}/nothing", "demo", params=PUP)


def test_composition_profile(tmp_path):
    """A composition peel (kit profile composition): within-round classes on the mean seed-1 posterior, cross-round tests
    on gene profiles at cut_gene. Seed 1 splits the background into three topic bands of one gene profile: the gene peel
    classes them as one tissue (6 classes in round 0), the composition peel as three (8); the organs peel to the same
    beds either way, and the residue rounds run the cross-round tests. A composition peel without cut_gene, and a cosine
    between profiles of different spaces (K factors vs F genes), are refused."""
    W = World(f"{tmp_path}/w", np.random.default_rng(0))
    _, bsg, rg = W.run("gene")
    _, bsc, rc = W.run("comp", profile="composition", cut_gene=0.9)
    assert (rg[0]["n_classes"], rc[0]["n_classes"]) == (6, 8), (rg[0], rc[0])
    organs = lambda bs: sorted(b["n_hex"] for b in bs if b["round"] == 0 and b["bed"] >= 0 and b["n_hex"] == 898)  # noqa: E731
    assert organs(bsg) == organs(bsc) == [898] * 4, (organs(bsg), organs(bsc))
    assert len(rc) > 1 and any(b.get("cos_to_bed") for b in bsc if b["round"] > 0), "the cross-round tests did not run"
    with pytest.raises(UserFixableError):
        W.run("nocut", profile="composition")
    with pytest.raises(AssertionError):
        P.sqrt_cos(np.ones(8), np.ones(W.F))


def test_seed_workers_fit_the_cores():
    import functools
    f8 = functools.partial(P.punkst_fit, threads=8)
    assert P.seed_workers(f8, cores=32) == 3 and P.seed_workers(f8, cores=16) == 2 and P.seed_workers(f8, cores=4) == 1
    assert P.seed_workers(lambda *a: None, cores=2) == 2                     # a stub has no threads: one each
    tools.configure(threads=4)
    try:                                                                       # bare punkst_fit: tools.threads()
        assert P.seed_workers(P.punkst_fit, cores=4) == 1 and P.seed_workers(P.punkst_fit, cores=12) == 3
    finally:
        tools.configure()
    assert P.seed_workers(f8, cores=64, n_seeds=5) == 5


class FakePunkst:
    """Replaces tools.run: records argv and writes what punkst topic-model writes under --out-prefix."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, stdout=None, check=True, capture=False, cwd=None):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        assert cmd[:2] == ["punkst", "topic-model"]
        pre = cmd[cmd.index("--out-prefix") + 1]
        K = int(cmd[cmd.index("--n-topics") + 1])
        hexgrid.write_model(pre + ".model.tsv", ["g0", "g1"], np.ones((2, K)))
        hexgrid.write_results(pre + ".results.tsv", ["a"], [0.0], [0.0], np.full((1, K), 1 / K))
        if stdout:
            open(stdout, "w").write("fake punkst log\n")


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


@pytest.mark.parametrize("n_units,epochs", [(1000, 1200), (1_000_000, 2)])
def test_punkst_fit_argv(tmp_path, monkeypatch, n_units, epochs):
    """punkst_fit runs punkst topic-model through tools.run with the seed, --reproducible-init, --transform and the epochs
    rule max(fit_min_epochs, round(fit_unit_epochs / n_units)); the outputs are published from <prefix>.partial, the punkst
    version is recorded in <prefix>.fit.json, and an existing results file is reused."""
    fake = FakePunkst()
    monkeypatch.setattr(tools, "run", fake)
    monkeypatch.setattr(tools, "tool_version", lambda t: "v-test" if t == "punkst" else None)
    rdir = tmp_path / "r1"; rdir.mkdir()
    (rdir / "hex_res.txt").write_text("")
    (rdir / "hex_res.json").write_text(json.dumps({"offset_data": 3, "n_units": n_units, "n_features": 2,
                                                   "dictionary": {"g0": 0, "g1": 1}}))
    prefix = str(rdir / "s5")
    S = P.fit_settings(pup_params())
    via = []                                             # the command is built in one place: fitprep.topic_model
    real_tm = fitprep.topic_model
    monkeypatch.setattr(fitprep, "topic_model", lambda *a, **kw: via.append(kw) or real_tm(*a, **kw))
    res = P.punkst_fit(str(rdir / "hex_res.txt"), str(rdir / "hex_res.json"), "feat.tsv", 8, 5, prefix, threads=2, settings=S)
    assert len(via) == 1 and via[0]["threads"] == 2 and via[0]["reproducible_init"]
    assert res == prefix + ".results.tsv" and os.path.exists(res) and os.path.exists(prefix + ".model.tsv")
    assert not [f for f in os.listdir(rdir) if ".partial" in f], "partial files published"
    (cmd,) = fake.calls
    assert _arg(cmd, "--seed") == "5" and "--reproducible-init" in cmd and "--transform" in cmd
    assert _arg(cmd, "--n-epochs") == str(epochs) and _arg(cmd, "--n-topics") == "8" and _arg(cmd, "--threads") == "2"
    assert _arg(cmd, "--minibatch-size") == "500" and _arg(cmd, "--min-count-train") == "20"
    assert _arg(cmd, "--out-prefix") == prefix + ".partial" and _arg(cmd, "--in-data").endswith("hex_res.txt")
    rec = json.load(open(prefix + ".fit.json"))
    assert rec["punkst_version"] == "v-test" and rec["n_epochs"] == epochs and rec["seed"] == 5 and rec["reproducible_init"]
    assert P.punkst_fit(str(rdir / "hex_res.txt"), str(rdir / "hex_res.json"), "feat.tsv", 8, 5, prefix, settings=S) == res
    assert len(fake.calls) == 1, "an existing results.tsv is reused"
    # through the loop: the default fit is punkst_fit with the Parameter file's fit settings
    W = World(str(tmp_path / "w"), np.random.default_rng(0))
    fake.calls.clear()
    with pytest.raises(UserFixableError):                  # the fake's one-row results: rows without a result -> exit 4
        P.run(W.hex, W.meta, W.meta, W.seeds, 0.9, W.truth.astype(np.int64), str(tmp_path / "loop"), pitch_um=1.0,
              min_area_um2=30 * P.HEX_UM2, k=8, sections=None, params=PUP, bar=0.8, **OFF)
    assert sorted(int(_arg(c, "--seed")) for c in fake.calls) == [1, 2, 3]
    assert all("--reproducible-init" in c and _arg(c, "--n-topics") == "8" for c in fake.calls)


def test_missing_param_exits_4(tmp_path, monkeypatch):
    """A value no Parameter file gives exits 4 (ParamsRequired naming the module.key) before any file is read or punkst
    runs: the peel's gates, the kit's smoothing (read by the peel), and the residue-fit settings."""
    fake = FakePunkst()
    monkeypatch.setattr(tools, "run", fake)
    for drop, key in (({("peel", "dense_frac")}, "dense_frac"), ({("kit", "smooth_iters")}, "smooth_iters"),
                      ({("peel", "fit_unit_epochs")}, "fit_unit_epochs")):
        with pytest.raises(params_mod.ParamsRequired) as e:
            P.run("/nonexistent/hex.txt", "/nonexistent/hex.json", "f", ["/a", "/b"], 0.9, [], str(tmp_path / "x"),
                  pitch_um=1.0, params=pup_params(drop=drop))
        assert e.value.exit_code == 4 and e.value.key == key
    assert not (tmp_path / "x").exists() and not fake.calls
    rdir = tmp_path / "r"; rdir.mkdir()
    (rdir / "m.json").write_text(json.dumps({"offset_data": 3, "n_units": 10}))
    with pytest.raises(params_mod.ParamsRequired) as e:
        P.punkst_fit("h.txt", str(rdir / "m.json"), "f", 8, 1, str(rdir / "s1"))
    assert e.value.exit_code == 4 and e.value.module == "peel" and not fake.calls
    with pytest.raises(params_mod.ParamsRequired):
        P.peel_params(None)
