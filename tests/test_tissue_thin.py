"""cartoagent.tissue.thin (ported from carto-ops cartoops/thin_tier.py), offline on synthetic hexagon lattices.

Ports carto-ops tests/test_thin_tier.py (its _selftest plus the six file-level tests) and tests/test_thin_multisection.py.
Every expectation was written for the values carto-ops registered on one Xenium 5K pup at 18 um; the package ships no
dataset values, so the tests pass them as a Parameter-file dict (PUP below), or as a carto-ops profile directory.
Dropped with the modes they tested: argmax candidates, --keep-index, the flankless `surround` stand-in and
legacy_constants. Added: the partition route (`run`), per-section null strata, and exit 4 for a missing value.
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")          # pin BLAS threads where sums are compared (effective when numpy loads here)

import csv  # noqa: E402
import gzip  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from cartoagent import domains as D  # noqa: E402
from cartoagent import params as params_mod  # noqa: E402
from cartoagent.sections import hexagon_sections  # noqa: E402
from cartoagent.tissue import thin  # noqa: E402
from cartoagent.tissue.thin import geodesic_width, lattice, pair_graph, results_inputs  # noqa: E402

# carto-ops data/profiles/pup_xenium5k/{thin_tier,sections}.json values (the registered rule); test data only
import copy  # noqa: E402

from helpers.tissue import KIT_PUP, THIN_PUP  # noqa: E402  (shared with the other tissue tests)

PUP = copy.deepcopy({**THIN_PUP, "sections": KIT_PUP["sections"]})
PHYS_MIN_AREA_UM2 = PUP["phys_min_area_um2"]
SKIP = ("thin.provenance.json",)


def score(*a, **k):
    return thin.score(*a, params=PUP, **k)


def run_arrays(*a, **k):
    k.setdefault("params", PUP)
    return thin.run_arrays(*a, **k)


def run_results(*a, **k):
    k.setdefault("params", PUP)
    return thin.run_results(*a, **k)


def files(d, skip=()):
    return {f: (gzip.open(os.path.join(d, f)).read() if f.endswith(".gz") else open(os.path.join(d, f), "rb").read())
            for f in sorted(os.listdir(d)) if f not in skip and f not in SKIP}


def tsv(path):
    with open(path) as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def hexlattice(n, m=None, pitch=18.0):
    m = n if m is None else m
    return np.array([(i + 0.5 * (j % 2), j * np.sqrt(3) / 2) for j in range(m) for i in range(n)]) * pitch


def ij(xy, pitch=18.0):
    jj = np.rint(xy[:, 1] / (pitch * np.sqrt(3) / 2)).astype(int)
    ii = np.rint(xy[:, 0] / pitch - 0.5 * (jj % 2)).astype(int)
    return ii, jj


# ======================================================================== the selftest field (carto-ops _selftest)

def base_field():
    """Two big programs A | B, a 2-wide ribbon of C (2) at the interface, a 2-wide ribbon of A2 (3, a sibling of A)
    inside A, speckle of 4-7 elsewhere; betas with sparse gene blocks per program, A2 = A plus noise."""
    rng = np.random.default_rng(1)
    n = 120
    xy = hexlattice(n)
    N = len(xy)
    lab = np.where(xy[:, 0] < 60 * 18, 0, 1)
    ribbon = (xy[:, 0] >= 59 * 18) & (xy[:, 0] < 61 * 18)
    lab[ribbon] = 2
    sib = (xy[:, 0] >= 20 * 18) & (xy[:, 0] < 22 * 18) & (xy[:, 1] > 10 * 18)
    lab[sib] = 3
    spk = rng.random(N) < 0.02
    lab[spk] = rng.integers(4, 8, spk.sum())
    F = 8
    P = np.full((N, F), 0.03, np.float32)
    P[np.arange(N), lab] = 0.79
    tree, nbr, pitch = lattice(xy)
    lab10 = D.smooth_majority(lab, nbr, 10, nlab=F)
    dom, n_dom = D.connected_domains(lab10, xy, tree, 200, 1.6, pitch)
    coarse_lab = np.array([np.bincount(lab10[dom == d]).argmax() for d in range(n_dom)])
    B = 0.02 * rng.random((320, F))
    for f in range(F):
        B[f * 40:(f + 1) * 40, f] += rng.random(40)
    B[:, 3] = B[:, 0] + 0.1 * rng.random(320)
    B /= np.linalg.norm(B, axis=0, keepdims=True)
    cos = B.T @ B
    ii, jj = ij(xy)
    return dict(xy=xy, P=P, F=F, N=N, n=n, lab=lab, ribbon=ribbon, spk=spk, rng=rng, tree=tree, nbr=nbr, pitch=pitch,
                dom=dom, n_dom=n_dom, coarse_lab=coarse_lab, cos=cos, ii=ii, jj=jj)


def full_field():
    """base_field plus the mixture ribbon (4), the compact sub-floor block (5), the at-floor block (6) and the zone (7)."""
    t = base_field()
    xy, P = t["xy"], t["P"]
    mix = (xy[:, 0] >= 61 * 18) & (xy[:, 1] >= 100 * 18 * np.sqrt(3) / 2) & (xy[:, 1] < 101 * 18 * np.sqrt(3) / 2)
    P[mix] = 0.02
    P[mix, 1] = 0.45
    P[mix, 4] = 0.40
    blk = (xy[:, 0] >= 30 * 18) & (xy[:, 0] < 42 * 18) & (xy[:, 1] >= 30 * 18 * np.sqrt(3) / 2) & (
        xy[:, 1] < 42 * 18 * np.sqrt(3) / 2)
    P[blk] = 0.02
    P[blk, 5] = 0.8
    big = (xy[:, 0] >= 80 * 18) & (xy[:, 0] < 95 * 18) & (xy[:, 1] >= 30 * 18 * np.sqrt(3) / 2) & (
        xy[:, 1] < 45 * 18 * np.sqrt(3) / 2)
    P[big] = 0.02
    P[big, 6] = 0.8
    bnd = (xy[:, 0] >= 57 * 18) & (xy[:, 0] < 63 * 18) & (xy[:, 1] >= 60 * 18 * np.sqrt(3) / 2) & (
        xy[:, 1] < 100 * 18 * np.sqrt(3) / 2)
    P[:, 7] = 0.0005
    P[bnd] = 0.02
    P[bnd, 7] = 0.2
    t.update(mix=mix, blk=blk, big=big, bnd=bnd)
    return t


def with_two_more(t):
    """P8: two extra programs (8, 9) at 0.0005 everywhere; cos8 extended with identity."""
    P, F = t["P"], t["F"]
    P8 = np.hstack([P, np.full((len(P), 2), 0.0005, P.dtype)])
    cos8 = np.zeros((F + 2, F + 2))
    cos8[:F, :F] = t["cos"]
    cos8[F, F] = cos8[F + 1, F + 1] = 1.0
    return P8, cos8


@pytest.fixture(scope="module")
def sf():
    return full_field()


def S(t, P=None, cos=None, **k):
    return score(t["xy"], t["P"] if P is None else P, t["dom"], t["coarse_lab"], t["nbr"], t["tree"], t["pitch"], 200,
                 t["cos"] if cos is None else cos, **k)


def test_interface_ribbon_admitted_sibling_fails_c4():
    t = base_field()
    units, comp, band = S(t)
    adm = {u["program_col"]: u for u in units if u["admitted"]}
    assert 2 in adm and adm[2]["C3"], [u for u in units if u["program_col"] == 2]
    cos = t["cos"]
    assert max(cos[0, 1], cos[0, 2], cos[1, 2]) < 0.3 and cos[0, 3] >= 0.9
    assert 3 not in adm and any(u["program_col"] == 3 and not u["C4"] for u in units), "sibling ribbon A2 fails C4"
    assert not any(L >= 4 for L in adm), "speckle admitted"


def test_mixture_ribbon_admitted(sf):
    """A 1-wide mixture ribbon of program 4 (0.40 beside B's 0.45, so B stays the argmax) is a membership unit."""
    assert (np.argmax(sf["P"][sf["mix"]], 1) == 1).all()
    units, comp, _ = S(sf, P=base_mix(sf))
    adm = {u["program_col"]: u for u in units if u["admitted"]}
    assert 4 in adm and adm[4]["C3"] and 2 in adm, sorted(adm)
    assert not any(L in (0, 1) for L in adm), "own-domain programs must not form units"
    assert len(set(comp[comp >= 0])) == len(adm), "units partition their hexagons"
    assert all(u["pieces"] == 1 for u in adm.values()), {k: u["pieces"] for k, u in adm.items()}
    assert adm[4]["kind"] == "thin" and adm[4]["width"] <= 1.5, adm[4]


def base_mix(sf):
    """sf's P with the compact, at-floor and zone bodies taken out (the field of the mixture-ribbon check)."""
    t = base_field()
    P = t["P"].copy()
    P[sf["mix"]] = 0.02
    P[sf["mix"], 1] = 0.45
    P[sf["mix"], 4] = 0.40
    return P


def test_compact_zone_and_at_floor_block(sf):
    units, _, _ = S(sf)
    adm = {u["program_col"]: u for u in units if u["admitted"]}
    assert 5 in adm and adm[5]["kind"] == "compact" and adm[5]["width"] > PUP["c3_width"], adm.get(5)
    assert 6 not in adm and any(u["program_col"] == 6 and not u["C3"] and u["size"] >= 200 for u in units)
    assert 7 in adm and adm[7]["kind"] == "zone" and adm[7]["zpass"] and adm[7]["size_pre"] >= 200, adm.get(7)
    assert not any(u["program_col"] == 7 and not u["zpass"] and u["admitted"] for u in units), "main pass admits no zone"


def test_zone_subfloor_minority_strip(sf):
    """A 3 x 30 strip of program 8 at 0.11 inside A: missed by the Amendment 1-16 rule, admitted with zone_subfloor."""
    P8, cos8 = with_two_more(sf)
    ii, jj = sf["ii"], sf["jj"]
    strip = (ii >= 45) & (ii < 48) & (jj >= 80) & (jj < 110)
    assert strip.sum() == 90
    P8[strip, 8] = 0.11
    off = [u for u in S(sf, P8, cos8)[0] if u["program_col"] == 8 and u["admitted"]]
    on_all = S(sf, P8, cos8, zone_subfloor=True)[0]
    on = [u for u in on_all if u["program_col"] == 8 and u["admitted"]]
    assert not off, off
    assert len(on) == 1 and on[0]["zpass"] and on[0]["size"] == 90 and on[0]["kind"] in ("thin", "compact", "interface")
    assert any(u["program_col"] == 7 and u["kind"] == "zone" and u["admitted"] for u in on_all)


def test_shifted_candidates_measured_on_true_field(sf):
    """Candidates from a field shifted by 30 rows and columns: C1 is measured on the true field, so little passes."""
    sh = np.roll(np.arange(sf["N"]), 30 * sf["n"] + 30)
    obs = sum(u["size"] for u in S(sf)[0] if u["admitted"])
    units_n, _, _ = S(sf, Pcand=sf["P"][sh])
    assert sum(u["size"] for u in units_n if u["admitted"]) < 0.2 * obs


def test_no_coarse_domain_runs(sf):
    none = -np.ones(sf["N"], int)
    for lab in (np.zeros(0, int), np.array([])):           # an empty layer arrives as a float array
        u = score(sf["xy"], sf["P"], none, lab, sf["nbr"], sf["tree"], sf["pitch"], 200, sf["cos"])[0]
        assert isinstance(u, list) and all(x["flank_src"] == "" for x in u) and all(x["attach"] < 0 for x in u)
    ue = score(sf["xy"], sf["P"], sf["dom"], np.array([-1, -1]), sf["nbr"], sf["tree"], sf["pitch"], 200, sf["cos"])[0]
    assert any(u["flank_src"] == "domain-unlabelled" and u["flank_cols"] == [] for u in ue)
    assert not any(u["flank_src"] == "domain" for u in ue), "a -1 label tests nothing"


def test_one_structure_one_unit(sf):
    """Twins (Amendments 19-21): a zone-pass body sharing a hexagon with an admitted main-pass unit of its program is
    that unit's twin; a rejected core keeps its body's unit; a scrambled core cannot claim a twin; a twin whose partner
    lost the ownership step is retried on the free hexagons."""
    P8, cos8 = with_two_more(sf)
    ii, jj = sf["ii"], sf["jj"]
    # (a) a 3 x 10 core at 0.30 inside a 7 x 16 halo at 0.11: one unit, the core; the halo is its twin
    P9 = P8.copy()
    halo = (ii >= 45) & (ii < 52) & (jj >= 50) & (jj < 66)
    core = (ii >= 47) & (ii < 50) & (jj >= 53) & (jj < 63)
    P9[halo, 8] = 0.11
    P9[core, 8] = 0.30
    assert halo.sum() == 112 and core.sum() == 30
    u9 = [u for u in S(sf, P9, cos8, zone_subfloor=True)[0]
          if u["program_col"] == 8 and abs(u["cy"] - sf["xy"][halo, 1].mean()) < 200]
    assert sum(u["admitted"] for u in u9) == 1
    assert any(u["admitted"] and not u["zpass"] and u["size"] == 30 for u in u9) and any(u["twin"] and u["zpass"] for u in u9)
    # (b) a 2-wide minority ribbon of 220 hexagons (at/above the floor): thin at any size
    rib = (ii >= 10) & (ii < 12) & (jj >= 5) & (jj < 115)
    P9[rib, 9] = 0.11
    assert rib.sum() == 220
    u10 = [u for u in S(sf, P9, cos8, zone_subfloor=True)[0] if u["program_col"] == 9]
    assert any(u["admitted"] and u["kind"] == "thin" and u["zpass"] and u["size"] == 220 for u in u10), u10
    # (c) an at-floor boundary halo of kind zone around an admitted core is also a twin
    P10 = P8.copy()
    P10[:, 8] = 0.0001
    zh = (ii >= 57) & (ii < 63) & (jj >= 10) & (jj < 50)
    zc = (ii >= 59) & (ii < 62) & (jj >= 20) & (jj < 30)
    P10[zh, 8] = 0.11
    P10[zc, 8] = 0.30
    assert zh.sum() == 240 and zc.sum() == 30
    u20 = [u for u in S(sf, P10, cos8, zone_subfloor=True)[0] if u["program_col"] == 8]
    assert [(u["zpass"], u["size"]) for u in u20 if u["admitted"]] == [(False, 30)]
    assert any(u["twin"] and u["zpass"] and u["kind"] == "zone" for u in u20)
    # (d) a rejected main-pass core (8 x 8, not thin, not compact, off the boundary) keeps its body's unit
    P11 = P8.copy()
    bb = (ii >= 80) & (ii < 88) & (jj >= 55) & (jj < 76)
    bc = (ii >= 80) & (ii < 88) & (jj >= 60) & (jj < 68)
    P11[bb, 9] = 0.11
    P11[bc, 9] = 0.30
    assert bb.sum() == 168 and bc.sum() == 64
    u21 = [u for u in S(sf, P11, cos8, zone_subfloor=True)[0] if u["program_col"] == 9]
    assert any(not u["zpass"] and not u["C3"] for u in u21)
    assert [(u["zpass"], u["size"]) for u in u21 if u["admitted"]] == [(True, 168)]
    # (e) in a null a scrambled core over a uniform true body fails C1, so it claims no twin
    P12 = P8.copy()
    ub = (ii >= 95) & (ii < 103) & (jj >= 85) & (jj < 106)
    P12[ub, 9] = 0.12
    Pc12 = P12.copy()
    Pc12[(ii >= 97) & (ii < 101) & (jj >= 90) & (jj < 98), 9] = 0.30
    u22 = [u for u in S(sf, P12, cos8, zone_subfloor=True, Pcand=Pc12)[0] if u["program_col"] == 9]
    assert any(u["admitted"] and u["zpass"] for u in u22) and not any(u["twin"] for u in u22)
    # (f) ownership: program 9 (4 x 12 at 0.40) takes the whole core of program 8, which falls under half its body;
    # the 0.11 body of program 8 (its twin) is retried and claims its 64 free hexagons
    P13 = P8.copy()
    h13 = (ii >= 45) & (ii < 52) & (jj >= 50) & (jj < 66)
    c13 = (ii >= 47) & (ii < 50) & (jj >= 53) & (jj < 63)
    b13 = (ii >= 46) & (ii < 50) & (jj >= 52) & (jj < 64)
    P13[h13, 8] = 0.11
    P13[c13, 8] = 0.30
    P13[b13, 9] = 0.40
    assert h13.sum() == 112 and c13.sum() == 30 and b13.sum() == 48
    u23 = [u for u in S(sf, P13, cos8, zone_subfloor=True)[0] if abs(u["cy"] - sf["xy"][h13, 1].mean()) < 200]
    a8 = [u for u in u23 if u["program_col"] == 8 and u["admitted"]]
    assert any(u["program_col"] == 9 and u["admitted"] and not u["zpass"] and u["size"] == 48 for u in u23)
    assert any(u["program_col"] == 8 and not u["zpass"] and u.get("overlap") for u in u23), "the core loses ownership"
    assert len(a8) == 1 and a8[0]["zpass"] and a8[0].get("twin_retried") and a8[0]["size"] == 64, a8


def test_width_graph(sf):
    """A 2-wide ribbon on a lattice with near-duplicate centres stays thin on its own 1.6 p graph; a clean 1-wide
    ribbon scores exactly 1."""
    rj = np.random.default_rng(3)
    base = hexlattice(20, 60)
    dup = rj.random(len(base)) < 0.4
    ang = rj.random(dup.sum()) * 2 * np.pi
    xj = np.r_[base, base[dup] + 7.2 * np.c_[np.cos(ang), np.sin(ang)]]
    bi = np.r_[np.arange(len(base)), np.where(dup)[0]]
    tj, _, pj = lattice(xj)
    rib = np.where(np.isin(bi % 20, (9, 10)))[0]
    assert geodesic_width(rib, pair_graph(tj, pj), -np.ones(len(xj), int), xj, pj) <= 3.0
    w1 = geodesic_width(np.where(sf["mix"])[0], pair_graph(sf["tree"], sf["pitch"]), -np.ones(sf["N"], int), sf["xy"],
                        sf["pitch"])
    assert w1 == 1.0


def cands_run(t, tmp_path, name, P=None, **kw):
    d = tmp_path / name
    P = t["P"] if P is None else P
    s = run_arrays(t["xy"], P, np.arange(t["F"]), t["dom"], t["coarse_lab"], t["cos"], 200, d, **kw)
    return open(d / "candidates.tsv").read(), s


def test_min_area_and_ladder(tmp_path):
    """Amendment 14: the candidate minimum as an area (rounded up); the zone pass runs at every C1 rung (Amendment 15)."""
    t = full_field()
    ii, jj = t["ii"], t["jj"]
    sm = (ii >= 100) & (ii < 104) & (jj >= 10) & (jj < 14)
    assert sm.sum() == 16
    t["P"][sm] = 0.02
    t["P"][sm, 5] = 0.8
    hexarea = (3 ** 0.5 / 2) * t["pitch"] ** 2
    c_def, s_def = cands_run(t, tmp_path, "def", sections=None)
    c_20, s_20 = cands_run(t, tmp_path, "a20", sections=None, min_area_um2=20 * hexarea)
    c_16, s_16 = cands_run(t, tmp_path, "a16", sections=None, min_area_um2=16 * hexarea)
    _, s_15 = cands_run(t, tmp_path, "a15", sections=None, min_area_um2=15.3 * hexarea)
    c_def2, _ = cands_run(t, tmp_path, "def2", sections=None)
    assert (s_def["min_size"], s_20["min_size"], s_16["min_size"], s_15["min_size"]) == (20, 20, 16, 16)
    assert c_20 == c_def and c_def2 == c_def
    rows16 = [r.split("\t") for r in c_16.splitlines()[1:]]
    assert any(r[0] == "5" and r[2] == "16" for r in rows16)
    assert not any(r[0] == "5" and r[2] == "16" for r in (r.split("\t") for r in c_def.splitlines()[1:]))
    bk = s_def["sensitivity_c1_abs_admitted_hex_by_kind"]
    assert bk["abs0.15"]["zone"] == 240 and bk["abs0.10"]["zone"] == 240 and bk["abs0.05"]["zone"] == 240, bk
    assert s_def["zone_pass"] is True and s_def["units_per_um"] == 1.0 and s_def["c1_abs"] == 0.15
    assert s_def["zone_subfloor"] is True and s_def["admitted_by_pass"]["zone"][1] >= 240
    assert "shift_units" not in s_def and s_def["molecules"] == thin.NM
    # a dataset in half-micrometre units: the same candidates (program, size, extent_um, kind), pitch 18 um
    c_u, s_u = cands_run(dict(t, xy=t["xy"] * 2.0), tmp_path, "u2", sections=None, units_per_um=2.0,
                         min_area_um2=20 * hexarea)
    key = lambda txt: [tuple(r.split("\t")[i] for i in (0, 1, 4, 8)) for r in txt.splitlines()[1:]]  # noqa: E731
    assert key(c_u) == key(c_def) and s_u["min_size"] == 20 and abs(s_u["pitch_um"] - 18.0) < 0.05
    assert s_u["pitch_units"] > 35
    # C3 in micrometres: 72 / 252 um are the registered 4 hexagons / 14 pitches on this lattice; real numbers, snapped
    c_c3, s_c3 = cands_run(t, tmp_path, "c3", sections=None, c3_width_um=72.0, c3_extent_um=252.0)
    assert abs(s_c3["c3_width"] - 4) < 1e-9 and abs(s_c3["c3_len"] - 14) < 1e-9 and c_c3 == c_def
    for k, scale in enumerate((17.998 / 18, 18.002 / 18)):
        _, s_sc = cands_run(dict(t, xy=t["xy"] * scale), tmp_path, f"sc{k}", sections=None, c3_width_um=72.0,
                            c3_extent_um=252.0, min_area_um2=20 * hexarea, lattice_um=18)
        assert (s_sc["c3_width"], s_sc["c3_len"], s_sc["min_size"]) == (4.0, 14.0, 20)


def test_null_path_end_to_end(tmp_path):
    """Two draws of each null in half-micrometre units: the shift is drawn in dataset units, C5 / G2 fields written, the
    zone survives both nulls, twins are not C3 failures."""
    t = full_field()
    s_n = run_arrays(t["xy"] * 2.0, t["P"], np.arange(t["F"]), t["dom"], t["coarse_lab"], t["cos"], 200, tmp_path / "n",
                     n_null=2, seed=0, units_per_um=2.0)
    nb_rows = [r.split("\t") for r in open(tmp_path / "n" / "null_by_program.tsv").read().splitlines()[1:]]
    cand = tsv(tmp_path / "n" / "candidates.tsv")
    assert s_n["rejected_by"]["C3"] == sum(r["C3"] == "0" and r["twin"] == "0" for r in cand)
    assert s_n["twins"][0] == sum(r["twin"] == "1" for r in cand)
    assert s_n["shift_units"] == [2000.0, 6000.0] and s_n["shift_um"] == [1000.0, 3000.0]
    assert "G2_retained" in s_n and "G2b_retained" in s_n and "c5_at_20pct" in s_n
    hi = s_n["shift_hi_um"][0]
    assert 1100.0 > hi > 900.0 and hi / 3 <= s_n["shift_draw_um"][0] <= s_n["shift_draw_um"][1] <= hi
    assert any(r[0] == "7" and r[2] == "zone" and r[9] == "0" for r in nb_rows), nb_rows
    for f in ("null_summary.tsv", "null_stratified_permutation_1_candidates.tsv", "null_shift_1_candidates.tsv",
              "thin.provenance.json"):
        assert (tmp_path / "n" / f).exists(), f


def test_refusals(tmp_path):
    t = full_field()
    args = (t["xy"], t["P"], np.arange(t["F"]), t["dom"])
    for k, bad in enumerate((np.zeros((t["n_dom"], t["F"])), np.array([0.0, np.nan]), np.array([0, t["F"]]))):
        with pytest.raises(ValueError):
            run_arrays(*args, bad, t["cos"], 200, tmp_path / f"b{k}", sections=None)
    with pytest.raises(thin.ThinError):
        run_arrays(*args, t["coarse_lab"], t["cos"], 200, tmp_path / "lu", sections=None, lattice_um=36)
    s = run_arrays(t["xy"], t["P"], np.arange(t["F"]), -np.ones(t["N"], int), np.zeros(0), t["cos"], 200, tmp_path / "nz",
                   sections=None, zone_pass=False)
    assert s["zone_subfloor"] is False and s["admitted"] > 0
    assert s["admitted_flankless"] == s["admitted_by_flank_source"]["none"]


def test_sections_and_fragment_pool(tmp_path):
    """Amendment 22: one section auto-detected reproduces sections=None; two halves 2 mm apart are two sections; a C
    ribbon chopped by glass lines into pieces under the unit minimum comes back as a proposed fragment pool."""
    t = full_field()
    xy, N = t["xy"], t["N"]
    gap, mm2 = PUP["sections"]["hexagon_gap_um"], PUP["sections"]["hexagon_min_mm2"]
    assert hexagon_sections(xy, 18.0, gap_um=gap, min_mm2=mm2).max() == 0
    s2 = hexagon_sections(xy + np.c_[np.where(xy[:, 0] < 60 * 18, 0.0, 2000.0), np.zeros(N)], 18.0, gap_um=gap,
                          min_mm2=mm2)
    assert s2.max() == 1 and len(np.unique(s2[xy[:, 0] < 59 * 18])) == 1 and len(np.unique(s2[xy[:, 0] >= 61 * 18])) == 1
    outs = []
    for k, secs in enumerate(("auto", None)):
        run_arrays(xy, t["P"], np.arange(t["F"]), t["dom"], t["coarse_lab"], t["cos"], 200, tmp_path / f"s{k}",
                   sections=secs)
        outs.append((tmp_path / f"s{k}" / "thin_units.tsv").read_text() + (tmp_path / f"s{k}" / "candidates.tsv").read_text())
    assert outs[0] == outs[1]
    rng = t["rng"]
    chop = (xy[:, 1] % 126.0) < 90.0
    labf = np.where(xy[:, 0] < 60 * 18, 0, 1)
    labf[t["ribbon"] & (xy[:, 1] >= 60 * 18 * np.sqrt(3) / 2)] = 2
    labf[t["spk"]] = rng.integers(4, 8, t["spk"].sum())
    Pf = np.full((N, t["F"]), 0.03, np.float32)
    Pf[np.arange(N), labf] = 0.79
    s_f = run_arrays(xy[chop], Pf[chop], np.arange(t["F"]), t["dom"][chop], t["coarse_lab"], t["cos"], 200,
                     tmp_path / "f", n_null=2, seed=0)
    pools = {int(r["program"]): r for r in tsv(tmp_path / "f" / "fragment_pools.tsv")}
    units_f = tsv(tmp_path / "f" / "thin_units.tsv")
    assert s_f["n_sections"] == 1 and not any(r["program"] == "2" for r in units_f)
    assert 2 in pools and pools[2]["admitted"] == "1" and int(pools[2]["fragments"]) >= 6, pools.get(2)
    assert not any(pools[L]["admitted"] == "1" for L in pools if L >= 5), "speckle is never a pool"
    fa = gzip.open(tmp_path / "f" / "fragment_assignments.tsv.gz", "rt").read().splitlines()
    assert fa[0] == "x\ty\tpool\tsection" and all(r.split("\t")[2] == "P2" for r in fa[1:]) and len(fa) > 1


def test_null_strata_per_section(tmp_path, monkeypatch):
    """The stratified permutation moves a hexagon's posterior only within its (large-domain membership, section)
    stratum; the shift null translates each section inside itself (off-tissue hexagons carry no membership)."""
    t = base_field()
    xy, N = t["xy"], t["N"]
    two = xy + np.c_[np.where(xy[:, 0] < 60 * 18, 0.0, 2000.0), np.zeros(N)]
    sec = (xy[:, 0] >= 60 * 18).astype(int)
    P = t["P"] + (np.arange(N, dtype=np.float32) * 1e-7)[:, None]      # unique rows: a candidate field row names its source
    calls = []
    real = thin.score

    def spy(*a, **k):
        if k.get("Pcand") is not None:
            calls.append(np.array(k["Pcand"]))
        return real(*a, **k)
    monkeypatch.setattr(thin, "score", spy)
    run_arrays(two, P, np.arange(t["F"]), t["dom"], t["coarse_lab"], t["cos"], 200, tmp_path / "st", n_null=2, seed=3,
               sections=sec)
    assert len(calls) == 4                                                # 2 permutation draws + 2 shift draws
    key = {P[i].tobytes(): i for i in range(N)}
    for c, Pc in enumerate(calls):
        on = Pc.any(1)
        src = np.array([key[r.tobytes()] for r in Pc[on]])
        assert (sec[src] == sec[on]).all(), "a draw crossed a section"
        if c < 2:
            assert on.all() and (t["dom"][src] == t["dom"]).all(), "a permutation crossed a large-domain stratum"
            assert (src != np.arange(N)).any()


# ======================================================================== the fit-prep route (test_thin_tier.py)

def toy():
    """The file-level tests' field: A | B, the C ribbon (2), the A2 sibling (3), speckle, a compact block (5), a zone (7)."""
    rng = np.random.default_rng(1)
    xy = hexlattice(120)
    N = len(xy)
    lab = np.where(xy[:, 0] < 60 * 18, 0, 1)
    rib = (xy[:, 0] >= 59 * 18) & (xy[:, 0] < 61 * 18)
    lab[rib] = 2
    lab[(xy[:, 0] >= 20 * 18) & (xy[:, 0] < 22 * 18) & (xy[:, 1] > 10 * 18)] = 3
    spk = rng.random(N) < 0.02
    lab[spk] = rng.integers(4, 8, spk.sum())
    F = 8
    P = np.full((N, F), 0.03, np.float32)
    P[np.arange(N), lab] = 0.79
    blk = (xy[:, 0] >= 30 * 18) & (xy[:, 0] < 42 * 18) & (xy[:, 1] >= 30 * 18 * np.sqrt(3) / 2) & (
        xy[:, 1] < 42 * 18 * np.sqrt(3) / 2)
    P[blk] = 0.02
    P[blk, 5] = 0.8
    bnd = (xy[:, 0] >= 57 * 18) & (xy[:, 0] < 63 * 18) & (xy[:, 1] >= 60 * 18 * np.sqrt(3) / 2) & (
        xy[:, 1] < 100 * 18 * np.sqrt(3) / 2)
    P[:, 7] = 0.0005
    P[bnd] = 0.02
    P[bnd, 7] = 0.2
    P /= P.sum(1, keepdims=True)
    tree, nbr, pitch = lattice(xy)
    lab10 = D.smooth_majority(lab, nbr, 10, nlab=F)
    dom, n_dom = D.connected_domains(lab10, xy, tree, 200, 1.6, pitch)
    B = 0.02 * rng.random((320, F))
    for f in range(F):
        B[f * 40:(f + 1) * 40, f] += rng.random(40)
    B[:, 3] = B[:, 0] + 0.1 * rng.random(320)
    return dict(xy=xy, P=P, F=F, dom=dom, lab10=lab10, B=B, rib=rib)


@pytest.fixture(scope="module")
def tt():
    return toy()


def cl_toy(t):
    return np.array([np.bincount(t["lab10"][t["dom"] == d]).argmax() for d in range(int(t["dom"].max()) + 1)])


def cos_toy(t):
    B = t["B"] / np.linalg.norm(t["B"], axis=0, keepdims=True)
    return B.T @ B


MODEL = "t18-f8"


def write_fixture(root, t, scale=1.0, hex_file=True):
    """A fit-prep directory (hex.txt, <model>.results.tsv, <model>.model.tsv), a kit (kit_report.txt, domain_map.npz)
    and peel files. The results carry 12 near-duplicate rows (the pitch / 3 dedup) and 40 rows absent from the kit map;
    hex.txt carries 30 rows the results dropped. scale: raw coordinate units per toy unit."""
    xy, P, F = t["xy"] * scale, t["P"], t["F"]
    rng = np.random.default_rng(7)
    N = len(xy)
    dec = 2 + max(0, int(round(-np.log10(scale))))
    dup = rng.choice(N, 12, replace=False)
    xr = np.r_[xy, xy[dup] + 2.0 * scale]
    Pr = np.r_[P, P[dup]]
    order = np.argsort(np.r_[np.arange(N), dup + 0.5], kind="stable")
    xr, Pr = xr[order], Pr[order]
    src = np.r_[np.arange(N), dup][order]
    prep, kit, peel = root / "prep", root / "kit", root / "peel"
    for d in (prep, kit, peel):
        d.mkdir(parents=True)
    with open(prep / f"{MODEL}.results.tsv", "w") as fh:
        fh.write("#random_key\tx\ty\t" + "\t".join(str(f) for f in range(F)) + "\n")
        for i, ((x, y), p) in enumerate(zip(xr, Pr)):
            fh.write(f"k{i}\t{x:.{dec}f}\t{y:.{dec}f}\t" + "\t".join(f"{v:.5f}" for v in p) + "\n")
    with open(prep / f"{MODEL}.model.tsv", "w") as fh:
        fh.write("Feature\t" + "\t".join(str(f) for f in range(F)) + "\n")
        for g, b in enumerate(t["B"]):
            fh.write(f"g{g}\t" + "\t".join(f"{v:.6f}" for v in b) + "\n")
    off = rng.choice(np.setdiff1d(np.arange(N), dup), 40, replace=False)
    keep = ~np.isin(src, off)
    np.savez(kit / "domain_map.npz", x=np.round(xr[keep, 0], dec), y=np.round(xr[keep, 1], dec), dom=t["dom"][src[keep]])
    (kit / "kit_report.txt").write_text(f"floor\t200\nlattice_um\t18\nn_hex\t{int(keep.sum())}\n")
    bed = np.where(t["lab10"] == 0, 0, np.where(t["lab10"] == 1, 1, -1))
    np.savez(peel / "peel_toy_rows.npz", x=xy[:, 0].astype(np.float32), y=xy[:, 1].astype(np.float32), bed=bed)
    (peel / "peel_toy_beds.tsv").write_text("bed\tstable\tn_hex\n0\t1\t%d\n1\t1\t%d\n2\t0\t5\n"
                                            % ((bed == 0).sum(), (bed == 1).sum()))
    mol = rng.integers(5, 60, len(xr))
    extra = set(rng.choice(len(xr), 30, replace=False).tolist())
    if hex_file:
        with open(prep / "hex.txt", "w") as fh:        # co-ordered with the results, plus rows the results dropped
            for i, (x, y) in enumerate(np.round(xr, dec)):
                if i in extra:
                    fh.write(f"d{i}\t{x + 18.0 * scale:.{dec}f}\t{y:.{dec}f}\t1\t1\t0 1\n")
                fh.write(f"k{i}\t{x:.{dec}f}\t{y:.{dec}f}\t1\t{mol[i]}\t0 {mol[i]}\n")
    return dict(prep=prep, kit=kit, peel_rows=peel / "peel_toy_rows.npz", peel_beds=peel / "peel_toy_beds.tsv",
                results=prep / f"{MODEL}.results.tsv", model=prep / f"{MODEL}.model.tsv", hex=prep / "hex.txt", mol=mol,
                n_rows=len(xr))


def split4(d, units_per_um):
    """The four quadrants (split at the median) moved 3 mm apart."""
    c = np.median(d["xy"], 0)
    off = 3000.0 * units_per_um
    d["xy"] = d["xy"] + np.c_[np.where(d["xy"][:, 0] > c[0], off, 0.0), np.where(d["xy"][:, 1] > c[1], off, 0.0)]
    return d


def test_results_entry(tmp_path, tt):
    t = tt
    fx = write_fixture(tmp_path / "fit", t)
    d = results_inputs(fx["prep"], MODEL, fx["kit"], params=PUP)
    assert d["dropped"] == 40 and len(d["xy"]) == len(t["xy"]) - 40
    key = {(round(x, 2), round(y, 2)): i for i, (x, y) in enumerate(np.round(t["xy"], 2))}
    src = np.array([key[(round(x, 2), round(y, 2))] for x, y in d["xy"]])
    assert (d["coarse_dom"] == t["dom"][src]).all(), "kit join"
    assert d["P"].dtype == np.float32 and np.allclose(d["P"], t["P"][src], atol=1e-5)
    rows = [ln.split("\t") for ln in open(fx["results"]).read().splitlines()[1:]]
    first = {(float(r[1]), float(r[2])): i for i, r in reversed(list(enumerate(rows)))}
    assert (d["mol"] == fx["mol"][[first[(x, y)] for x, y in d["xy"]]]).all(), "hex.txt molecules follow the results rows"
    assert d["label_rule"] == "mean-posterior" and len(d["coarse_lab"]) == int(d["coarse_dom"].max()) + 1
    assert d["mol_source"] == str(fx["hex"])
    d_nf = results_inputs(fx["prep"], MODEL, fx["kit"], kit_filter=False, params=PUP)
    assert len(d_nf["xy"]) == len(t["xy"]) and (d_nf["coarse_dom"] == -1).sum() == (d["coarse_dom"] == -1).sum() + 40
    bad = tmp_path / "bad.txt"
    bad.write_text("".join(reversed(open(fx["hex"]).readlines())))
    with pytest.raises(thin.ThinError):
        thin.hex_molecules(bad, d_nf["xy"])
    # the run equals run_arrays on the same arrays
    s1 = run_results(d, tmp_path / "r1", 18, n_null=1)
    run_arrays(d["xy"], d["P"], d["factor_ids"], d["coarse_dom"], d["coarse_lab"], thin.read_model_cos(fx["model"], 8),
               200, tmp_path / "r2", None, 1, 0, "", coarse_label_rule="mean-posterior", lattice_um=18.0,
               min_area_um2=PHYS_MIN_AREA_UM2, c3_width_um=72.0, c3_extent_um=252.0, molecules=d["mol"])
    f1, f2 = files(tmp_path / "r1", ("summary.json",)), files(tmp_path / "r2", ("summary.json",))
    assert set(f1) == set(f2) and all(f1[k] == f2[k] for k in f2), [k for k in f2 if f1.get(k) != f2[k]]
    assert s1["dataset"] == "" and s1["kit_floor"] == 200 and s1["dropped_results_rows"] == 40 and s1["admitted"] > 0
    assert s1["gates"] and all(g["module"] in ("thin_tier", "sections") for g in s1["gates"])
    prov = json.loads((tmp_path / "r1" / "thin.provenance.json").read_text())
    assert prov["inputs"]["model"].endswith(f"{MODEL}.model.tsv") and prov["params"]["gates"]
    with pytest.raises(ValueError):
        run_results(d, tmp_path / "r3", 12, n_null=0)
    # peel beds as the coarse map: peel-majority labels and coarse families
    dp = results_inputs(fx["prep"], MODEL, fx["kit"], fx["peel_rows"], fx["peel_beds"], sections=None, params=PUP)
    sp = run_results(dp, tmp_path / "pe", 18, n_null=0, dataset="toy")
    assert sp["coarse_label_rule"] == "peel-majority" and sp["dataset"] == "toy"
    assert "coarse_family_domains_without_bed" in sp and (tmp_path / "pe" / "coarse_family.tsv.gz").exists()
    # sections: 'auto' == None == a file of zeros on one section
    np.savetxt(tmp_path / "zeros.txt", np.zeros(fx["n_rows"], int), fmt="%d")
    outs, summ = [], []
    for k, sec in enumerate(("auto", "none", str(tmp_path / "zeros.txt"))):
        dk = results_inputs(fx["prep"], MODEL, fx["kit"], sections=thin.read_sections(sec), params=PUP)
        s = run_results(dk, tmp_path / f"s{k}", 18, n_null=1)
        outs.append(files(tmp_path / f"s{k}", ("summary.json",)))
        summ.append({k2: v for k2, v in s.items() if k2 != "gates"})
    assert outs[0] == outs[1] == outs[2] and summ[0] == summ[1] == summ[2]
    s4 = run_results(split4(results_inputs(fx["prep"], MODEL, fx["kit"], params=PUP), 1.0), tmp_path / "sp", 18, n_null=0)
    assert s4["n_sections"] == 4, s4["n_sections"]


def test_no_hex_file_not_measured(tmp_path, tt):
    fx = write_fixture(tmp_path / "fit", tt, hex_file=False)
    d = results_inputs(fx["prep"], MODEL, fx["kit"], sections=None, params=PUP)
    assert d["mol"] is None and d["mol_source"] == thin.NM
    s = run_results(d, tmp_path / "o", 18, n_null=0)
    assert s["molecules"] == thin.NM and s["inputs"]["molecules"] == thin.NM
    ue = tsv(tmp_path / "o" / "thin_units_extra.tsv")
    assert ue and all(r["body_molecules"] == thin.NM and r["enrichment_mol"] == thin.NM and r["sparse_core"] == thin.NM
                      for r in ue)


def test_remainder(tmp_path, tt):
    """Amendment 23 item 2: (a) a zone-pass ribbon in a small section is admitted only against the rest of the section;
    (b) one block over 29 % of a section forms a candidate only with the switch; six separate ribbons never do."""
    n = 42
    xy = hexlattice(n)
    N = len(xy)
    ii, _ = ij(xy)
    F = 8
    cos = np.eye(F)
    dom = -np.ones(N, int)
    cl = np.zeros(0, int)
    P = np.full((N, F), 0.03, np.float32)
    P[:, 0] = 0.79
    P[:, 6] = 0.0005
    P[(ii >= 20) & (ii < 22), 6] = 0.12
    a = (xy, P, np.arange(F), dom, cl, cos, 200)
    s_def = run_arrays(*a, tmp_path / "rd")
    run_arrays(*a, tmp_path / "ro", enrichment_remainder=False)
    s_on = run_arrays(*a, tmp_path / "rn", enrichment_remainder=True)
    assert files(tmp_path / "rd") == files(tmp_path / "ro"), "enrichment_remainder=False is the default byte for byte"
    c_def = [r for r in tsv(tmp_path / "rd" / "candidates.tsv") if r["program"] == "6"]
    c_on = [r for r in tsv(tmp_path / "rn" / "candidates.tsv") if r["program"] == "6"]
    assert len(c_def) == 1 and c_def[0]["pass"] == "zone" and c_def[0]["C1"] == "0" and 15 < float(c_def[0]["enrichment"]) < 50
    assert len(c_on) == 1 and c_on[0]["admitted"] == "1" and c_on[0]["kind"] == "thin" and float(c_on[0]["enrichment"]) > 200
    assert "enrichment_reference" not in s_def and s_on["enrichment_reference"] == "section-remainder"
    assert s_on["admitted"] == s_def["admitted"] + 1
    P2 = np.full((N, F), 0.03, np.float32)
    lab = np.where((ii % 7) < 2, 6, 0)
    P2[np.arange(N), lab] = 0.79
    for sw in (False, True):
        run_arrays(xy, P2, np.arange(F), dom, cl, cos, 200, tmp_path / f"cap{int(sw)}", enrichment_remainder=sw)
        assert not [r for r in tsv(tmp_path / f"cap{int(sw)}" / "candidates.tsv") if r["program"] == "6"]
    P3 = np.full((N, F), 0.03, np.float32)
    lab3 = np.where(ii < 12, 6, 0)
    P3[np.arange(N), lab3] = 0.79
    for sw in (False, True):
        run_arrays(xy, P3, np.arange(F), dom, cl, cos, 200, tmp_path / f"blk{int(sw)}", enrichment_remainder=sw)
        c6 = [r for r in tsv(tmp_path / f"blk{int(sw)}" / "candidates.tsv") if r["program"] == "6"]
        if not sw:
            assert not c6, "one block over 29 %: capped against the whole section"
        else:
            assert c6 and all(r["C1"] == "1" and float(r["enrichment"]) > 20 for r in c6 if r["pass"] == "main"), c6
    # on the toy (a 1.5 % ribbon in a big section) the remainder barely moves anything
    t = tt
    run_arrays(t["xy"], t["P"], np.arange(8), t["dom"], cl_toy(t), cos_toy(t), 200, tmp_path / "ta")
    run_arrays(t["xy"], t["P"], np.arange(8), t["dom"], cl_toy(t), cos_toy(t), 200, tmp_path / "tb",
               enrichment_remainder=True)
    ua, ub = tsv(tmp_path / "ta" / "thin_units.tsv"), tsv(tmp_path / "tb" / "thin_units.tsv")
    assert [(r["program"], r["size"]) for r in ua] == [(r["program"], r["size"]) for r in ub]
    assert all(float(b["enrichment"]) >= float(a["enrichment"]) for a, b in zip(ua, ub))


def test_report_only(tmp_path, tt):
    """Amendment 23 item 3: molecules change no deciding file; the report columns behave on known fields."""
    t = tt
    xy, P, dom, cl, cos = t["xy"], t["P"], t["dom"], cl_toy(t), cos_toy(t)
    N = len(xy)
    ch = (xy[:, 1] % 126.0) < 90.0          # glass lines: the C ribbon falls into pieces under the unit minimum
    a = (xy[ch], P[ch], np.arange(8), dom[ch], cl, cos, 200)
    run_arrays(*a, tmp_path / "m0", n_null=2)
    run_arrays(*a, tmp_path / "m1", n_null=2, molecules=np.full(int(ch.sum()), 40.0))
    f0, f1 = files(tmp_path / "m0"), files(tmp_path / "m1")
    report = {"thin_units_extra.tsv", "fragment_pools_extra.tsv", "summary.json"}
    assert set(f0) == set(f1) and all(f0[k] == f1[k] for k in set(f0) - report), [k for k in f0 if f0[k] != f1[k]]
    s0, s1 = json.loads(f0["summary.json"]), json.loads(f1["summary.json"])
    assert {k for k in s0 if s0[k] != s1.get(k)} == {"molecules", "gates"}
    assert ({g["key"] for g in s1["gates"]} - {g["key"] for g in s0["gates"]}) == {"sparse_mol"}   # read with molecules
    ue, un = tsv(tmp_path / "m1" / "thin_units_extra.tsv"), tsv(tmp_path / "m1" / "thin_units.tsv")
    assert ue and [r["unit"] for r in ue] == [r["unit"] for r in un]
    assert all(a_["enrichment"] == b_["enrichment"] for a_, b_ in zip(ue, un))

    def near(a_, b_):
        return abs(float(a_) - float(b_)) <= 1e-3 * float(b_) + 0.011
    assert all(near(r["enrichment_mol"], r["enrichment"]) and float(r["mol_per_hex_rel"]) == 1.0 and r["sparse_core"] == "1"
               for r in ue), ue
    pe0, pe1 = tsv(tmp_path / "m0" / "fragment_pools_extra.tsv"), tsv(tmp_path / "m1" / "fragment_pools_extra.tsv")
    p2 = next(r for r in pe1 if r["program"] == "2")
    assert near(p2["enrichment_mol"], p2["enrichment"]) and float(p2["mol_per_hex_rel"]) == 1.0
    assert p2["sparse_core_fragments"] == p2["fragments"]
    assert all(r["enrichment_mol"] == thin.NM and r["molecules"] == thin.NM for r in pe0), "no molecules: not measured"

    def keyed(pe):
        return [(r["program"], r["nn_ratio"], r["nn_p"], r["ring_contrast"], r["rank_hex"]) for r in pe]
    assert keyed(pe0) == keyed(pe1)
    assert float(p2["nn_ratio"]) < 0.6 and float(p2["nn_p"]) < 0.05 and float(p2["ring_contrast"]) > 5, p2
    assert p2["sections_with"] == p2["sections_present"] == "1" and float(p2["largest_section_share"]) == 1.0
    assert p2["rank_hex"] == "1"
    for k in ("rank_hex", "rank_fragments", "rank_enrichment", "rank_ring_contrast"):
        v = [int(r[k]) for r in pe1]
        assert min(v) == 1 and max(v) <= len(pe1), (k, v)
    # a sparse stripe (3 molecules) on every other row of the C ribbon: its sparse core falls apart
    mol = np.full(N, 40.0)
    _, jj = ij(xy)
    mol[t["rib"] & (jj % 2 == 0)] = 3.0
    run_arrays(xy, P, np.arange(8), dom, cl, cos, 200, tmp_path / "sp", molecules=mol)
    c = next(r for r in tsv(tmp_path / "sp" / "thin_units_extra.tsv") if r["program"] == "2")
    assert c["sparse_core"] == "0" and int(c["sparse_core_hex"]) < 20 and float(c["mol_per_hex_rel"]) < 0.7, c
    # two sections: one row per (pool, section); the rows add up to the pools
    two = xy + np.c_[np.where(xy[:, 0] < 60 * 18, 0.0, 2000.0), np.zeros(N)]
    s2 = run_arrays(two[ch], P[ch], np.arange(8), dom[ch], cl, cos, 200, tmp_path / "t2")
    pe, pools = tsv(tmp_path / "t2" / "fragment_pools_extra.tsv"), tsv(tmp_path / "t2" / "fragment_pools.tsv")
    assert s2["n_sections"] == 2 and sum(int(r["hex"]) for r in pe) == sum(int(r["hex"]) for r in pools)
    for r in pe:
        assert int(r["sections_with"]) == len({q["section"] for q in pe if q["program"] == r["program"]})
        assert 1 <= int(r["rank_hex"]) <= sum(q["section"] == r["section"] for q in pe)
    # optional report-only values not given: those columns read 'not measured', nothing else changes
    lean = {k: v for k, v in PUP.items() if k not in thin.OPTIONAL}
    run_arrays(*a, tmp_path / "lean", n_null=2, molecules=np.full(int(ch.sum()), 40.0), params=lean)
    fl = files(tmp_path / "lean")
    assert all(fl[k] == f1[k] for k in set(f1) - report)
    pl = tsv(tmp_path / "lean" / "fragment_pools_extra.tsv")
    assert all(r["ring_contrast"] == thin.NM and r["nn_ratio"] == thin.NM and r["sparse_core_fragments"] == thin.NM
               for r in pl)
    sl = json.loads(fl["summary.json"])
    assert sl["sensitivity_c1_abs_admitted_hex"] == thin.NM and sl["c5_ladder"] == thin.NM


def _xy_rows(path):
    rows = [ln.split("\t") for ln in gzip.open(path, "rt").read().splitlines()[1:]]
    return np.array([[float(r[0]), float(r[1])] for r in rows]).reshape(-1, 2), [r[2:] for r in rows]


def test_small_units(tmp_path, tt):
    """The same slide in units 10^4 times smaller: the kit join, the hex.txt walk and every coordinate writer follow
    the lattice."""
    t = tt
    sc = 1e-4
    fx1, fxs = write_fixture(tmp_path / "f1", t), write_fixture(tmp_path / "fs", t, scale=sc)
    d1 = results_inputs(fx1["prep"], MODEL, fx1["kit"], params=PUP)
    ds = results_inputs(fxs["prep"], MODEL, fxs["kit"], params=PUP)
    assert len(ds["xy"]) == len(d1["xy"]) and ds["dropped"] == d1["dropped"] == 40
    assert (ds["coarse_dom"] == d1["coarse_dom"]).all()
    assert (ds["mol"] == d1["mol"]).all()
    for d, s_ in ((d1, 1.0), (ds, sc)):        # a coarse family: the compact block (program 5) as a domain of one bed
        u = d["xy"] / s_
        blk = (u[:, 0] >= 30 * 18) & (u[:, 0] < 42 * 18) & (u[:, 1] >= 30 * 18 * np.sqrt(3) / 2) & (
            u[:, 1] < 42 * 18 * np.sqrt(3) / 2)
        d.update(hb=np.zeros(len(u), np.int64), coarse_dom=np.where(blk, 0, -1), coarse_lab=np.array([5]),
                 label_rule="peel-majority")
    run_results(d1, tmp_path / "o1", 18, units_per_um=1.0, n_null=0)
    run_results(ds, tmp_path / "os", 18, units_per_um=sc, n_null=0)
    assert (tmp_path / "o1" / "thin_units.tsv").read_text() == (tmp_path / "os" / "thin_units.tsv").read_text()
    for f in ("thin_assignments.tsv.gz", "coarse_family.tsv.gz"):
        a, ra = _xy_rows(tmp_path / "o1" / f)
        b, rb = _xy_rows(tmp_path / "os" / f)
        assert len(a) > 0 and len(a) == len(b) and ra == rb, f
        assert np.abs(b / sc - a).max() <= 0.2, f
        assert len({tuple(r) for r in b}) == len(b), f"{f}: coordinates collapsed"


def test_noncontiguous_sections(tmp_path, tt):
    """Section ids a filter left non-contiguous ({3, 7}) run as {0, 1} and keep their own ids in the outputs."""
    t = tt
    right = t["xy"][:, 0] >= 60 * 18
    outs = {}
    for name, ids in (("c", (0, 1)), ("n", (3, 7))):
        outs[name] = run_arrays(t["xy"], t["P"], np.arange(t["F"]), t["dom"], cl_toy(t), cos_toy(t), 200,
                                tmp_path / name, None, 1, 0, "", sections=np.where(right, ids[1], ids[0]),
                                lattice_um=18.0, molecules=np.full(len(t["xy"]), 10.0))
    sc_, sn = outs["c"], outs["n"]
    assert sn["section_ids"] == [3, 7] and "section_ids" not in sc_ and sn["n_sections"] == sc_["n_sections"] == 2
    assert sn["section_hex"] == sc_["section_hex"] and sn["admitted"] == sc_["admitted"] > 0
    assert sn["sections_under_50_floors"] == [{0: 3, 1: 7}[s] for s in sc_["sections_under_50_floors"]]
    fc, fn = files(tmp_path / "c"), files(tmp_path / "n")
    sec_files = {"summary.json", "fragment_assignments.tsv.gz", "fragment_pools_extra.tsv", "thin_units_extra.tsv"}
    assert set(fc) == set(fn) and all(fc[k] == fn[k] for k in set(fc) - sec_files)
    for f in sec_files - {"summary.json"}:
        rc = list(csv.reader(io.StringIO(fc[f].decode()), delimiter="\t"))
        rn = list(csv.reader(io.StringIO(fn[f].decode()), delimiter="\t"))
        j = rc[0].index("section")
        assert len(rc) == len(rn) and all(a[:j] + a[j + 1:] == b[:j] + b[j + 1:] for a, b in zip(rc, rn)), f
        assert [{"0": "3", "1": "7"}[a[j]] for a in rc[1:]] == [b[j] for b in rn[1:]], f
    xy, P, dom = t["xy"], t["P"], t["dom"]
    ch = (xy[:, 1] % 126.0) < 90.0
    left = xy[ch, 0] < 60 * 18
    pools = {}
    for name, ids in (("p01", (0, 1)), ("p37", (3, 7)), ("p0", (0, 0)), ("p1", (1, 1))):
        sm = run_arrays(xy[ch], P[ch], np.arange(8), dom[ch], cl_toy(t), cos_toy(t), 200, tmp_path / name, n_null=2,
                        sections=np.where(left, ids[0], ids[1]), lattice_um=18.0)
        assert sm["fragment_pools"]["reported"] > 0
        pools[name] = list(csv.reader(open(tmp_path / name / "fragment_pools_extra.tsv"), delimiter="\t"))
    for ref, other, idmap in (("p01", "p37", {"0": "3", "1": "7"}), ("p0", "p1", {"0": "1"})):
        rc, rn = pools[ref], pools[other]
        j = rc[0].index("section")
        assert len(rc) == len(rn) > 1 and all(a[:j] + a[j + 1:] == b[:j] + b[j + 1:] for a, b in zip(rc, rn))
        assert [idmap[a[j]] for a in rc[1:]] == [b[j] for b in rn[1:]]
        assert all(v != "" for a in rn[1:] for c, v in zip(rn[0], a) if c == "rank_hex")


# ======================================================================== values: Parameter files and exit 4

def test_missing_value_exits_4(tmp_path, tt):
    """No Parameter file: every entry refuses before any output, naming thin_tier.<key> (exit 4)."""
    t = tt
    xy, P, dom, cl, cos = t["xy"], t["P"], t["dom"], cl_toy(t), cos_toy(t)
    with pytest.raises(params_mod.ParamsRequired) as e:
        thin.run_arrays(xy, P, np.arange(8), dom, cl, cos, 200, tmp_path / "none", sections=None)
    assert "thin_tier.c1_abs" in str(e.value) and e.value.exit_code == 4
    assert not (tmp_path / "none").exists(), "a refused run writes nothing"
    tree, nbr, pitch = lattice(xy)
    with pytest.raises(params_mod.ParamsRequired):
        thin.score(xy, P, dom, cl, nbr, tree, pitch, 200, cos)
    with pytest.raises(params_mod.ParamsRequired) as e:
        thin.read_model_cos(tmp_path / "absent.tsv", 8, specific_rank=15)
    assert "thin_tier.c4_specific_min_fc" in str(e.value)
    fx = write_fixture(tmp_path / "fit", t)
    d = results_inputs(fx["prep"], MODEL, fx["kit"], sections=None)            # the kit route needs no value
    with pytest.raises(params_mod.ParamsRequired) as e:
        thin.run_results(d, tmp_path / "rr", 18, n_null=0)
    assert "thin_tier.phys_min_area_um2" in str(e.value) and not (tmp_path / "rr").exists()
    lean = {k: v for k, v in PUP.items() if k not in ("shift_um",)}
    with pytest.raises(params_mod.ParamsRequired) as e:            # a value read only with the nulls
        thin.run_arrays(xy, P, np.arange(8), dom, cl, cos, 200, tmp_path / "nn", sections=None, n_null=1, params=lean)
    assert "thin_tier.shift_um" in str(e.value) and not (tmp_path / "nn").exists()
    lean = {k: v for k, v in PUP.items() if k != "sections"}
    with pytest.raises(params_mod.ParamsRequired) as e:            # sections 'auto' reads the sections module
        thin.run_arrays(xy, P, np.arange(8), dom, cl, cos, 200, tmp_path / "sa", params=lean)
    assert "sections.hexagon_gap_um" in str(e.value)
    with pytest.raises(params_mod.ParamsError):
        thin.run_arrays(xy, P, np.arange(8), dom, cl, cos, 200, tmp_path / "bad", sections=None, n_null=1,
                        params={**PUP, "shift_um": [1.0]})
    assert not (tmp_path / "bad").exists()
    # an explicit argument (a command flag) replaces the file's value and is recorded as a flag
    s = thin.run_arrays(xy, P, np.arange(8), dom, cl, cos, 200, tmp_path / "fl", sections=None, c1_abs=0.15,
                        params={k: v for k, v in PUP.items() if k != "c1_abs"})
    g = {x["key"]: x for x in s["gates"]}
    assert g["c1_abs"]["origin"] == "flag" and g["c1_enr"]["origin"] == "params-file"


def test_carto_ops_profile_directory(tmp_path, tt):
    """A carto-ops profile directory (thin_tier.json, sections.json fragments) reads unchanged and gives the same run as
    the same values in a dict; units_per_um from the Parameter file equals the explicit argument."""
    t = tt
    prof = tmp_path / "profile"
    prof.mkdir()
    frag = {k: {"value": v, "provenance": "DRAFT: carto-ops pup", "source": "test"} for k, v in PUP.items()
            if k != "sections"}
    (prof / "thin_tier.json").write_text(json.dumps(frag))
    (prof / "sections.json").write_text(json.dumps({k: {"value": v, "provenance": "RULING: test", "source": "test"}
                                                    for k, v in PUP["sections"].items()}))
    a = (t["xy"], t["P"], np.arange(8), t["dom"], cl_toy(t), cos_toy(t), 200)
    s_dir = thin.run_arrays(*a, tmp_path / "dir", n_null=1, params=str(prof))
    s_dict = run_arrays(*a, tmp_path / "dict", n_null=1)
    assert files(tmp_path / "dir", ("summary.json",)) == files(tmp_path / "dict", ("summary.json",))
    assert {k: v for k, v in s_dir.items() if k != "gates"} == {k: v for k, v in s_dict.items() if k != "gates"}
    assert {g["class"] for g in s_dir["gates"] if g["module"] == "thin_tier"} == {"DRAFT"}
    half = dict(PUP, units_per_um=2.0)
    run_arrays(t["xy"] * 2.0, *a[1:], tmp_path / "mo", n_null=1, params=half)
    run_arrays(t["xy"] * 2.0, *a[1:], tmp_path / "pu", n_null=1, units_per_um=2.0)
    assert files(tmp_path / "mo", ("summary.json",)) == files(tmp_path / "pu", ("summary.json",))


def test_positive_float():
    import argparse
    for bad in ("0", "-2", "nan", "inf"):
        with pytest.raises((argparse.ArgumentTypeError, ValueError)):
            thin.positive_float(bad)
    assert thin.positive_float("2") == 2.0


# ======================================================================== the Catalog route: a domains partition

def _partition(tmp_path, t, P=None):
    """A `domains partition` of the toy written with domains.write_assignments, and its load_hexes frame."""
    xy = t["xy"]
    P = t["P"] if P is None else P
    F = t["F"]
    fids = np.arange(F)
    lab0 = P.argmax(1)
    prefix = tmp_path / "part"
    D.write_assignments(D.paths(prefix)["assignments"], xy, fids[lab0], fids[t["lab10"]], t["dom"],
                        np.zeros(len(xy), int), np.array(["C01"] * len(xy), dtype=object), P, fids)
    D.paths(prefix)["metrics"].write_text(json.dumps({"min_hex": 200}))
    hexes = pd.DataFrame({"roi": "all", "x": xy[:, 0], "y": xy[:, 1], "topK": fids[lab0], "topP": P.max(1)})
    hexes = pd.concat([hexes, pd.DataFrame(P, columns=list(range(F)))], axis=1)
    beta = pd.DataFrame(t["B"], index=[f"g{g}" for g in range(len(t["B"]))], columns=list(range(F)))
    return prefix, hexes, beta


def test_partition_route(tmp_path, tt):
    t = tt
    prefix, hexes, beta = _partition(tmp_path, t)
    names = {2: "ribbon/C", 5: "block"}
    s = thin.run(hexes, prefix, beta, tmp_path / "run", names=names, n_null=1, sections=None, lattice_um=18,
                 units_per_um=1.0, params=PUP)
    assert s["floor"] == 200 and s["coarse_label_rule"] == "assignments-majority" and s["admitted"] > 0
    assert s["inputs"]["theta"] == "molecules.load_hexes" and s["molecules"] == thin.NM
    run_arrays(t["xy"], t["P"], np.arange(8), t["dom"], cl_toy(t), cos_toy(t), 200, tmp_path / "arr", names, 1, 0,
               "", sections=None, lattice_um=18, coarse_label_rule="assignments-majority")
    assert files(tmp_path / "run", ("summary.json",)) == files(tmp_path / "arr", ("summary.json",))
    units = tsv(tmp_path / "run" / "thin_units.tsv")
    assert any(r["program"] == "2" and r["name"] == "ribbon/C" for r in units)
    gj = json.loads((tmp_path / "run" / "thin_units.geojson").read_text())
    titles = [f["properties"]["title"] for f in gj["features"]]
    assert any(x.startswith("THIN.ribbon-C/T") for x in titles), titles
    assert all(f["properties"]["level"] == "thin" for f in gj["features"])
    # theta from the partition's own posterior columns when no hexagon table is given
    s2 = thin.run(None, D.paths(prefix)["assignments"], beta, tmp_path / "own", sections=None, units_per_um=1.0,
                  params=PUP)
    assert s2["admitted"] == s["admitted"] and "posterior columns" in s2["inputs"]["theta"]
    # summary.json records the c4_specific_rank experiment's setting on this route too (None = off)
    assert json.loads((tmp_path / "run" / "summary.json").read_text())["c4_specific_rank"] is None
    s3 = thin.run(hexes, prefix, beta, tmp_path / "spec", sections=None, units_per_um=1.0, c4_specific_rank=5,
                  params=PUP)
    assert s3["c4_specific_rank"] == 5
    assert json.loads((tmp_path / "spec" / "summary.json").read_text())["c4_specific_rank"] == 5


def test_partition_route_refuses_other_model(tmp_path, tt):
    t = tt
    prefix, hexes, beta = _partition(tmp_path, t)
    other = hexes.copy()
    perm = [1, 0, 2, 3, 4, 5, 6, 7]                    # a sibling model: columns 0 and 1 exchanged
    P2 = t["P"][:, perm]
    for f in range(8):
        other[f] = P2[:, f]
    other["topK"] = P2.argmax(1)
    with pytest.raises(thin.ThinError, match="different model"):
        thin.run(other, prefix, beta, tmp_path / "o", sections=None, units_per_um=1.0, params=PUP)
    with pytest.raises(thin.ThinError, match="rows"):
        thin.run(hexes.iloc[:-5], prefix, beta, tmp_path / "o2", sections=None, units_per_um=1.0, params=PUP)
    with pytest.raises(thin.ThinError, match="lacks factor"):
        thin.run(hexes, prefix, beta[[0, 1, 2]], tmp_path / "o3", sections=None, units_per_um=1.0, params=PUP)
    assert not any((tmp_path / d).exists() for d in ("o", "o2", "o3"))


# ======================================================================== multi-section experiments (test_thin_multisection.py)

def units_of(d):
    return tsv(d / "thin_units.tsv")


def prog(us):
    return sorted((int(u["program"]), u["kind"]) for u in us)


@pytest.fixture(scope="module")
def small_section():
    """One small section (42 x 42 hexagons at 18 um, ~0.5 mm2) under one large domain of program 0: an 8-hexagon disc
    of program 6 and a 15 x 15 block (225 >= the floor of 200) of program 5."""
    n = 42
    xy = hexlattice(n)
    N = len(xy)
    ii, jj = ij(xy)
    F = 8
    cos = np.eye(F)
    dom = np.zeros(N, int)
    cl = np.array([0])
    P = np.full((N, F), 0.01, np.float32)
    P[:, 0] = 0.93
    c = np.array([10 * 18.0, 10 * 18.0 * np.sqrt(3) / 2])
    disc = np.argsort(((xy - c) ** 2).sum(1))[:8]
    P[disc] = 0.01
    P[disc, 6] = 0.6
    P[disc, 0] = 0.34
    blk = (ii >= 22) & (ii < 37) & (jj >= 20) & (jj < 35)
    assert blk.sum() == 225
    P[blk, 5] = 0.4
    P[blk, 0] = 0.54
    P /= P.sum(1, keepdims=True)
    return dict(xy=xy, P=P, F=F, args=(xy, P, np.arange(F), dom, cl, cos, 200))


def test_section_relative_min_and_embedded(tmp_path, small_section):
    args = small_section["args"]
    s0 = run_arrays(*args, tmp_path / "d")
    s1 = run_arrays(*args, tmp_path / "m", section_relative_min=True)
    s2 = run_arrays(*args, tmp_path / "e", embedded=True)
    u0, u1, u2 = units_of(tmp_path / "d"), units_of(tmp_path / "m"), units_of(tmp_path / "e")
    assert s0["min_size"] == 20 and s1["min_size"] == 3
    assert prog(u0) == [], prog(u0)                    # registered tier: disc under the minimum, block fails C3
    assert (6, "thin") in prog(u1) and all(p != 5 for p, _ in prog(u1))
    assert (5, "embedded") in prog(u2) and all(p != 6 for p, _ in prog(u2))
    # rotation-invariant minimum; an UNLABELLED host does not make a body 'embedded'
    th = np.deg2rad(30.0)
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    xyr = small_section["xy"] @ R.T + np.array([1234.5, -987.25])
    s3 = run_arrays(xyr, *args[1:], tmp_path / "r", section_relative_min=True)
    run_arrays(*args[:4], np.array([-1]), *args[5:], tmp_path / "u", embedded=True)
    assert s3["min_size"] == 3
    assert all(u["kind"] != "embedded" for u in units_of(tmp_path / "u"))


def test_c4_specific_cosine(tmp_path):
    """Four programs share an abundant 100-gene block and each owns a 10-gene block; programs 0 and 1 share a 5-gene
    specific block. The specific cosine separates 0 / 2 and keeps 0 / 1 close; identical programs fall back to 1."""
    G, F = 145, 4
    B = np.full((G, F), 1e-4)
    B[:100] = 1.0
    for k in range(F):
        B[100 + 10 * k:110 + 10 * k, k] = 0.3
    B[140:145, 0] = B[140:145, 1] = 0.3
    mp = tmp_path / "model.tsv"
    with open(mp, "w") as fh:
        fh.write("Feature\t" + "\t".join(map(str, range(F))) + "\n")
        for i in range(G):
            fh.write(f"g{i}\t" + "\t".join(f"{v:.6g}" for v in B[i]) + "\n")
    full = thin.read_model_cos(mp, F)
    spec = thin.read_model_cos(mp, F, specific_rank=15, params=PUP)
    assert full[0, 2] > 0.95 and spec[0, 2] < 0.05
    assert spec[0, 1] > spec[0, 2] + 0.3
    df = pd.DataFrame(B, columns=list(range(F)))
    assert np.allclose(thin.model_cos(df, [0, 1, 2, 3], 15, params=PUP), spec)
    same = tmp_path / "same.tsv"
    with open(same, "w") as fh:
        fh.write("Feature\t0\t1\t2\n")
        for i in range(50):
            fh.write(f"g{i}\t" + "\t".join([f"{1.0 + i % 7:.3f}"] * 3) + "\n")
    assert np.allclose(thin.read_model_cos(same, 3, specific_rank=15, params=PUP), 1.0)


def test_c4_colocation(tmp_path, small_section):
    """With every beta cosine 1 the minimum-sized disc fails beta-cosine C4, but its posterior displaces program 0's
    rather than co-mixing with it, so the co-location C4 passes it; a bar of -1 rejects every pair."""
    args = small_section["args"]
    F = small_section["F"]
    ones = np.ones((F, F))
    sb = run_arrays(*args[:5], ones, 200, tmp_path / "b", section_relative_min=True)
    sc = run_arrays(*args[:5], ones, 200, tmp_path / "c", section_relative_min=True, c4_coloc_bar=0.3)
    run_arrays(*args[:5], ones, 200, tmp_path / "n", section_relative_min=True, c4_coloc_bar=-1.0)
    ub, uc, un = units_of(tmp_path / "b"), units_of(tmp_path / "c"), units_of(tmp_path / "n")
    assert all(int(u["program"]) != 6 for u in ub)
    assert all(int(u["program"]) != 6 for u in un)
    assert (6, "thin") in prog(uc) and sc["c4"] == "co-location >= 0.3" and sb["c4"] == "beta cosine"
