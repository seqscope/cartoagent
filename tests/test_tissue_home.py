"""cartoagent.tissue.home (the home check, presence rule v1) on synthetic fit prep directories. Offline.

The synthetic Sample is written as a `fit prep` directory (hexgrid.write_hex / write_results / write_model: hex.txt,
hex.json, <model>.results.tsv, <model>.model.tsv) plus thin-tier and peel outputs, then run through run_beds ->
run_census -> run_verdicts:

  T1  program 1 concentrated with its own genes            -> GENUINE, 'program supported'
  T2  results say program 2, molecules are background's    -> NOTPROG-BORROWED (rung 2 FAIL, rung 1 FAIL)
  T3  its only testable core gene is a shared abundant gene (60 rarer genes outrank it by fold change); its specific
      genes are too rare to test                            -> INCONCLUSIVE (Amendment 23 item 1), not supported
  T4  four hexagons                                        -> INCONCLUSIVE (no testable core gene), unassessable
  program 0 declared                                       -> AMBIENT-DECLARED
  T6  (rare=True, program 6) its specific genes are too rare for rung 2 but hold ~30 molecules each at ~144x the
      section rate                                          -> GENUINE through Amendment 24a (specific_poisson)

Ported from carto-ops tests/test_home_check.py and tests/test_home_reference.py; the pre-v1 '3x' replay cases, the
identity switches (A23 / A24a off) and the identity harness (equiv_home_check.py) are not ported.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import hexgrid, params, stats
from cartoagent.errors import UserFixableError
from cartoagent.tissue import home as hc

PITCH = 18.0
MODEL = "t18-f6"
REPO = Path(__file__).resolve().parents[1]

# The home_check values carto-ops' tests were written for (its pup_xenium5k profile). Test fixtures only: the
# package ships no dataset values (docs/adr/0006-parameter-files.md).
import copy  # noqa: E402

from helpers.tissue import HOME_PUP  # noqa: E402  (shared with the other tissue tests)

PUP = copy.deepcopy(HOME_PUP)
SECTIONS = dict(hexagon_gap_um=100.0, hexagon_min_mm2=1.0, hexagon_small_slide_share=0.1)


def pv(key):
    return PUP[key]


@pytest.fixture(scope="module")
def P(tmp_path_factory):
    """A Parameter file with the home_check and sections values (long form for one key, to check class/source)."""
    d = tmp_path_factory.mktemp("params")
    doc = {"home_check": dict(PUP), "sections": dict(SECTIONS)}
    doc["home_check"]["res_bar"] = {"value": 0.01, "class": "INHERITED", "source": "carto-ops pup_xenium5k"}
    path = d / "params.yaml"
    path.write_text(yaml.safe_dump(doc))
    return params.load(path)


@pytest.fixture(autouse=True)
def _dry(monkeypatch):
    """No git subprocess for provenance in every call (tools.git_commit)."""
    from cartoagent import tools
    monkeypatch.setattr(tools, "git_commit", lambda: None)


# ---------------------------------------------------------------------------------------------------- the synthetic Sample

def synth(d, K=6, n=60, seed=7, extra_section=False, rare=False, provenance=True):
    """A fit prep directory d (hex.txt, hex.json, hex.feature.stats.tsv, <MODEL>.results.tsv, <MODEL>.model.tsv) plus
    peel_rows.npz, peel_beds.tsv, thin_units.tsv, thin_assignments.tsv, coarse_family.tsv, declared.tsv, noise.tsv.
    The random draws are carto-ops' synth() in the same order, so the molecules are the same. The results file drops
    the hexagon of input row 17. rare: a seventh program (T6) for Amendment 24a."""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    genes = ([f"bg{i}" for i in range(10)] + [f"a{i}" for i in range(6)] + [f"b{i}" for i in range(6)] + ["hk"]
             + [f"r{i}" for i in range(60)] + [f"c{i}" for i in range(4)] + [f"f{i}" for i in range(10)])
    if rare:
        K = 7
        genes += ["hk2"] + [f"q{i}" for i in range(60)] + [f"s{i}" for i in range(4)]
    gi = {g: i for i, g in enumerate(genes)}
    G = len(genes)
    B = np.full((G, K), 1e-3)
    for g in genes:
        if g.startswith("bg"):
            B[gi[g], 0] = 1000.0; B[gi[g], 2] = 20.0
        elif g.startswith("a"):
            B[gi[g], 1] = 100.0
        elif g.startswith("b"):
            B[gi[g], 2] = 100.0; B[gi[g], 0] = 50.0
        elif g.startswith("r"):
            B[gi[g], 3] = 2.0
        elif g.startswith("c"):
            B[gi[g], 4] = 100.0
        elif g.startswith("f"):
            B[gi[g], 5:] = rng.uniform(10, 50, K - 5)
    B[gi["hk"], 0], B[gi["hk"], 3] = 300.0, 500.0
    if rare:
        B[[gi[f"f{i}"] for i in range(10)], 6] = 1e-3
        B[gi["hk2"], 0], B[gi["hk2"], 6] = 300.0, 500.0
        B[[gi[f"q{i}"] for i in range(60)], 6] = 2.0
        B[[gi[f"s{i}"] for i in range(4)], 6] = 30.0
    Bn = B / B.sum(0)
    yy, xx = np.mgrid[0:n, 0:n]
    xy = np.column_stack([xx.ravel() * PITCH + (yy.ravel() % 2) * PITCH / 2, yy.ravel() * PITCH * np.sqrt(3) / 2])
    i_, j_ = xx.ravel(), yy.ravel()
    reg = {"T1": (i_ >= 5) & (i_ < 25) & (j_ >= 5) & (j_ < 15), "T2": (i_ >= 30) & (i_ < 50) & (j_ >= 5) & (j_ < 15),
           "T3": (i_ >= 5) & (i_ < 10) & (j_ >= 40) & (j_ < 45), "T4": (i_ >= 40) & (i_ < 42) & (j_ >= 40) & (j_ < 42)}
    if rare:
        reg["T6"] = (i_ >= 15) & (i_ < 20) & (j_ >= 40) & (j_ < 45)
    N = len(xy)
    gen = np.zeros((N, K)); gen[:, 0] = 1.0
    rep = gen.copy()
    for name, k, share in (("T1", 1, 0.5), ("T3", 3, 0.8), ("T4", 4, 0.8)) + ((("T6", 6, 0.8),) if rare else ()):
        gen[reg[name]] = 0; gen[reg[name], 0] = 1 - share; gen[reg[name], k] = share
    rep[:] = gen
    rep[reg["T2"]] = 0; rep[reg["T2"], 0] = 0.3; rep[reg["T2"], 2] = 0.7
    if extra_section:                                            # a second section of background alone, 5 mm away
        xy = np.vstack([xy, xy + [n * PITCH + 5000.0, 0]])
        gen = np.vstack([gen, np.eye(K)[np.zeros(N, int)]]); rep = np.vstack([rep, np.eye(K)[np.zeros(N, int)]])
        reg = {k: np.r_[v, np.zeros(N, bool)] for k, v in reg.items()}
        N = 2 * N
    fo = rng.permutation(G)                                       # feature order differs from the model's
    cnt = np.zeros((N, G), np.int64)
    keys = []
    for h in range(N):
        cnt[h] = rng.multinomial(rng.poisson(40), gen[h] @ Bn.T)
        keys.append(f"{int(rng.integers(1e9)):09d}")
    keys = np.array(keys, dtype=object)
    order = hexgrid.write_hex(d / "hex.txt", xy[:, 0], xy[:, 1], cnt[:, fo], [genes[g] for g in fo], PITCH, keys=keys)
    assert len(order) == N, "every synthetic hexagon has molecules"
    o = order[order != 17]                                        # the results file drops one unit
    hexgrid.write_results(d / f"{MODEL}.results.tsv", keys[o], xy[o, 0], xy[o, 1], rep[o])
    mo = rng.permutation(G)
    hexgrid.write_model(d / f"{MODEL}.model.tsv", [genes[g] for g in mo], B[mo])
    if provenance:
        (d / "fit.prep.provenance.json").write_text(json.dumps({"inputs": {"model": MODEL}}))
    pbed = np.where(xy[:, 0] < n * PITCH / 2, 0, 1)               # peel rows: two stable halves + one unstable strip
    pbed[(xy[:, 1] > 50 * PITCH)] = 2
    np.savez_compressed(d / "peel_rows.npz", x=xy[:, 0].astype(np.float32), y=xy[:, 1].astype(np.float32), bed=pbed)
    pd.DataFrame(dict(bed=[0, 1, 2, -1], stable=[1, 1, 0, 0], n_hex=[int((pbed == b).sum()) for b in (0, 1, 2)] + [0])) \
        .to_csv(d / "peel_beds.tsv", sep="\t", index=False)
    units, rows = [], []
    for u, (name, k) in enumerate((("T1", 1), ("T2", 2), ("T3", 3), ("T4", 4)) + ((("T6", 6),) if rare else ())):
        units.append(dict(unit=u, program=k, size=int(reg[name].sum()), kind="thin"))
        rows += [dict(x=x, y=y, unit=u) for x, y in xy[reg[name]]]
    sat = (i_ >= 52) & (i_ < 55) & (j_ >= 20) & (j_ < 30)
    sat = np.r_[sat, np.zeros(N - len(sat), bool)]
    units.append(dict(unit=9, program=5, size=int(sat.sum()), kind="satellite"))
    rows += [dict(x=x, y=y, unit=9) for x, y in xy[sat]]
    pd.DataFrame(units).to_csv(d / "thin_units.tsv", sep="\t", index=False)
    pd.DataFrame(rows).to_csv(d / "thin_assignments.tsv", sep="\t", index=False)
    fam = reg["T1"] | (xy[:, 1] < 3 * PITCH)
    pd.DataFrame(dict(x=xy[fam, 0], y=xy[fam, 1], program=1)).to_csv(d / "coarse_family.tsv", sep="\t", index=False)
    pd.DataFrame(dict(factor=[0], reason=["stage0"])).to_csv(d / "declared.tsv", sep="\t", index=False)
    pd.DataFrame(dict(factor=[3])).to_csv(d / "noise.tsv", sep="\t", index=False)
    return dict(xy=xy, reg=reg, N=N, genes=genes, B=B, K=K)


def run_all(d, out, P, census=True, sections="none", families=True, **vkw):
    """beds -> census -> verdicts on the synthetic prep d. Returns (pair_verdicts, home_verdicts, STATUS)."""
    d = Path(d)
    if census:
        hc.run_beds(d / "thin_units.tsv", d / "thin_assignments.tsv", d / "beds.npz", rows=d / "peel_rows.npz",
                    hex_path=d / "hex.txt", families=d / "coarse_family.tsv" if families else None)
        hc.run_census(d, MODEL, d / "beds.npz", d / "census", peel_rows=d / "peel_rows.npz",
                      peel_beds=d / "peel_beds.tsv", sections=sections, chunk=97, P=P)
    kw = dict(declared=d / "declared.tsv", known_noise=d / "noise.tsv", units=d / "thin_units.tsv",
              families=d / "coarse_family.tsv" if families else None)
    kw.update(vkw)
    st = hc.run_verdicts(d / "census", out, P=P, **kw)
    return pd.read_csv(Path(out) / "pair_verdicts.tsv", sep="\t"), pd.read_csv(Path(out) / "home_verdicts.tsv",
                                                                                 sep="\t"), st


@pytest.fixture(scope="module")
def base(tmp_path_factory, P):
    """The default slide, run once."""
    d = tmp_path_factory.mktemp("home")
    S = synth(d)
    vd, home, st = run_all(d, d / "v", P)
    return dict(d=d, S=S, vd=vd, home=home, st=st)


@pytest.fixture(scope="module")
def rare(tmp_path_factory, P):
    """The slide with the rare-gene program T6."""
    d = tmp_path_factory.mktemp("rare")
    synth(d, rare=True)
    vd, home, st = run_all(d, d / "v", P, rho_check=False)   # seven programs, one in 25 hexagons: rank check too thin
    return dict(d=d, vd=vd, home=home, st=st)


def _byp(vd):
    return {(int(r.factor), r.bed): r for r in vd.itertuples()}


# ---------------------------------------------------------------------------------------------------- beds and home table

def test_claim_and_home_table():
    pxy = np.array([[0, 0], [18, 0], [36, 0], [54, 0]], float)
    uxy = np.array([[1, 0], [17, 0], [19, 0], [36, 10]], float)     # row 1 claimed twice by program 5; (36, 10) off-lattice
    prog, share, n = hc.claim(uxy, np.array([7, 5, 5, 9]), pxy, 18.0)
    assert prog.tolist() == [7, 5, -1, -1] and share == 0.75 and n == 2, (prog, share, n)
    prog, _, _ = hc.claim(np.array([[0, 0], [1, 0], [2, 0]], float), np.array([8, 3, 8]), pxy, 18.0)
    assert prog[0] == 8                                               # majority wins
    prog, _, _ = hc.claim(np.array([[0, 0], [1, 0]], float), np.array([8, 3]), pxy, 18.0)
    assert prog[0] == 3                                               # tie: lower id
    v = pd.DataFrame(dict(factor=[1, 1, 97, 2], bed=["T1", "CF2", "T97", "CF2"], mass=[1.0] * 4,
                          enrichment=[9.0, 2.0, 50.0, 7.0], verdict=["GENUINE", "GENUINE", "GENUINE", "MIDDLE"],
                          presence_v1=["program supported", "program supported", "program supported", "genes only"]))
    u = pd.DataFrame(dict(program=[1, 1, 97], size=[10, 5, 3], kind=["thin", "satellite", "thin"]))
    f = pd.DataFrame(dict(x=[0, 1], y=[0, 1], program=[2, 2]))
    t = hc.home_table(v, u, f, known_noise={97}, ds="pup")
    assert t[["bed", "kept", "hex"]].values.tolist() == [["T1", True, 10], ["T97", False, 3], ["CF2", False, 2]], t
    assert list(t.presence) == ["program supported", "program supported", "genes only"]
    with pytest.raises(hc.HomeCheckError, match="presence_v1"):
        hc.home_table(v.drop(columns="presence_v1"), u)


def test_large_domains():
    xy = np.array([[0., 0.], [18., 0.], [36., 0.], [54., 0.], [72., 0.], [90., 0.]])
    dom = np.array([0, 0, 1, 1, 2, -1]); lab = np.array([1, -1, -1])          # domain 0 labelled column 1
    fids = np.array([10, 20])
    fam = pd.DataFrame(dict(x=[36.001, 54.0], y=[0., 0.], program=[30, 30]))   # domain 1 rescued as program 30
    t = hc.large_domains(xy, dom, lab, fids, fam, 18)
    g = t.groupby("domain").agg(program=("program", "first"), rescued=("rescued", "first"), n=("x", "size"))
    assert g.to_dict("index") == {0: {"program": 20, "rescued": 0, "n": 2}, 1: {"program": 30, "rescued": 1, "n": 2}}
    v = pd.DataFrame(dict(factor=[20, 30], bed=["L20", "L30"], mass=[1., 1.], enrichment=[5., 3.],
                          verdict=["GENUINE", "NOTPROG-BORROWED"], presence_v1=["program supported", "genes only"]))
    h = hc.home_table(v, pd.DataFrame(columns=["unit", "program", "size", "kind"]), large=t)
    assert list(h.tier) == ["large", "large"] and list(h.kept) == [True, False] and list(h.hex) == [2, 2], h


# ---------------------------------------------------------------------------------------------------- the pipeline

def test_pipeline(base, P):
    d, S, vd, home, st = base["d"], base["S"], base["vd"], base["home"], base["st"]
    V = _byp(vd)
    assert set(b for _, b in V) >= {"P0", "P1", "T1", "T2", "T3", "T4", "CF1"} and "T5" not in set(vd.bed)
    assert "P2" not in set(vd.bed), "an unstable peel bed is not a bed"
    assert V[(1, "T1")].verdict == "GENUINE" and V[(1, "T1")].presence_v1 == "program supported", V[(1, "T1")]
    assert V[(2, "T2")].verdict == "NOTPROG-BORROWED" and V[(2, "T2")].rung2_verdict == "FAIL", V[(2, "T2")]
    assert V[(2, "T2")].payload.startswith("borrowed carriers"), V[(2, "T2")].payload   # descriptive, no lead
    rb = re.findall(r"(?:^|;)r\d+:([A-Za-z_-]+)", V[(3, "T3")].rung2_genes)
    assert "hk:pass" in V[(3, "T3")].rung2_genes and len(rb) == 19 and set(rb) == {"NOT_MEASURED"}
    # Amendment 23 item 1 (always on): T3 rests on hk alone, which is not specific -> INCONCLUSIVE, never supported
    assert V[(3, "T3")].verdict == "INCONCLUSIVE" and V[(3, "T3")].rung2_verdict == "PASS"
    assert V[(3, "T3")].payload == "insufficient specific support (0 specific passing core gene(s), 0 by the exact test)"
    assert not isinstance(V[(3, "T3")].specific_pass, str) and V[(3, "T3")].presence_v1 != "program supported"
    assert V[(4, "T4")].verdict == "INCONCLUSIVE" and V[(4, "T4")].payload == "no testable core gene"
    assert V[(4, "T4")].presence_v1 == "unassessable"
    assert all(r.verdict == "AMBIENT-DECLARED" and r.presence_v1 == "AMBIENT-DECLARED" for (k, _), r in V.items() if k == 0)
    assert V[(4, "T4")].nominated_by == "residency+enrichment" and V[(2, "T2")].nominated_by == "residency+enrichment"
    assert set(vd.presence_v1) <= set(hc.PRESENCE) | {"AMBIENT-DECLARED"}
    assert (vd.nominated_by.fillna("") == "").any(), "rule v1 scores pairs the triage bars would drop"
    assert st["n_pairs"] == len(vd) > st["n_nominated"]
    # Amendment 23: T1's six a-genes are specific, all pass; every GENUINE row rests on >= spec_min specific genes
    assert len(V[(1, "T1")].specific_testable.split(",")) == 6 and V[(1, "T1")].specific_pass == V[(1, "T1")].specific_testable
    for r in vd.itertuples():
        n_sp = sum(len(str(x).split(",")) for x in (r.specific_pass, r.specific_poisson) if isinstance(x, str))
        assert r.verdict != "GENUINE" or n_sp >= pv("spec_min"), r
    # calibration on presence_v1: the known-noise program 3 is not 'program supported' -> no violation
    assert st["calibration"].startswith("UNDERPOWERED") and st["presence_rule"] == "v1"
    h = {r.bed: r for r in home.itertuples()}
    assert h["T1"].kept and not h["T3"].kept and not h["T2"].kept and h["CF1"].tier == "coarse", home
    assert h["T1"].hex == int(S["reg"]["T1"].sum()) and h["T1"].presence == "program supported"
    assert list(home.columns) == hc.HOME_COLS and home.ds.isna().all()
    assert st["floor_mol_per_hex"] == 0.05 and st["rho_check"] is False and st["spearman_theta_beta"] >= 0.9, st
    # gates_used.json: every value with its class, origin and source
    gu = json.loads((d / "v" / "gates_used.json").read_text())
    assert gu["values"]["res_bar"]["class"] == "INHERITED" and gu["values"]["res_bar"]["source"] == "carto-ops pup_xenium5k"
    assert gu["values"]["lam"]["class"] == "DECLARED" and set(gu["values"]) >= set(hc.GATES_VERDICTS)
    assert "res_bar+enr_bar" in gu["removed"] and "_gates" not in json.loads((d / "v" / "STATUS.json").read_text())
    assert (d / "census" / "census.home.provenance.json").exists() and (d / "v" / "verdicts.home.provenance.json").exists()


def test_spec_min_boundary_and_specificity(base, P, tmp_path):
    """spec_min 1: T1's core cut to 1 / 2 specific passing genes stays GENUINE; specificity is each factor's top
    spec_rank by fold change."""
    d = base["d"]
    for nd in (5, 4):
        pd.DataFrame(dict(gene=[f"a{i}" for i in range(1, 1 + nd)])).to_csv(tmp_path / "drop.tsv", sep="\t", index=False)
        vs, _, _ = run_all(d, tmp_path / f"v{nd}", P, census=False, drop_genes=tmp_path / "drop.tsv")
        rs = vs.set_index(["factor", "bed"]).loc[(1, "T1")]
        assert rs.verdict == "GENUINE" and len(rs.specific_pass.split(",")) == 6 - nd, (nd, rs)
    beta = pd.read_csv(d / f"{MODEL}.model.tsv", sep="\t", index_col=0)
    gix = {g: i for i, g in enumerate(beta.index)}
    Bm = beta.to_numpy(np.float64)
    assert hc.specificity(Bm, P=P).sum(0).tolist() == [pv("spec_rank")] * 6
    assert not hc.specificity(Bm, P=P)[gix["hk"], 3] and hc.specificity(Bm, 61)[gix["hk"], 3] \
        and not hc.specificity(Bm, 60)[gix["hk"], 3]
    assert all(hc.specificity(Bm, 6)[gix[f"a{i}"], 1] for i in range(6))
    _, hd, _ = run_all(d, tmp_path / "vds", P, census=False, ds="syn")
    assert set(hd.ds) == {"syn"}


def test_rho_check_and_theta_source(base, P, tmp_path):
    """theta from the Catalog's own results (tiles) -> rho check off by default; a relabelled model (a different fit)
    refuses with the check on and passes, reported, with it off."""
    d = base["d"]
    assert hc.theta_source(d, MODEL) == "catalog"
    assert hc.theta_source(d, MODEL, results=d / "other.results.tsv") == "fit"
    assert hc.theta_source(d, "k6_s1") == "fit"
    assert json.loads((d / "census" / "census.json").read_text())["theta_source"] == "catalog"
    beta = pd.read_csv(d / f"{MODEL}.model.tsv", sep="\t", index_col=0)
    beta[beta.columns[::-1]].set_axis(beta.columns, axis=1).to_csv(tmp_path / "model_rev.tsv", sep="\t")
    with pytest.raises(hc.HomeCheckError, match="different fits"):
        hc.run_verdicts(d / "census", tmp_path / "v_rev", beta=tmp_path / "model_rev.tsv", rho_check=True, P=P)
    st = hc.run_verdicts(d / "census", tmp_path / "v_rev2", beta=tmp_path / "model_rev.tsv", P=P)
    assert st["rho_check"] is False and st["spearman_theta_beta"] < 0.9
    st = hc.run_verdicts(d / "census", tmp_path / "v_on", rho_check=True, P=P)       # the right model passes it
    assert st["rho_check"] is True and st["spearman_theta_beta"] >= pv("rho_min")


def test_census_sections_and_attribution(base, P, tmp_path):
    d = base["d"]
    # one detected section == no sections, byte for byte (census written to another directory)
    hc.run_census(d, MODEL, d / "beds.npz", tmp_path / "c_auto", peel_rows=d / "peel_rows.npz",
                  peel_beds=d / "peel_beds.tsv", sections="auto", chunk=97, P=P)
    assert (tmp_path / "c_auto" / "theta_mass_beds.tsv").read_text() == (d / "census" / "theta_mass_beds.tsv").read_text()
    z_none, z_auto = np.load(d / "census" / "census.npz"), np.load(tmp_path / "c_auto" / "census.npz")
    assert all(np.array_equal(z_none[k], z_auto[k]) for k in z_none.files)
    # attribution sliced to some columns == the full attribution; grouped by a tiny memory budget == one pass
    xy = hc.hex_xy(d / "hex.txt")
    tz = np.load(d / "beds.npz")
    pz = np.load(d / "peel_rows.npz")
    ii, ok = hc.join_rows(xy, np.column_stack([pz["x"], pz["y"]]), PITCH / 4)
    beds = hc.bed_masks(len(xy), ii, ok, None, (), None, tz["prog"], tz["cfam"])
    K = 6
    args = (d / "hex.txt", d / f"{MODEL}.results.tsv", d / f"{MODEL}.model.tsv", beds)
    full = hc.census_attribution(*args, [(k, n) for k in range(K) for n, _ in beds], chunk=97)
    some = hc.census_attribution(*args, [(1, "T1"), (3, "T1"), (2, "T2")], chunk=97)
    tiny = hc.census_attribution(*args, [(k, n) for k in range(K) for n, _ in beds], chunk=97, max_acc_mb=1e-6)
    assert set(some) == {(0, 1), (0, 3), (1, 2)} and all(np.array_equal(some[p], full[p]) for p in some)
    assert set(tiny) == set(full) and all(np.array_equal(tiny[p], full[p]) for p in full)
    assert full[(0, 1)].dtype == np.float32
    tot = np.array([int(line.split("\t", 5)[4]) for line in open(d / "hex.txt")], float)
    res_xy = {(round(float(x), 2), round(float(y), 2)) for x, y in
              pd.read_csv(d / f"{MODEL}.results.tsv", sep="\t").iloc[:, 1:3].to_numpy()}
    dropped = [i for i, (x, y) in enumerate(xy) if (round(x, 2), round(y, 2)) not in res_xy]
    assert len(dropped) == 1
    tot[dropped] = 0                                                  # every molecule is split over the K programs
    for b, (name, m) in enumerate(beds):                              # ... except on the unit the results dropped
        got = sum(float(full[(b, k)].astype(np.float64).sum()) for k in range(K))
        assert abs(got / tot[m].sum() - 1) < 1e-5, (name, got, tot[m].sum())
    # co-ordering: a results row that matches no hex row is refused
    lines = (d / f"{MODEL}.results.tsv").read_text().splitlines()
    (tmp_path / "theta_bad.tsv").write_text("\n".join(lines + ["u999\t-500.0000\t-500.0000\t" + "\t".join(["0.2"] * K)]) + "\n")
    with pytest.raises(hexgrid.HexgridError, match="co-ordered"):
        hc.census_mass(d / "hex.txt", tmp_path / "theta_bad.tsv", d / f"{MODEL}.model.tsv", beds, P=P)


def test_census_missing_attribution_refused(base, P, tmp_path):
    """Rule v1 scores every pair with factor mass: a census without the attribution of one is refused, never
    half-scored."""
    d = base["d"]
    c_dir = tmp_path / "census"
    c_dir.mkdir()
    z = dict(np.load(d / "census" / "census.npz"))
    z["acc"], z["acc_pairs"] = z["acc"][1:], z["acc_pairs"][1:]
    np.savez_compressed(c_dir / "census.npz", **z)
    for f in ("theta_mass_beds.tsv", "census.json"):
        (c_dir / f).write_text((d / "census" / f).read_text())
    with pytest.raises(hc.HomeCheckError, match="no attribution"):
        hc.run_verdicts(c_dir, tmp_path / "v", P=P)


def test_constants_and_boundaries(P):
    """Each rule right at its boundary: triage bars, near tie, relevance."""
    tm = pd.DataFrame(dict(factor=[1, 2, 3, 4, 5], bed=["P0"] * 4 + ["T5"], mass=[1.0] * 5,
                           residency=[0.0099, 0.01, 0.001, 0.001, 0.0], enrichment=[1.99, 1.0, 2.0, 1.999, 0.5]))
    pairs, _, _ = hc.nominate(tm, ["P0", "T5"], P=P)
    assert pairs == {(2, "P0"): "residency", (3, "P0"): "enrichment", (5, "T5"): "home"}, pairs
    Bm = np.array([[13.0, 10.0, 1e-3], [20.0, 10.0, 1e-3], [1e-3, 1e-3, 5.0]])
    A = hc.artifact_a(Bm, ["g0", "g1", "g2"], P=P)
    assert A["near_tie"].tolist() == [True, False, False], A["near_tie"]
    rng = np.random.default_rng(3)
    Bm = np.exp(rng.normal(0, 2, (40, 3)))
    A = hc.artifact_a(Bm, [f"g{i}" for i in range(40)], P=P)
    Bnm = Bm / Bm.sum(0); Pg = Bm.sum(1) / Bm.sum()
    rel = lambda lam: [list(np.argsort(lam * np.log(Bnm[:, k]) + (1 - lam) * np.log(Bnm[:, k] / Pg))[::-1][:20])
                       for k in range(3)]
    assert [A["rel20"][k] for k in range(3)] == rel(0.6) != rel(0.3)
    with pytest.raises(hc.HomeCheckError, match="control bed"):
        hc.nominate(tm, ["P0"], [(1, "T9", "pos")], P=P)


def test_exact_rare_uses_stats(P, monkeypatch):
    """Amendment 24a's exact test is stats.poisson_tail at each boundary: count >= 10, raw >= 4 (inclusive),
    p < 1e-6 (strict); the expectation is count / raw (the section rate), not the share-based expected count."""
    ok = lambda cnt, raw, exp=np.nan: hc.exact_rare((cnt, 0.0, np.nan, raw, exp, 15.0), P=P)[0]
    assert ok(30, 4.0) and not ok(9, 100.0) and not ok(30, 3.999) and not ok(10, np.nan)
    assert not ok(10, 4.0)                                    # 10 at fold 4: mu 2.5, p 2.8e-4
    assert not hc.exact_rare(None, P=P)[0]
    lo, hi = 0.01, 5.0                                        # mu* with P(X >= 10 | mu*) = 1e-6, by bisection
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if stats.poisson_tail(10, mid) < 1e-6 else (lo, mid)
    assert ok(10, 10 / (lo * (1 - 1e-6))) and not ok(10, 10 / (hi * (1 + 1e-6))), (lo, hi)
    assert stats.poisson_tail(12, 12 / 4.5) > 1e-6 and not ok(12, 4.5, 0.3) and ok(12, 100.0, 50.0)
    seen = []
    monkeypatch.setattr(stats, "poisson_tail", lambda n, mu: seen.append((n, mu)) or 0.0)
    assert hc.exact_rare((30, 0.0, np.nan, 4.0, 1.0, 15.0), P=P) == (True, 0.0) and seen == [(30, 7.5)]


def test_a24_exact(rare):
    """T6: its specific genes are all NOT_MEASURED but rare and strongly enriched -> GENUINE through the exact test
    (four specific_poisson genes); T3 (specific genes ~3 molecules each) stays INCONCLUSIVE."""
    C = rare["vd"].set_index(["factor", "bed"])
    r = C.loc[(6, "T6")]
    sgenes = {f"s{i}" for i in range(4)}
    bands = dict(x.split("(")[0].split(":") for x in r.rung2_genes.split(";"))
    assert {g for g, b in bands.items() if b == "NOT_MEASURED"} >= sgenes and bands["hk2"] == "pass", bands
    assert r.verdict == "GENUINE" and not isinstance(r.specific_pass, str) and set(r.specific_poisson.split(",")) == sgenes
    ps = [float(x) for x in r.specific_poisson_p.split(",")]
    assert len(ps) == 4 and max(ps) < pv("exact_alpha"), ps
    assert "hk2" not in str(r.specific_testable) and r.architecture in ("owned-carrier", "re-mixed-carriers")
    t = C.loc[(3, "T3")]
    assert t.verdict == "INCONCLUSIVE" and not isinstance(t.specific_poisson, str)
    assert t.payload == "insufficient specific support (0 specific passing core gene(s), 0 by the exact test)"
    for p in C.index:
        n = sum(len(str(C.loc[p, c]).split(",")) for c in ("specific_pass", "specific_poisson") if isinstance(C.loc[p, c], str))
        assert C.loc[p, "verdict"] != "GENUINE" or n >= pv("spec_min"), p
    assert rare["st"]["exact_alpha"] == 1e-6
    assert {x.bed: x for x in rare["home"].itertuples()}["T6"].verdict == "GENUINE"


def test_a24_exact_declared_floor(rare, P, tmp_path):
    """The exact test does not depend on the floor: the declared-floor sensitivity (pitch 12 um) keeps T6 GENUINE."""
    vs, _, _ = run_all(rare["d"], tmp_path / "v12", P, census=False, rho_check=False, pitch_um=12.0)
    assert vs.set_index(["factor", "bed"]).loc[(6, "T6"), "verdict_declared_floor"] == "GENUINE"
    assert "verdict_declared_floor" not in rare["vd"].columns          # at 18 um the two floors are one


def test_remainder_reference_never_certain(rare, P, tmp_path):
    """reference 'remainder': a gene with no molecule left outside the bed is an unknown reference, not a zero rate:
    no pair may carry an infinite fold."""
    for ref in ("remainder", "remainder_floor"):
        v, _, _ = run_all(rare["d"], tmp_path / ref, P, census=False, rho_check=False, reference=ref)
        assert not v.rung2_genes.astype(str).str.contains("infx").any(), ref
    with pytest.raises(hc.HomeCheckError, match="reference"):
        hc.run_verdicts(rare["d"] / "census", tmp_path / "bad", P=P, reference="slide")


def test_sections_reference(base, P, tmp_path):
    """A second section holding background alone: per-section references leave T1's enrichment and verdicts as on
    the one-section slide; a single slide-wide reference (sections none) would dilute program 1."""
    d2 = tmp_path / "two"
    synth(d2, extra_section=True)
    b, _, st = run_all(d2, d2 / "v", P, sections="auto")
    assert st["n_sections"] == 2
    c, _, _ = run_all(d2, d2 / "v_none", P, sections="none")
    A = base["vd"].set_index(["factor", "bed"]); Bv = b.set_index(["factor", "bed"]); C = c.set_index(["factor", "bed"])
    e1, e2, e3 = A.loc[(1, "T1"), "enrichment"], Bv.loc[(1, "T1"), "enrichment"], C.loc[(1, "T1"), "enrichment"]
    assert abs(e2 / e1 - 1) < 0.02 and e3 > 1.5 * e1, (e1, e2, e3)
    for p in [(1, "T1"), (2, "T2"), (4, "T4")]:
        assert A.loc[p, "verdict"] == Bv.loc[p, "verdict"] and A.loc[p, "presence_v1"] == Bv.loc[p, "presence_v1"], p


def test_factor_alignment(base, P, tmp_path):
    """theta's topic columns, the model's factor columns and the census must carry the same factor ids in the same
    order (a relabelled, truncated or extra column would move mass between factors silently)."""
    d = base["d"]
    xy = hc.hex_xy(d / "hex.txt")
    beds = [("all", np.ones(len(xy), bool))]
    hexp, model = d / "hex.txt", d / f"{MODEL}.model.tsv"
    hc.census_mass(hexp, d / f"{MODEL}.results.tsv", model, beds, P=P)            # aligned: runs
    lines = (d / f"{MODEL}.results.tsv").read_text().splitlines()
    h = lines[0].split("\t")
    variants = {"swap": "\t".join(h[:3] + [h[4], h[3]] + h[5:]), "extra": "\t".join(h + ["6"]),
                "short": "\t".join(h[:-1])}
    for name, hdr in variants.items():
        body = lines[1:] if name != "extra" else [line + "\t0.0" for line in lines[1:]]
        (tmp_path / f"theta_{name}.tsv").write_text("\n".join([hdr] + body) + "\n")
        with pytest.raises(ValueError, match="different fits"):
            hc.census_mass(hexp, tmp_path / f"theta_{name}.tsv", model, beds, P=P)
        with pytest.raises(ValueError, match="different fits"):
            hc.census_attribution(hexp, tmp_path / f"theta_{name}.tsv", model, beds, [(1, "all")])
    beta = pd.read_csv(model, sep="\t", index_col=0)
    beta.set_axis([beta.columns[1], beta.columns[0]] + list(beta.columns[2:]), axis=1).to_csv(tmp_path / "m_swap.tsv", sep="\t")
    with pytest.raises(ValueError, match="factor ids 0..K-1"):
        hc.census_mass(hexp, d / f"{MODEL}.results.tsv", tmp_path / "m_swap.tsv", beds, P=P)
    beta.iloc[:, :-1].to_csv(tmp_path / "m_short.tsv", sep="\t")
    with pytest.raises(ValueError, match="census holds 6 factors, the model 5"):
        hc.run_verdicts(d / "census", tmp_path / "v_short", beta=tmp_path / "m_short.tsv", P=P)


def test_empty_home(P, tmp_path):
    """Every unit a satellite / background and no coarse family -> no T / CF bed; the home table is empty WITH its
    columns and STATUS reports zero kept homes."""
    t = hc.home_table(pd.DataFrame(dict(factor=[1], bed=["P0"], mass=[1.0], enrichment=[3.0], verdict=["GENUINE"],
                                        presence_v1=["program supported"])),
                      pd.DataFrame(dict(program=[1], size=[10], kind=["satellite"])))
    assert list(t.columns) == hc.HOME_COLS and len(t) == 0
    d = tmp_path / "e"
    synth(d)
    u = pd.read_csv(d / "thin_units.tsv", sep="\t")
    u.assign(kind=["satellite", "background"] * (len(u) // 2) + ["satellite"] * (len(u) % 2)).to_csv(
        d / "thin_units.tsv", sep="\t", index=False)
    vd, home, st = run_all(d, d / "v", P, families=False)
    assert not any(str(b).startswith(("T", "CF")) for b in vd.bed), sorted(set(vd.bed))
    assert (d / "v" / "home_verdicts.tsv").read_text().splitlines() == ["\t".join(hc.HOME_COLS)]
    assert st["home_kept"] == {"fine": 0, "coarse": 0}


BLAS_CHILD = r"""
import sys
import numpy as np
import pandas as pd
from cartoagent.tissue import home as hc
d, out = sys.argv[1], sys.argv[2]
M = np.load(f"{d}/memb.npy")
P = dict(untheta_mass_max=0.001)
c = hc.census_mass(f"{d}/hex.txt", f"{d}/theta.tsv", f"{d}/model.tsv", [(f"B{b}", M[:, b]) for b in range(M.shape[1])],
                   None, 1000, P=P)
