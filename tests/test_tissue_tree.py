"""cartoagent.tissue.tree on synthetic data (offline; numpy default_rng with fixed seeds).

Ported from the earlier analysis code (13 tests) with the earlier `pup_xenium5k` profile replaced by a
Parameter file written here (the profile's tree_regions values plus the kit gap-rule keys and peel.dense_frac, marked
INHERITED); no dataset values ship in the package. The tree_route checks are rewritten against run_tree's output
contract (the pipeline does the config rewriting): files, chosen-lambda lookup, region files in hex-file order, one
seed, refusals before any output, NO-CLEAN-CUT as a result, exit 3 with choices, determinism.

The algorithm (ward_tree, prune_path, sym_match, class_cut, consensus alignment, choose_lambda, build on two
sections) is tested in lite (lite/tests/test_tree_regions.py); the tests here cover run_tree's contract, its
refusals and the Parameter file (exit 4 for a missing value).
"""
import json
import os

import numpy as np
import pytest

from cartoagent import hexgrid, params as PM
from cartoagent.errors import UserFixableError
from cartoagent.tissue import tree as TR

QUIET = lambda m: None  # noqa: E731
NB, BS, PITCH, KF, NT = 6, 9, 18.0, 25, 24       # blocks per side, hexagons per block side, pitch, factors, tissues
NG = 60                                          # tissue genes g0..g59; then the technical genes
TECH = ["Rpl1", "Rpl2", "Rpl3", "Rps1", "Rps2", "mt-Co1", "mt-Nd1", "Rplp9"]

SRC = "the earlier analysis code (test fixture, not a cartoagent default)"
import copy  # noqa: E402

from helpers.tissue import TREE_PUP  # noqa: E402  (shared with the other tissue tests)

PUP_VALUES = {
    "tree_regions": copy.deepcopy(TREE_PUP),
    "kit": {"band": [0.50, 0.999], "band_min": 20, "gap_sides_frac": 0.05, "gap_ratio": 5.0},
    "peel": {"dense_frac": 0.0678},
}
GAP = dict(band=(0.50, 0.999), band_min=20, gap_sides_frac=0.05, gap_ratio=5.0)


def write_params(path, values=PUP_VALUES, drop=()):
    doc = {m: {k: {"value": v, "class": "INHERITED", "source": SRC} for k, v in keys.items() if f"{m}.{k}" not in drop
               and k not in drop}
           for m, keys in values.items()}
    with open(path, "w") as fh:
        json.dump(doc, fh)
    return str(path)


@pytest.fixture(scope="module")
def pup(tmp_path_factory):
    return PM.load(write_params(tmp_path_factory.mktemp("params") / "pup.json"))


@pytest.fixture(scope="module")
def PS(pup):
    return TR.settings(pup)


@pytest.fixture(scope="module")
def TECHS(pup):
    return TR.tech_settings(pup)


def lattice(n, pitch=PITCH):
    ii, jj = (a.ravel() for a in np.meshgrid(np.arange(n), np.arange(n)))
    return (ii + 0.5 * (jj % 2)) * pitch, jj * pitch * np.sqrt(3) / 2, ii, jj


# ------------------------------------------------------------------ ward_tree --------------------------------------
# ------------------------------------------------------------------ prune_path -------------------------------------
# ------------------------------------------------------------------ sym_match / rand_index ---------------------------
# ------------------------------------------------------------------ class_cut ----------------------------------------
def test_gap_rule_hand_case():
    """The kit gap rule on a hand-built nearest-neighbour list: a wide gap between 0.95 and 0.70 with even spacing
    elsewhere is the cut; fewer than band_min regions in the band is no cut."""
    pv = np.r_[np.linspace(0.99, 0.95, 20), np.linspace(0.70, 0.60, 20)]
    cut = TR.gap_rule(pv, GAP)
    assert cut is not None and abs(cut - (0.95 + 0.70) / 2) < 1e-12
    assert TR.gap_rule(pv[:10], GAP) is None
    assert TR.band_count(pv, GAP) == 40 and TR.band_count(np.r_[pv, 0.2, 1.0], GAP) == 40


