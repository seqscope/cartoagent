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

Ported from the earlier analysis code and tests/test_home_reference.py; the pre-v1 '3x' replay cases, the
identity switches (A23 / A24a off) and the identity harness (equiv_home_check.py) are not ported.

The tests that cartoagent's copy shares with lite (the verdicts, the reference, v1 background and votes, region
composition, the pipeline) run in lite/tests/test_home_check.py; the tests here cover what cartoagent adds: its
Parameter file (exit 4 for a missing value), the census with sections and attribution, the exact rare-gene test and
the theta source.
"""
import json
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

# The home_check values the earlier analysis's tests were written for (its pup_xenium5k profile). Test fixtures only: the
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
    doc["home_check"]["res_bar"] = {"value": 0.01, "class": "INHERITED", "source": "the earlier pup_xenium5k"}
    path = d / "params.yaml"
    path.write_text(yaml.safe_dump(doc))
    return params.load(path)


# ---------------------------------------------------------------------------------------------------- the synthetic Sample

def synth(d, K=6, n=60, seed=7, extra_section=False, rare=False, provenance=True):
    """A fit prep directory d (hex.txt, hex.json, hex.feature.stats.tsv, <MODEL>.results.tsv, <MODEL>.model.tsv) plus
    peel_rows.npz, peel_beds.tsv, thin_units.tsv, thin_assignments.tsv, coarse_family.tsv, declared.tsv, noise.tsv.
    The random draws are the earlier analysis's synth() in the same order, so the molecules are the same. The results file drops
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


# ---------------------------------------------------------------------------------------------------- beds and home table

# ---------------------------------------------------------------------------------------------------- the pipeline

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


def test_a24_exact_declared_floor(rare, P, tmp_path):
    """The exact test does not depend on the floor: the declared-floor sensitivity (pitch 12 um) keeps T6 GENUINE."""
    vs, _, _ = run_all(rare["d"], tmp_path / "v12", P, census=False, rho_check=False, pitch_um=12.0)
    assert vs.set_index(["factor", "bed"]).loc[(6, "T6"), "verdict_declared_floor"] == "GENUINE"
    assert "verdict_declared_floor" not in rare["vd"].columns          # at 18 um the two floors are one


# ---------------------------------------------------------------------------------------------------- report-only tables

# ---------------------------------------------------------------------------------------------------- presence rule v1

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