np.save(out, c["bed_mass"])
"""


def test_census_blas_threads(tmp_path):
    """The census's theta mass per bed must not depend on the BLAS thread count (a multithreaded BLAS sums a product
    in an order set by its threads: carto-ops saw one-ulp moves in ~10 % of the cells on a K=192 slide). Each child
    pins its BLAS to 1, 2 or 4 threads before numpy loads; bed_mass is bitwise equal across them."""
    d = tmp_path
    rng = np.random.default_rng(3)
    N, K, G, NB = 3000, 192, 40, 60
    xy = np.column_stack([PITCH * (np.arange(N) % 60), PITCH * (np.arange(N) // 60)]).astype(float)
    cnt = rng.poisson(rng.gamma(0.3, 3, (N, G)))
    cnt[cnt.sum(1) == 0, 0] = 1
    order = hexgrid.write_hex(d / "hex.txt", xy[:, 0], xy[:, 1], cnt, [f"g{g}" for g in range(G)], PITCH)
    theta = rng.dirichlet(np.full(K, 0.05), N)
    hexgrid.write_results(d / "theta.tsv", [str(i) for i in order], xy[order, 0], xy[order, 1], theta[order])
    hexgrid.write_model(d / "model.tsv", [f"g{g}" for g in range(G)], rng.gamma(0.5, 1, (G, K)))
    np.save(d / "memb.npy", rng.random((N, NB)) < 0.15)

    def run(threads):
        env = dict(os.environ, **{v: str(threads) for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                                                              "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
                                                              "NUMEXPR_NUM_THREADS")})
        out = d / f"bm_{threads}.npy"
        r = subprocess.run([sys.executable, "-c", BLAS_CHILD, str(d), str(out)], env=env, capture_output=True,
                           text=True, cwd=str(REPO))
        assert r.returncode == 0, r.stderr
        return np.load(out)

    got = [run(t) for t in (1, 2, 4)]
    for bm in got[1:]:
        assert np.array_equal(bm, got[0]), f"{int((bm != got[0]).sum())} bed_mass cells move with the BLAS threads"


# ---------------------------------------------------------------------------------------------------- report-only tables

def test_background_flags_and_pool_labels(P):
    rng = np.random.default_rng(0)
    G, K = 200, 10
    Bm = rng.uniform(50, 100, (G, K))                     # every gene common and shared
    Bm[:20] = 0.01; Bm[:20, 3] = 1.0                      # factor 3 owns all 20 rarest genes: the catch-all
    Bm[18:20, 5] = 5.0                                    # factor 5 owns two rare genes: under the bar
    t, bar = hc.background_flags(Bm, list(range(K)), P=P)
    assert bar == max(pv("bg_min"), pv("bg_fold") * 20 / K) == 8.0
    assert t.set_index("factor").rare_genes_owned[3] == 18 and t.set_index("factor").rare_genes_owned[5] == 2
    assert list(t.factor[t.background_flag]) == [3]
    pools = pd.DataFrame(dict(program=[1, 2, 3, 4], hex=[400, 400, 25, 400], null_max_over_observed=[0.05, 0.12, 0.01, 0.31]))
    home = pd.DataFrame(dict(factor=[1, 2], kept=[True, False]))
    lab = hc.pool_labels(pools, home, t, 0.20, 20, P=P).set_index("program")
    assert list(lab.kind) == ["structure_fragments", "dispersed", "dispersed", "dispersed"]
    assert list(lab.borderline) == [False, True, True, False]   # 0.12 in [0.10, 0.30); 25 hexagons < 30; 0.31 out
    assert list(lab.background_flag) == [False, False, True, False]


def test_region_composition(P):
    tm = pd.DataFrame(dict(factor=[0, 1, 2, 0, 1, 2, 1], bed=["P0"] * 3 + ["P1"] * 3 + ["T1"],
                           mass=[50., 30., 20., 10., 10., 80., 5.], residency=0.0,
                           enrichment=[1.0, 3.0, 2.5, 1.0, 0.5, 4.0, 9.0]))
    r = hc.region_composition(tm, P=P).set_index("region")
    assert list(r.index) == ["P0", "P1"]                         # peel regions only
    assert r.suggested["P0"] == "1:0.30 2:0.20"                  # F0 leads by share but is not enriched
    assert r.suggested["P1"] == "2:0.80" and abs(r.top_share["P1"] - 0.8) < 1e-12


def test_home_reference():
    """reference 'section' is the bed's sections; 'remainder' = the bed's sections minus the bed itself."""
    c = dict(beds=["L1"], bedtot=np.array([80.0]), bed_mass=np.array([[40.0, 40.0]]),
             sect_tot=np.array([100.0, 100.0]), sect_mass=np.array([[60.0, 40.0], [100.0, 0.0]]),
             bedtot_s=np.array([[80.0, 0.0]]), nhex_s=np.array([[8.0, 0.0]]))
    sec = hc.theta_mass_table(c).set_index("factor").enrichment
    rem = hc.theta_mass_table(c, "remainder").set_index("factor").enrichment
    assert abs(sec[1] - (40 / 80) / (40 / 100)) < 1e-9          # 1.25: capped by the bed filling its own section
    assert np.isnan(rem[1])                                     # none of program 1 outside the bed: no reference
    assert abs(rem[0] - (40 / 80) / (20 / 20)) < 1e-9           # program 0: 0.5 against the remainder's 1.0


# ---------------------------------------------------------------------------------------------------- presence rule v1

def _v1_world(NB=3, F=200, seed=0):
    """Arrays for presence_v1: every gene ~1x in every bed (so random cores fail), ten rare probes at ~1x, 20 abundance
    bins of 10 features, 100 molecules of every gene in every bed, above the floor everywhere."""
    rng = np.random.default_rng(seed)
    comp = np.exp(rng.normal(0, 0.1, (NB, F)))
    w = dict(comp=comp, mph=np.ones((NB, F)), raw=comp.copy(), nm=np.zeros((NB, F), bool), dens=np.ones((NB, F)),
             bedgene=np.full((NB, F), 100.0), total=np.arange(F, dtype=float) + 1)
    w["dens"][:, -10:] = 0.001                                    # rare: under 0.005 mol / hex at floor 0.05
    return w


def _v1_run(w, cores, share, P, mass=None):
    NB, F = w["comp"].shape
    K = max(cores) + 1
    bm = np.ones((NB, K)) if mass is None else mass
    core = {k: (np.array(ix), np.array(ix), np.full(len(ix), 1.0 / len(ix)), [f"g{i}" for i in ix]) for k, ix in cores.items()}
    acc = lambda b, k: np.full(F, 100.0 * share[b], np.float32)
    return hc.presence_v1(w["comp"], w["mph"], w["raw"], w["nm"], w["dens"], w["bedgene"], bm, core, w["total"], 0.05,
                          acc, P=P)


def test_v1_region_line(P):
    """The capped line: per bed and abundance bin, min(3, max(1.5, q95 fold of the bin's measurable genes)); a bin with
    no measurable gene in a bed has no region line (3x)."""
    gbin, members = hc.abundance_bins(np.arange(200, dtype=float)[::-1], P=P)
    assert len(members) == 20 and all(len(m) == 10 for m in members) and gbin[0] == 19 and gbin[199] == 0
    comp = np.ones((4, 200)); nm = np.zeros((4, 200), bool)
    comp[0, gbin == 3] = np.linspace(1.0, 2.0, 10)
    comp[1, gbin == 3] = 1.2
    comp[2, gbin == 3] = 9.0
    nm[3, gbin == 3] = True
    L = hc.region_line(comp, nm, gbin, P=P)
    want = np.quantile(np.linspace(1.0, 2.0, 10), 0.95)
    assert np.allclose(L[0, gbin == 3], want) and np.allclose(L[1, gbin == 3], 1.5) and np.allclose(L[2, gbin == 3], 3.0) \
        and np.allclose(L[3, gbin == 3], 3.0), L[:, gbin == 3][:, 0]
    assert np.allclose(L[:, gbin == 4], 1.5)
    # a core gene at 2.5x where its bin's q95 is ~2: passes the capped line; middle at a fixed 3x line
    w = _v1_world(NB=1)
    gb, _ = hc.abundance_bins(w["total"], P=P)
    idx = [int(np.flatnonzero(gb == j)[0]) for j in (2, 6, 10, 14)]
    for i in idx:
        w["comp"][0, gb == gb[i]] = np.linspace(1.0, 2.0, 10)
        w["comp"][0, i] = 2.5
    w["raw"] = w["comp"].copy()
    capped = _v1_run(w, {0: idx}, [0.8], P)[0][(0, 0)]
    assert set(t.split(":")[1].split("@")[0] for t in capped["v1_genes"].split(";")) == {"pass"} and capped["v1_vote"]
    assert all(float(t.split("@")[1]) < 3 for t in capped["v1_genes"].split(";")), "the per-gene line is written"
    fixed = hc.v1_bands(w["comp"], w["mph"], w["raw"], w["nm"], pv("record_pass_line"), 0.05, pv("fail_fold"))
    assert set(fixed[0, idx].tolist()) == {4}                     # middle at 3x


def test_v1_vote_null_credit(P):
    """Bed 0: core 10x, credited 80 % -> program supported. Bed 1: core ~1x -> no qualifying core evidence. Bed 2:
    core 10x credited 20 % -> genes only. Bed 3: every gene 10x but the rare probes -> random cores pass too -> genes
    only, never supported."""
    w = _v1_world(NB=4)
    core = [5, 25, 45, 65]
    w["comp"][0, core] = 10; w["comp"][2, core] = 10; w["comp"][3, :-10] = 10
    w["raw"] = w["comp"].copy()
    out, summ = _v1_run(w, {0: core}, [0.8, 0.8, 0.2, 0.8], P)
    lab = {b: out[(0, b)]["presence_v1"] for b in range(4)}
    assert lab == {0: "program supported", 1: "no qualifying core evidence", 2: "genes only", 3: "genes only"}, lab
    assert out[(0, 0)]["v1_null_q"] < pv("v1_alpha") and out[(0, 0)]["v1_ndraw"] == hc.V1_N2, out[(0, 0)]
    assert out[(0, 3)]["v1_vote"] and out[(0, 3)]["v1_null_p"] > 0.5 and out[(0, 3)]["v1_bg_pass"]
    assert out[(0, 2)]["evidence_genes"] == "g5,g25,g45,g65" and abs(out[(0, 2)]["v1_credit"] - 0.2) < 1e-6
    assert out[(0, 1)]["evidence_genes"] == "" and np.isnan(out[(0, 1)]["v1_credit"])
    m = np.ones((4, 1)); m[1, 0] = 0
    out2, _ = _v1_run(w, {0: core}, [0.8, 0.8, 0.2, 0.8], P, mass=m)
    assert (0, 1) not in out2 and out2[(0, 0)]["presence_v1"] == "program supported"
    assert np.allclose(stats.bh(np.array([0.001, 0.01, 0.03, 0.5, 1.0])), [0.005, 0.025, 0.05, 0.625, 1.0])
    # a core filling its whole abundance bin has no null to draw: that pair fails the null; the run's BH is untouched
    full = list(range(30, 40))
    w["comp"][0, full] = 10
    w["raw"] = w["comp"].copy()
    out3, summ3 = _v1_run(w, {0: core, 1: full}, [0.8, 0.8, 0.2, 0.8], P)
    assert summ3["null_undrawable"] == 2 and np.isnan(out3[(1, 0)]["v1_null_p"]) and out3[(1, 0)]["v1_vote"], summ3
    assert out3[(1, 0)]["presence_v1"] == "genes only" and out3[(1, 0)]["v1_null_q"] == 1.0
    assert out3[(0, 0)]["presence_v1"] == "program supported" and out3[(0, 0)]["v1_null_q"] < pv("v1_alpha")
    with pytest.raises(ValueError, match="NaN"):
        stats.bh(np.array([0.001, 0.5, np.nan]))
    w["nm"][:, core] = True                                       # every core gene unmeasurable -> unassessable
    assert _v1_run(w, {0: core}, [0.8] * 4, P)[0][(0, 0)]["presence_v1"] == "unassessable"


def test_v1_bh_positive_mass_universe(P):
    """BH runs over the (core factor, bed) pairs with factor mass only: a zero-mass bed leaves the denominator."""
    w = _v1_world(NB=4)
    core = [5, 25, 45, 65]
    w["comp"][0, core] = 10; w["comp"][2, core] = 10
    w["raw"] = w["comp"].copy()
    share = [0.8, 0.8, 0.2, 0.8]
    full, _ = _v1_run(w, {0: core}, share, P)
    m = np.ones((4, 1)); m[1, 0] = 0
    part, _ = _v1_run(w, {0: core}, share, P, mass=m)
    assert (0, 1) not in part
    Pv = lambda out, beds: np.array([out[(0, b)]["v1_null_p"] if out[(0, b)]["v1_vote"] else 1.0 for b in beds])
    assert np.allclose(Pv(full, [0, 2, 3]), Pv(part, [0, 2, 3]))
    q_all = stats.bh(Pv(full, range(4))); q_pos = stats.bh(Pv(part, [0, 2, 3]))
    assert np.allclose([full[(0, b)]["v1_null_q"] for b in range(4)], q_all)
    assert np.allclose([part[(0, b)]["v1_null_q"] for b in (0, 2, 3)], q_pos)
    assert np.isclose(part[(0, 0)]["v1_null_q"] / full[(0, 0)]["v1_null_q"], 3 / 4)
    m2 = np.ones((4, 2)); m2[1:, 1] = 0
    two, _ = _v1_run(w, {0: core, 1: [7, 27, 47, 67]}, share, P, mass=m2)
    p_all = np.r_[Pv(two, range(4)), [two[(1, 0)]["v1_null_p"] if two[(1, 0)]["v1_vote"] else 1.0]]
    assert np.allclose([two[(0, b)]["v1_null_q"] for b in range(4)] + [two[(1, 0)]["v1_null_q"]], stats.bh(p_all))


def test_v1_background(P):
    """Rare probes at 8x and core genes at 10x -> 1.25x after the background: the vote passes, the background check
    fails -> no qualifying core evidence."""
    w = _v1_world(NB=2)
    core = [5, 25, 45, 65]
    w["comp"][:, core] = 10; w["comp"][1, -10:] = 8
    w["raw"] = w["comp"].copy()
    bfl = hc.background_floor(w["comp"], w["dens"], 0.05, P=P)
    assert bfl[0] == 1.0 and abs(bfl[1] - 8) < 1e-12, bfl
    out, _ = _v1_run(w, {0: core}, [0.8, 0.8], P)
    assert out[(0, 0)]["presence_v1"] == "program supported" and out[(0, 0)]["v1_bg_pass"]
    r = out[(0, 1)]
    assert r["v1_vote"] and not r["v1_bg_pass"] and r["presence_v1"] == "no qualifying core evidence" and r["evidence_genes"] == ""
    w["dens"][:, :5] = 0.01                                      # the rare-probe set scales with the floor
    assert np.isnan(hc.background_floor(np.full((1, 200), np.nan), w["dens"][:1], 0.05, P=P)[0])
    assert (w["dens"][0] < pv("v1_rare_rate") * 0.5 / pv("floor_mol_per_hex")).sum() == 15


def test_v1_small_core(P):
    """Small cores (1-2 measurable genes) skip the null: both genes must pass (one-gene pairs never qualify); the
    exception is withdrawn for the whole run when the admitted pairs' expected chance share exceeds v1_chance."""
    w = _v1_world(NB=2)
    two, one = [7, 27, 47], [9, 29]
    w["nm"][:, [47, 29]] = True
    w["comp"][0, [7, 27, 9]] = 10
    w["raw"] = w["comp"].copy()
    out, summ = _v1_run(w, {0: two, 1: one}, [0.8, 0.8], P)
    assert out[(0, 0)]["presence_v1"] == "program supported" and out[(0, 0)]["small_core"] == 1, out[(0, 0)]
    assert out[(0, 0)]["v1_p_chance"] == 0.0 and summ["small_core_exception"] == "kept" and summ["small_core_admitted"] == 1
    assert out[(1, 0)]["v1_vote"] and out[(1, 0)]["presence_v1"] == "genes only" and out[(1, 0)]["small_core"] == 0
    w["comp"][1, :-10] = 10
    w["raw"] = w["comp"].copy()
    out, summ = _v1_run(w, {0: two, 1: one}, [0.8, 0.8], P)
    assert summ["small_core_exception"] == "withdrawn" and summ["small_core_admitted"] == 2, summ
    assert out[(0, 0)]["presence_v1"] == "genes only" and out[(0, 1)]["presence_v1"] == "genes only"


# ---------------------------------------------------------------------------------------------------- Parameter files

def test_params_required(tmp_path):
    """No Parameter file: every step refuses (exit 4, params.ParamsRequired naming home_check.<key>) before any work
    and writes nothing; units_per_um alone has a stated convention (Catalog micrometres)."""
    d = tmp_path / "s"
    synth(d)
    hc.run_beds(d / "thin_units.tsv", d / "thin_assignments.tsv", d / "beds.npz", rows=d / "peel_rows.npz",
                hex_path=d / "hex.txt")                           # the claim needs no gate value
    with pytest.raises(params.ParamsRequired, match="home_check.res_bar") as e:
        hc.run_census(d, MODEL, d / "beds.npz", d / "census", peel_rows=d / "peel_rows.npz", sections="none")
    assert isinstance(e.value, UserFixableError) and not (d / "census").exists()
    for fn, a in ((hc.nominate, (pd.DataFrame(columns=["factor", "bed", "residency", "enrichment"]), [])),
                  (hc.artifact_a, (np.ones((3, 2)), ["a", "b", "c"])), (hc.specificity, (np.ones((3, 2)),)),
                  (hc.background_flags, (np.ones((3, 2)), [0, 1])), (hc.exact_rare, (None,)),
                  (hc.region_composition, (pd.DataFrame(columns=["factor", "bed", "mass", "enrichment"]),))):
        with pytest.raises(params.ParamsRequired, match="home_check."):
            fn(*a)
    partial = dict(PUP)
    del partial["v1_alpha"]
    hc.run_census(d, MODEL, d / "beds.npz", d / "census", peel_rows=d / "peel_rows.npz",
                  peel_beds=d / "peel_beds.tsv", sections="none", P=partial)
    with pytest.raises(params.ParamsRequired, match="home_check.v1_alpha"):
        hc.run_verdicts(d / "census", d / "v", P=partial)
    assert not (d / "v").exists(), "a refused verdict step writes nothing"
    with pytest.raises(params.ParamsRequired, match="sections.hexagon_gap_um"):
        hc.run_census(d, MODEL, d / "beds.npz", d / "c2", sections="auto", P=dict(PUP))
    assert hc.units_per_um(None, None) == 1.0 and hc.units_per_um(3, None) == 3.0
    assert hc.units_per_um(None, dict(units_per_um=2.0)) == 2.0