# ------------------------------------------------------------------ consensus ----------------------------------------
# ------------------------------------------------------------------ harmonize ----------------------------------------
# ------------------------------------------------------------------ the synthetic slide -----------------------------
def write_slide(d, seed=0, copies=2, drop_seed3=0.0, seeds=(1, 2, 3)):
    """Offset copies of a 6 x 6-block slide (BS x BS hexagons per block) as a `fit prep` directory (hex.txt, hex.json,
    hex.feature.stats.tsv through hexgrid.write_hex, hex-file order = lattice order) plus K = 25 seed fits
    k25_s<s>.results.tsv / .model.tsv. Tissue t: factor t (posteriors) and 8 marker genes (counts). Factor 24 is
    technical: its model's top genes are TECH, and only the second copy uses it. The hex rows sit 0.3 pitch off the
    result rows (the join tolerance). -> dict(tis, copy, markers, feats, x, y)."""
    os.makedirs(d, exist_ok=True)
    rng = np.random.default_rng(seed)
    n = NB * BS
    x, y, ii, jj = lattice(n)
    blk = (jj // BS) * NB + ii // BS
    bi, bj = np.arange(NB * NB) % NB, np.arange(NB * NB) // NB
    while True:                                                       # a two-block tissue's blocks never touch
        tis_of_blk = rng.permutation(np.r_[np.repeat(np.arange(12), 2), np.arange(12, NT)])
        same = (tis_of_blk[:, None] == tis_of_blk[None, :]) & ~np.eye(NB * NB, dtype=bool)
        touch = (np.abs(bi[:, None] - bi[None, :]) <= 1) & (np.abs(bj[:, None] - bj[None, :]) <= 1)
        if not (same & touch).any():
            break
    feats = [f"g{g}" for g in range(NG)] + TECH
    F = len(feats)
    markers = np.vstack([rng.choice(NG, 8, replace=False) for _ in range(NT)])
    gprof = np.full((NT, F), 1.0)
    gprof[:, NG:] = 0.2
    for t in range(NT):
        gprof[t, markers[t]] += 6.0
    gprof /= gprof.sum(1, keepdims=True)
    theta = np.ones((NT, KF)) + 20 * np.eye(NT, KF)
    theta[:, NT] = 1e-3
    X, Y, TIS, CP, POST, CNT = [], [], [], [], [], []
    jit = np.exp(rng.normal(0, 0.12, (NB * NB, KF)))
    for c in range(copies):
        th = theta[tis_of_blk[blk]] * jit[blk]
        if c == 1:
            th[:, NT] = 0.35 * th[:, :NT].sum(1) / (1 - 0.35)           # the technical factor: 35 % of copy-2 rows
        p = th * np.exp(rng.normal(0, 0.05, th.shape))
        POST.append(p / p.sum(1, keepdims=True))
        CNT.append(rng.poisson(gprof[tis_of_blk[blk]] * 60))
        X.append(x + c * (n * PITCH + 600.0))
        Y.append(y)
        TIS.append(tis_of_blk[blk])
        CP.append(np.full(len(x), c))
    x, y, tis, cp, post, cnt = (np.concatenate(v) for v in (X, Y, TIS, CP, POST, CNT))
    assert cnt.sum(1).min() > 0
    keys = np.array([f"{i:08x}" for i in range(len(x))], dtype=object)
    paths = hexgrid.prep_paths(d)
    order = hexgrid.write_hex(paths["hex"], x + 0.3 * PITCH, y, cnt, feats, PITCH, keys=keys, sort_keys=False)
    assert np.array_equal(order, np.arange(len(x)))
    beta = np.full((F, KF), 0.5)
    beta[:, :NT] = gprof.T * 1000
    beta[NG:, NT] = 1000.0
    dropped = np.arange(len(x)) % 199 == 5                             # punkst drops a few rows
    for s in seeds:
        pm = np.arange(KF) if s == 1 else rng.permutation(KF)         # seed-s column pm[j] holds seed-1 factor j
        Ps = np.zeros_like(post)
        Ps[:, pm] = post * np.exp(rng.normal(0, 0.02, post.shape))
        Ps /= Ps.sum(1, keepdims=True)
        Bs = np.zeros_like(beta)
        Bs[:, pm] = beta * np.exp(rng.normal(0, 0.02, beta.shape))
        drop = dropped | ((rng.random(len(x)) < drop_seed3) if s == 3 else False)
        keep = ~drop
        hexgrid.write_results(f"{d}/k25_s{s}.results.tsv", keys[keep], x[keep], y[keep], Ps[keep], prob_decimals=5)
        hexgrid.write_model(f"{d}/k25_s{s}.model.tsv", feats, Bs, digits=8)
    np.savez(f"{d}/sections.npz", x=x + 0.3 * PITCH, y=y, section=cp)
    return dict(tis=tis, copy=cp, markers=markers, feats=feats, x=x, y=y)


def seed_files(d, seeds=(1, 2, 3)):
    return [f"{d}/k25_s{s}.results.tsv" for s in seeds], [f"{d}/k25_s{s}.model.tsv" for s in seeds]


def build(d, out, params, **kw):
    kw.setdefault("min_classes", 20)
    res, mod = seed_files(d, kw.pop("seeds", (1, 2, 3)))
    return TR.build(f"{d}/hex.txt", f"{d}/hex.feature.stats.tsv", res, mod, kw.pop("sections", f"{d}/sections.npz"),
                    PITCH, out, params, k=KF, log=QUIET, **kw)


@pytest.fixture(scope="module")
def slide(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("slide"))
    return d, write_slide(d)


@pytest.fixture(scope="module")
def built(slide, pup):
    d, S = slide
    return build(d, f"{d}/tree", pup)


def test_no_params(slide, tmp_path, pup, TECHS):
    """No Parameter file: build refuses (ParamsRequired, exit 4, naming tree_regions.<key>) before writing anything; a
    Parameter file with every required key but no technical gene names runs and says UNMEASURED."""
    d, _ = slide
    for prm in (None, PM.Params.none()):
        with pytest.raises(PM.ParamsRequired) as ei:
            build(d, str(tmp_path / "noprm"), prm)
        assert "tree_regions." in str(ei.value) and "--params" in str(ei.value) and ei.value.exit_code == 4
    assert not os.path.exists(tmp_path / "noprm"), "a refused build wrote its output directory"
    notech = PM.load(write_params(tmp_path / "notech.json", drop=("tech_genes", "tech_extra", "tech_top",
                                                                    "tech_min_hits", "tech_section_share",
                                                                    "tech_section_enrich")))
    r = build(d, str(tmp_path / "tree_notech"), notech)
    rep = json.load(open(r["report"]))
    assert r["excluded_factors"] == [] and rep["excluded_factors"] == []
    assert rep["technical_status"].startswith("UNMEASURED")
    assert rep["settings"]["tech_regex"] == "UNMEASURED" and rep["settings"]["tech_extra"] == "UNMEASURED"
    assert any(g["key"] == "tech_genes" and g["origin"] == "unmeasured" for g in rep["gates"])
    assert PM.is_unmeasured(TR.tech_settings(notech))
    assert PM.is_unmeasured(TR.tech_settings(notech, extra=[])), "an empty gene list is UNMEASURED, not 'none found'"
    assert PM.is_unmeasured(TR.tech_settings(None, extra=[]))
    with pytest.raises(TR.TreeError, match="list of gene names"):
        TR.tech_settings(pup, extra="Gm42418")
    with pytest.raises(PM.ParamsRequired, match="tree_regions.tech_top"):
        TR.tech_settings(notech, extra=["Rpl1"])
    assert TR.tech_settings(pup, extra=None)["extra"] == () and TR.tech_settings(pup)["extra"] == TECHS["extra"] != ()
    assert TR.tech_settings(pup, extra=None)["regex"] == TECHS["regex"]
    # declared technical names that match no gene of the model -> UNMEASURED, not "none"
    r8 = build(d, str(tmp_path / "tree_nomatch"), pup, tech_regex="^ZZZ_no_such_gene", tech_extra=["no_such_gene"])
    rep8 = json.load(open(r8["report"]))
    assert r8["excluded_factors"] == [] and rep8["technical_status"].startswith("UNMEASURED")
    assert "match none of the model" in rep8["technical_status"]
    assert rep8["settings"]["tech_regex"] == "^ZZZ_no_such_gene" and rep8["settings"]["tech_extra"] == ["no_such_gene"]


def test_unmeasured_still_renormalises(tmp_path, pup, monkeypatch):
    """UNMEASURED still renormalises the consensus rows (a row seed 3 lacks has 2/3 of the mass otherwise)."""
    d1 = str(tmp_path / "slide_miss3")
    write_slide(d1, seed=2, copies=1, drop_seed3=0.003)
    seen, orig = [], TR.section_trees
    monkeypatch.setattr(TR, "section_trees", lambda C, *a, **k: (seen.append(np.asarray(C)), orig(C, *a, **k))[1])
    build(d1, f"{d1}/tree_nomatch", pup, tech_regex="^ZZZ_no_such_gene", tech_extra=["no_such_gene"],
          sections=None, min_classes=1)
    s = seen[0].sum(1)
    bad = (s > 0) & (np.abs(s - 1) > 1e-3)
    assert not bad.any(), f"{int(bad.sum())} unnormalised consensus rows, e.g. {s[bad][:3]}"
    assert (np.abs(s - 1) <= 1e-3).sum() > 0.98 * len(s)


# ------------------------------------------------------------------ run_tree: the pipeline contract ----------------
def make_kit(kit_dir, results, relative=False):
    os.makedirs(kit_dir, exist_ok=True)
    with open(f"{kit_dir}/seeds.tsv", "w") as fh:
        fh.write("role\tpath\tbytes\tmd5\n")
        for i, r in enumerate(results):
            p = os.path.relpath(r, kit_dir) if relative else os.path.abspath(r)
            fh.write(f"{'reference' if i == 0 else 'other'}\t{p}\t{os.path.getsize(r)}\t-\n")
    return kit_dir


def chosen_files(d):
    """What the pipeline reads (tree_route._chosen_files): tree_report.json's chosen_lam, its region files and its one
    lambda_path.tsv row."""
    rep = json.load(open(os.path.join(d, "tree_report.json")))
    lam = float(rep["chosen_lam"])
    tag = TR.lam_tag(lam)
    rows, beds = (os.path.join(d, f"tree_{tag}_{s}") for s in ("rows.npz", "beds.tsv"))
    assert os.path.isfile(rows) and os.path.isfile(beds)
    lp = [ln.rstrip("\n").split("\t") for ln in open(os.path.join(d, "lambda_path.tsv"))]
    hit = [dict(zip(lp[0], ln)) for ln in lp[1:] if np.isclose(float(ln[0]), lam, rtol=1e-5, atol=0)]
    assert len(hit) == 1, f"the chosen lambda {lam:g} is on {len(hit)} rows of lambda_path.tsv"
    return lam, rows, beds, hit[0], rep


def test_run_tree_contract(slide, tmp_path, pup):
    d, S = slide
    res, _ = seed_files(d)
    kit = make_kit(str(tmp_path / "td" / "kit"), res, relative=True)
    r = TR.run_tree(d, kit, pup, sections=f"{d}/sections.npz", min_classes=20, k=KF, log=QUIET)
    out = str(tmp_path / "td" / "tree")
    assert r["out"] == out and r["outcome"] == "chosen" and r["seeds"][0][1].endswith("k25_s1.model.tsv")
    lam, rows, beds, row, rep = chosen_files(out)
    assert lam == r["lam"] and rows == r["rows"] and beds == r["beds"]
    assert rep["files"][rep["chosen_tag"]]["rows"] == rows and int(row["classes"]) == r["classes"] >= 20
    assert row["status"] == rep["chosen_status"] and row["rule"] == rep["cut_rule"]["rule"]
    assert abs(rep["settings"]["lattice_um"] - PITCH) < 1e-9, "the pitch comes from hex.json"
    # the regions contract: every hex row in hex-file order; every bed listed; every stable bed has rows
    _, hx, hy, _ = TR.read_hex_index(f"{d}/hex.txt")
    z = np.load(rows)
    assert len(z["bed"]) == len(hx) and np.allclose(z["x"], hx, atol=1e-2) and np.allclose(z["y"], hy, atol=1e-2)
    listed = [int(ln.split("\t", 1)[0]) for ln in open(beds).read().splitlines()[1:]]
    assert set(np.unique(z["bed"][z["bed"] >= 0]).tolist()) == set(listed)
    assert all((z["bed"] == b).sum() > 0 for b in listed)
    # same classes as build() on the same inputs; provenance with the gates
    b0 = np.load(TR.build(f"{d}/hex.txt", f"{d}/hex.feature.stats.tsv", *seed_files(d), f"{d}/sections.npz", PITCH,
                          str(tmp_path / "direct"), pup, k=KF, min_classes=20, log=QUIET)["rows"])["bed"]
    assert np.array_equal(b0, z["bed"])
    prov = json.load(open(r["provenance"]))
    assert prov["outputs"] and any(g["key"] == "min_classes" and g["origin"] == "flag" for g in prov["params"]["gates"])
    assert any(g["key"] == "lams_logspace" and g["origin"] == "params-file" for g in prov["params"]["gates"])
    # a second run into the same directory gives the same files (deterministic)
    r2 = TR.run_tree(d, kit, pup, sections=f"{d}/sections.npz", min_classes=20, k=KF, log=QUIET)
    assert r2["lam"] == r["lam"] and np.array_equal(np.load(r2["rows"])["bed"], z["bed"])


def test_run_tree_one_seed(slide, tmp_path, pup):
    d, _ = slide
    res, mod = seed_files(d, (1,))
    kit = make_kit(str(tmp_path / "kit1"), res)
    r = TR.run_tree(d, kit, pup, out=str(tmp_path / "tree1"), sections=f"{d}/sections.npz", min_classes=20, k=KF,
                    log=QUIET)
    rep = json.load(open(r["report"]))
    assert rep["seed_alignment"] == TR.NOT_MEASURED_ONE_SEED and rep["n_seeds"] == 1
    assert r["outcome"] == "chosen" and r["classes"] >= 20 and r["excluded_factors"] == [NT]
    # explicit seeds override the kit's list
    r2 = TR.run_tree(d, str(tmp_path / "no_kit_here"), pup, out=str(tmp_path / "tree1b"), seeds=list(zip(res, mod)),
                     sections=f"{d}/sections.npz", min_classes=20, k=KF, log=QUIET, provenance=False)
    assert r2["lam"] == r["lam"] and "provenance" not in r2


def test_run_tree_refusals(slide, tmp_path, pup):
    d, _ = slide
    res, _ = seed_files(d)
    kit = make_kit(str(tmp_path / "a" / "kit"), res)
    # a missing value exits 4 before any directory is written
    with pytest.raises(PM.ParamsRequired) as ei:
        TR.run_tree(d, kit, None, log=QUIET)
    assert ei.value.exit_code == 4
    nokit = PM.load(write_params(tmp_path / "nogap.json", drop=("kit.gap_ratio",)))
    with pytest.raises(PM.ParamsRequired, match="kit.gap_ratio"):
        TR.run_tree(d, kit, nokit, log=QUIET)
    nomc = PM.load(write_params(tmp_path / "nomc.json", drop=("min_classes",)))
    with pytest.raises(PM.ParamsRequired, match="tree_regions.min_classes.*--min-classes"):
        TR.run_tree(d, kit, nomc, sections=f"{d}/sections.npz", log=QUIET)
    assert not os.path.exists(tmp_path / "a" / "tree")
    # no seeds.tsv; a prep directory without hex.json; target_classes with a fixed lambda
    with pytest.raises(TR.TreeError, match="seeds.tsv") as ei:
        TR.run_tree(d, str(tmp_path / "empty_kit"), pup, log=QUIET)
    assert isinstance(ei.value, UserFixableError) and ei.value.exit_code == 4
    with pytest.raises(TR.TreeError, match="missing from the prep directory"):
        TR.run_tree(str(tmp_path), kit, pup, log=QUIET)
    with pytest.raises(TR.TreeError, match="needs lam='auto'"):
        TR.run_tree(d, kit, pup, lam=100, target_classes=10, log=QUIET)
    # a declared K (tree_regions.k) that is not the seeds' K refuses; without one, seed 1's K is used
    with pytest.raises(TR.TreeError, match="not a K=24 fit"):
        TR.run_tree(d, kit, pup, out=str(tmp_path / "k24"), sections=f"{d}/sections.npz", min_classes=20, log=QUIET)
    # clean cuts that never reach min_classes: exit 3 with the clean-cut lambdas, after both files are written
    out = str(tmp_path / "high")
    with pytest.raises(TR.LambdaChoice) as ei:
        TR.run_tree(d, kit, pup, out=out, sections=f"{d}/sections.npz", min_classes=500, k=KF, log=QUIET)
    assert ei.value.exit_code == 3 and ei.value.choices and all(c.startswith("--lam ") for c in ei.value.choices)
    rep = json.load(open(f"{out}/tree_report.json"))
    assert rep["outcome"] == "needs-choice" and rep["chosen_lam"] is None and os.path.isfile(f"{out}/lambda_path.tsv")
    # a fixed lambda without a clean cut (the coarsest grid lambda leaves too few regions) is a completed
    # NO-CLEAN-CUT result, not a question: no region files, the clean-cut lambdas listed in the report
    lams = TR.settings(pup)["lams"]
    out = str(tmp_path / "coarse")
    r = TR.run_tree(d, kit, pup, out=out, sections=f"{d}/sections.npz", lam=lams[-1], k=KF, log=QUIET)
    rep = json.load(open(r["report"]))
    assert r["outcome"] == rep["outcome"] == "NO-CLEAN-CUT" and r["rows"] is None and rep["files"] == {}
    assert rep["fixed_lam"] == pytest.approx(lams[-1]) and rep["chosen_lam"] is None
    assert rep["clean_cut_lams"] and TR.lam_tag(lams[-1]) not in rep["clean_cut_lams"]
    assert not [f for f in os.listdir(out) if f.startswith("tree_") and f.endswith("_rows.npz")]


def test_run_tree_no_clean_cut(slide, tmp_path):
    """No clean cut at any lambda is a completed result: lambda_path.tsv and tree_report.json, no region files."""
    d, _ = slide
    vals = json.loads(json.dumps(PUP_VALUES))
    vals["kit"]["band_min"] = 10 ** 6                  # no lambda can put that many regions in the band
    prm = PM.load(write_params(tmp_path / "nocut.json", values=vals))
    res, _ = seed_files(d)
    out = str(tmp_path / "nocut")
    r = TR.run_tree(d, make_kit(str(tmp_path / "kit"), res), prm, out=out, sections=f"{d}/sections.npz",
                    min_classes=20, k=KF, log=QUIET)
    rep = json.load(open(r["report"]))
    assert r["outcome"] == rep["outcome"] == "NO-CLEAN-CUT" and r["rows"] is None and rep["files"] == {}
    assert all(ln.rstrip("\n").split("\t")[5] != "" for ln in open(f"{out}/lambda_path.tsv"))
    assert not [f for f in os.listdir(out) if f.startswith("tree_") and f.endswith("_rows.npz")]
