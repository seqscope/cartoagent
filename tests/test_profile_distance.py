"""cartoagent.profile_distance and `cartoagent profile distance / band / meta` on synthetic molecules (offline).

Ported: carto-ops-custom tests/test_roi_story.py test_band_coords_ring. New: a synthetic exponential gradient around
disc-shaped structures is recovered (sign and length scale), the shuffled-structure null is flat on uniform data,
the DerSimonian-Laird meta-analysis matches a hand computation, and the commands run end to end on a synthetic
Catalog with an in-memory molecule table."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import profile_distance as PD, stats
from cartoagent.tsv import read_tsv
from helpers.catalogs import make_multi, make_single
from helpers.frames import patch_loaders

CENTRES = np.array([[300, 300], [900, 300], [300, 900], [900, 900], [600, 600]], float)
RADIUS = 40.0
TUNED = ["--structure-sigma", "8", "--structure-min-fraction", "0.2", "--structure-min-density", "0.02",
         "--structure-min-area", "500", "--structure-min-count", "20", "--min-unit-count", "5",
         "--bands", "0,20,40,60,80,100,150,200,300,500"]
RIMFAR = ["--rim", "40", "--far", "200"]


def _dist(x, y):
    return np.min(np.hypot(x[:, None] - CENTRES[:, 0], y[:, None] - CENTRES[:, 1]), axis=1) - RADIUS


def synth(seed=0, lam=40.0, amp=3.0, n_bg=300000, n_grad=60000, gradient=True, width=1200.0):
    """Molecules on a width x width um tissue with five disc structures (gene code 0, dense inside the discs), ten
    flat host genes (codes 1..10) and one host gene (code 11) whose density is 1 + amp exp(-d / lam) relative to
    far away (flat when gradient is False). Returns x, y, gene codes, counts."""
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(0, width, n_bg), rng.uniform(0, width, n_bg)
    out = _dist(x, y) >= 0
    x, y = x[out], y[out]
    g = rng.integers(1, 11, len(x))
    gx, gy = rng.uniform(0, width, n_grad * 4), rng.uniform(0, width, n_grad * 4)
    gd = _dist(gx, gy)
    rate = (1 + amp * np.exp(-gd / lam)) / (1 + amp) if gradient else np.full(len(gd), 0.25)
    keep = (gd >= 0) & (rng.random(len(gd)) < rate)
    gx, gy = gx[keep][:n_grad], gy[keep][:n_grad]
    sx, sy = [], []
    for cx, cy in CENTRES:
        rr, aa = RADIUS * np.sqrt(rng.random(3000)), rng.uniform(0, 2 * np.pi, 3000)
        sx.append(cx + rr * np.cos(aa))
        sy.append(cy + rr * np.sin(aa))
    X = np.r_[x, gx, np.concatenate(sx)]
    Y = np.r_[y, gy, np.concatenate(sy)]
    G = np.r_[g, np.full(len(gx), 11), np.zeros(3000 * len(CENTRES), int)]
    return X, Y, G, np.ones(len(X))


GENES = np.array(["S"] + [f"B{i}" for i in range(10)] + ["G"])


def _pipeline(x, y, g, c, null_n=0, seed=0):
    frame = PD.Frame.around(x, y)
    fields = PD.structure_fields(frame, frame.hist(x, y, c), frame.hist(x[g == 0], y[g == 0], c[g == 0]),
                                 8, 0.2, 0.02, 500, 20)
    units = PD.make_units("bins", x, y, g, c, fields, len(GENES), host=g != 0)
    Uk = PD.subset_units(units, PD.keep_units(units, 5))
    S, rows, null = PD.trend_tests(Uk, np.arange(1, len(GENES)), GENES, PD.TrendOptions(null_n=null_n, seed=seed),
                                   fields)
    return fields, Uk, S.set_index("gene"), rows, null


# ---------------------------------------------------------------- band coordinates (ported)

def test_band_coords_ring():
    """Points on an annulus get depth 0 at the outer edge, 1 at the inner, arc ~ R * theta."""
    cx, cy = 0.0, 0.0
    th = np.radians(np.linspace(-60, 60, 2000))
    r = np.r_[np.full(1000, 1000.0), np.full(1000, 900.0)]
    x = np.r_[r[:1000] * np.cos(th[:1000]), r[1000:] * np.cos(th[1000:])]
    y = np.r_[r[:1000] * np.sin(th[:1000]), r[1000:] * np.sin(th[1000:])]
    rng = np.random.default_rng(0)
    rr = rng.uniform(900, 1000, 5000)
    tt = np.radians(rng.uniform(-60, 60, 5000))
    xs, ys = np.r_[x, rr * np.cos(tt)], np.r_[y, rr * np.sin(tt)]
    edges, rin, rout = PD.polar_band(cx, cy, xs, ys, -60, 60, nbins=60, q=(0, 1))
    _, arc, depth, thick = PD.band_coords(cx, cy, edges, rin, rout, np.array([1000.0, 900.0, 950.0]),
                                          np.array([0.0, 0, 0]))
    assert abs(depth[0]) < 0.05 and abs(depth[1] - 1) < 0.05 and abs(depth[2] - 0.5) < 0.05
    assert abs(arc[2] - 950 * np.radians(60)) < 30
    # wrap through 180 and points outside the range
    th2 = np.radians(rng.uniform(150, 210, 5000))
    edges2, rin2, rout2 = PD.polar_band(0, 0, rr * np.cos(th2), rr * np.sin(th2), 150, -150, nbins=30, q=(0, 1))
    assert edges2[0] == 150 and edges2[-1] == 210
    _, arc2, depth2, _ = PD.band_coords(0, 0, edges2, rin2, rout2, np.array([-950.0, 950.0]), np.array([0.0, 0.0]))
    assert abs(arc2[0] - 950 * np.radians(30)) < 30 and np.isnan(arc2[1]) and np.isnan(depth2[1])


def test_parsers():
    assert PD.parse_bands("0,40,100,200") == [0, 40, 100, 200]
    assert PD.band_labels([0, 40, 100]) == ["0-40", "40-100", ">100"]
    assert PD.band_index([0, 39.9, 40, 150], [0, 40, 100]).tolist() == [0, 0, 1, 2]
    for bad in ("10,20", "0", "0,50,40", "a,b"):
        with pytest.raises(Exception):
            PD.parse_bands(bad)
    assert np.allclose(PD.parse_depth("4"), [0, 0.25, 0.5, 0.75, 1])
    assert np.allclose(PD.parse_depth("0,0.3,1"), [0, 0.3, 1])
    for bad in ("0", "0.5,0.2", "0,1.5", "x"):
        with pytest.raises(Exception):
            PD.parse_depth(bad)
    assert PD.xform(0) == 0 and PD.xform(20) == pytest.approx(1)


# ---------------------------------------------------------------- the gradient and its null

def test_exponential_gradient_recovered():
    x, y, g, c = synth(lam=40.0)
    fields, Uk, S, rows, _ = _pipeline(x, y, g, c)
    assert fields.qc["n_structures"] == 5 and fields.qc["signal_in_structures"] > 0.95
    assert fields.structures["diameter_um"].between(70, 110).all()
    G = S.loc["G"]
    assert G["frac_beta"] < 0 and G["frac_z"] < -10           # lower farther from the structures
    assert G["dens_beta"] < 0 and G["dens_z"] < -10
    assert G["minor_z"] < -10 and G["adj_z"] < -10
    assert G["paired_beta"] > 0.5 and G["paired_z"] > 5        # inner ring share above the outer ring
    flat = S.drop(index="G")
    assert (flat["minor_z"].abs() < 5).all()                   # the minor exposure removes most of G's pull
    # shape: an exponential decay with a length scale near 40 um
    d = Uk.table["d_structure"].to_numpy()
    Xr = Uk.X[:, np.arange(1, len(GENES))].tocsr()
    cn, tt, mid = PD.fine_profile(Xr, Uk.t, d, 2000)
    sh = PD.shape_fits(cn, tt, mid, GENES[1:]).set_index("gene")
    assert sh.loc["G", "best"] == "exponential"
    assert 20 <= sh.loc["G", "exp_lambda"] <= 60 and sh.loc["G", "exp_ratio"] > 2
    # a longer length scale is recovered as longer
    x2, y2, g2, c2 = synth(lam=100.0, seed=1)
    _, Uk2, S2, _, _ = _pipeline(x2, y2, g2, c2)
    cn2, tt2, mid2 = PD.fine_profile(Uk2.X[:, np.arange(1, len(GENES))].tocsr(), Uk2.t,
                                     Uk2.table["d_structure"].to_numpy(), 2000)
    sh2 = PD.shape_fits(cn2, tt2, mid2, GENES[1:]).set_index("gene")
    assert sh2.loc["G", "exp_lambda"] > sh.loc["G", "exp_lambda"] and S2.loc["G", "frac_z"] < -10
    # band profile: per10k of G falls from the first to the last band
    bp = PD.band_profile(Xr, Uk.t, d, GENES[1:], [0, 20, 40, 100, 200])
    gb = bp[bp.gene == "G"].set_index("band")
    assert gb.loc["0-20", "per10k"] > 2 * gb.loc[">200", "per10k"]
    assert gb["units"].sum() == len(Uk.table)
    # the per-structure ring contrasts carry the structure diameter
    pr = pd.DataFrame(rows)
    assert set(pr["structure"]) <= set(fields.structures["structure"]) and pr["diameter_um"].notna().all()


def test_shuffle_null_flat_on_uniform():
    x, y, g, c = synth(gradient=False, seed=4)
    _, Uk, S, _, null = _pipeline(x, y, g, c, null_n=40, seed=2)
    Zn = null["frac"]
    assert Zn.shape == (40, len(GENES) - 1)
    assert abs(np.nanmean(Zn)) < 0.5                           # centred at 0
    assert 0.4 < np.nanmedian(S["frac_null_sd"]) < 2.5          # about unit spread: no spurious gradient
    assert (S["frac_p_perm"] < 0.05).sum() <= 3                 # of 11 flat genes
    assert (S["frac_z"].abs() < 4).all()
    assert S["n_perm"].iloc[0] == 40
    # the same seed gives the same draws
    _, _, S2, _, _ = _pipeline(x, y, g, c, null_n=40, seed=2)
    assert np.allclose(S2["frac_null_sd"], S["frac_null_sd"])


def test_empirical_p():
    null = np.array([[0.5, -3.0], [1.0, 0.1], [-2.0, 0.2]])
    assert PD._empirical_p(null, [1.0, np.nan]).tolist()[0] == pytest.approx(3 / 4)
    assert np.isnan(PD._empirical_p(null, [1.0, np.nan])[1])


# ---------------------------------------------------------------- meta-analysis

def _stats_frame(rows):
    return pd.DataFrame(rows).set_index("gene")


def test_dl_meta_matches_hand():
    # donor D1 has two Samples, D2 and D3 one each; gene g1 in all, g2 only in D1 s1 and D3
    frames = {
        "s1": _stats_frame([{"gene": "g1", "frac_beta": 0.20, "frac_se": 0.10, "frac_z": 2.0, "frac_null_sd": 2.0},
                            {"gene": "g2", "frac_beta": -0.5, "frac_se": 0.25, "frac_z": -2.0, "frac_null_sd": 0.5}]),
        "s2": _stats_frame([{"gene": "g1", "frac_beta": 0.40, "frac_se": 0.20, "frac_z": 2.0, "frac_null_sd": 1.0}]),
        "s3": _stats_frame([{"gene": "g1", "frac_beta": -0.10, "frac_se": 0.15, "frac_z": -0.67,
                             "frac_null_sd": 1.0}]),
        "s4": _stats_frame([{"gene": "g1", "frac_beta": 0.30, "frac_se": 0.10, "frac_z": 3.0, "frac_null_sd": 1.0},
                            {"gene": "g2", "frac_beta": -0.3, "frac_se": 0.20, "frac_z": -1.5, "frac_null_sd": 1.0}]),
    }
    donors = {"s1": "D1", "s2": "D1", "s3": "D2", "s4": "D3"}
    M = PD.meta_table(frames, donors).set_index("gene")
    # by hand: D1 fixed effect, then DerSimonian-Laird over (D1, D2, D3)
    w1 = np.array([1 / 0.1 ** 2, 1 / 0.2 ** 2])
    b1 = (w1 * [0.2, 0.4]).sum() / w1.sum()
    s1 = np.sqrt(1 / w1.sum())
    b = np.array([b1, -0.10, 0.30])
    se = np.array([s1, 0.15, 0.10])
    w = 1 / se ** 2
    bf = (w * b).sum() / w.sum()
    Q = (w * (b - bf) ** 2).sum()
    C = w.sum() - (w ** 2).sum() / w.sum()
    tau2 = max(0.0, (Q - 2) / C)
    wr = 1 / (se ** 2 + tau2)
    br = (wr * b).sum() / wr.sum()
    sr = np.sqrt(1 / wr.sum())
    from scipy.stats import norm
    p = 2 * norm.sf(abs(br / sr))
    I2 = max(0.0, (Q - 2) / Q)
    g1 = M.loc["g1"]
    assert g1["frac_beta"] == pytest.approx(br) and g1["frac_se"] == pytest.approx(sr)
    assert g1["frac_tau2"] == pytest.approx(tau2) and g1["frac_p"] == pytest.approx(p)
    assert g1["frac_I2"] == pytest.approx(I2) and g1["frac_n_donors"] == 3
    assert g1["frac_donor_betas"] == f"D1:{b1:.3f};D2:-0.100;D3:0.300"
    assert g1["frac_donors_agree"] == int(sum(np.sign(b) == np.sign(br)))
    # g2: two donors; q over the two genes' p by BH
    assert M.loc["g2", "frac_n_donors"] == 2
    assert np.allclose(M[["frac_q"]].to_numpy().ravel(), stats.bh(M["frac_p"].to_numpy()))
    # calibrated: s1's se doubles (null sd 2); a null sd below 1 is not a deflation
    w1c = np.array([1 / 0.2 ** 2, 1 / 0.2 ** 2])
    b1c = (w1c * [0.2, 0.4]).sum() / w1c.sum()
    assert M.loc["g1", "frac_cal_donor_betas"].startswith(f"D1:{b1c:.3f}")
    g2 = PD.meta_estimate({"s1": frames["s1"]}, {"s1": "D1"}, "frac", calibrate=True)
    assert g2.loc["g2", "se"] == pytest.approx(0.25)
    # one donor: the estimate is its fixed effect
    one = PD.meta_estimate({"s1": frames["s1"], "s2": frames["s2"]}, {"s1": "D", "s2": "D"}, "frac")
    assert one.loc["g1", "beta"] == pytest.approx(b1) and one.loc["g1", "tau2"] == 0
    assert M["frac_z_per_sample"].notna().all()


def test_meta_calibration_borrows_parent_null_sd():
    # subset estimates without their own null sd borrow frac's (dens's for clean_dens); other distances do not
    row = {"gene": "g1", "frac_beta": 0.2, "frac_se": 0.1, "frac_z": 2.0, "frac_null_sd": 3.0,
           "dens_beta": 0.1, "dens_se": 0.1, "dens_z": 1.0, "dens_null_sd": 2.0}
    for n in ("minor", "near", "clean", "sizeS", "sizeL", "F7", "clean_dens", "small", "edge", "d_duct", "paired"):
        row.update({f"{n}_beta": 0.3, f"{n}_se": 0.1, f"{n}_z": 3.0})
    row["adj_beta"], row["adj_se"], row["adj_z"], row["adj_null_sd"] = 0.3, 0.1, 3.0, 1.5
    frames = {"s1": _stats_frame([row])}
    cols = frames["s1"].columns
    assert PD.null_sd_column("frac", cols) == "frac_null_sd"
    assert PD.null_sd_column("adj", cols) == "adj_null_sd"
    for n in ("minor", "near", "clean", "sizeS", "sizeL", "F7"):
        assert PD.null_sd_column(n, cols) == "frac_null_sd", n
    assert PD.null_sd_column("clean_dens", cols) == "dens_null_sd"
    for n in ("small", "edge", "d_duct", "paired"):
        assert PD.null_sd_column(n, cols) is None, n
    assert PD.null_sd_column("minor", ["minor_beta", "minor_se", "minor_z"]) is None   # no null run
    M = PD.meta_table(frames, {"s1": "D1"}).set_index("gene")
    assert M.loc["g1", "minor_cal_se"] == pytest.approx(0.3)          # 0.1 x frac null sd 3
    assert M.loc["g1", "F7_cal_se"] == pytest.approx(0.3)
    assert M.loc["g1", "clean_dens_cal_se"] == pytest.approx(0.2)     # 0.1 x dens null sd 2
    assert M.loc["g1", "adj_cal_se"] == pytest.approx(0.15)           # its own null sd
    assert M.loc["g1", "minor_se"] == pytest.approx(0.1)
    for n in ("small", "edge", "d_duct", "paired"):
        assert f"{n}_cal_se" not in M.columns and f"{n}_se" in M.columns


def test_pool_bands_and_rim():
    rows = []
    for lab, scale in (("a", 1.0), ("b", 2.0), ("c", 1.0)):
        for band, ds_, de, cnt in (("0-40", 0, 40, 30), ("40-200", 40, 200, 20), (">200", 200, np.inf, 10)):
            rows.append({"gene": "G", "band": band, "d_start": ds_, "d_end": de, "count": cnt * scale,
                         "exposure": 1000.0 * scale, "units": 10, "per10k": 0, "per_unit": 0, "label": lab})
    D = PD.pool_bands(pd.DataFrame(rows), {"a": "D1", "b": "D1", "c": "D2"})
    d1 = D[(D.donor == "D1") & (D.band == "0-40")].iloc[0]
    assert d1["count"] == 90 and d1["exposure"] == 3000 and d1["per10k"] == pytest.approx(300)
    R = PD.rim_contrast(D, 40, 200, min_counts=10).set_index("gene")
    assert R.loc["G", "n_donors"] == 2
    assert R.loc["G", "log2_frac_mean"] == pytest.approx(np.log2((300 + 0.1) / (100 + 0.1)))
    assert R.loc["G", "log2_frac_agree"] == 2


# ---------------------------------------------------------------- commands (synthetic Catalog, offline)

def mol_frame(x, y, genes, k1, layer="t12-f3", cell=None, roi="all"):
    """A molecule table in the load_molecules layout with one decode layer (K1 given, K2/K3 the next labels)."""
    n = len(x)
    df = pd.DataFrame({"x": np.asarray(x, float), "y": np.asarray(y, float),
                       "gene": pd.Categorical(np.asarray(genes)), "count": np.ones(n, dtype="int32")})
    if cell is None:
        df["cell_id"] = pd.Categorical.from_codes(np.full(n, -1, dtype=np.int8), ["UNASSIGNED"])
    else:
        df["cell_id"] = pd.Categorical(np.where(np.asarray(cell) >= 0, [f"c{v}" for v in cell], "UNASSIGNED"))
    df["roi"] = pd.Categorical(np.full(n, roi))
    k1 = np.asarray(k1, dtype="int16")
    for i, p in ((1, 0.9), (2, 0.06), (3, 0.04)):
        df[f"{layer}_K{i}"] = ((k1 + i - 1) % 3).astype("int16")
        df[f"{layer}_P{i}"] = np.float32(p)
    df.attrs.update({"layers": [layer], "source": ["fake"], "joins": [], "coord_mode": "pmtiles"})
    return df


def _toy_molecules(gradient=True, seed=0):
    x, y, g, c = synth(seed=seed, n_bg=150000, n_grad=40000, gradient=gradient)
    names = np.array(["NPHS1"] + [f"B{i}" for i in range(10)] + ["UMOD"])
    rng = np.random.default_rng(seed)
    # factor 0 = structure molecules, 1 and 2 = host programs (2 on the left third), plus 5% label noise
    k1 = np.where(g == 0, 0, np.where(x < 400, 2, 1))
    noise = rng.random(len(x)) < 0.05
    k1[noise] = rng.integers(0, 3, noise.sum())
    cell = (np.floor(x / 10).astype(int) * 1000 + np.floor(y / 10).astype(int))
    return mol_frame(x, y, names[g], k1, cell=cell)


@pytest.fixture()
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "toy")
    mol = _toy_molecules()
    calls = patch_loaders(monkeypatch, molecules=mol)
    return {"catalog": str(cat), "mol": mol, "calls": calls, "out": tmp_path / "res" / "d", "tmp": tmp_path}


def test_profile_distance_cli(toy, run_json):
    out = toy["out"]
    code, p = run_json("profile", "distance", toy["catalog"], "--structure-genes", "NPHS1", "--units", "bins:20",
                       "-g", "UMOD", "--host-factors", "t12-f3:1,2", "--host-min-fraction", "0.5",
                       "--covariate", "left=t12-f3:2", "--covariate-min-fraction", "0.3",
                       "--covariate-min-density", "0.01", "--exclude-genes", "UMOD", "--null", "shuffle:3",
                       "--size-classes", "60,90", *TUNED, "-o", str(out))
    assert code == 0, p.get("message")
    res = p["result"]
    for suf in (".distance.stats.tsv", ".distance.bands.tsv", ".distance.shape.tsv", ".distance.units.tsv",
                ".distance.structures.tsv", ".distance.grid.npz", ".distance.map.png", ".distance.factors.tsv",
                ".distance.factors_trend.tsv", ".distance.paired.tsv", ".distance.provenance.json"):
        assert any(o.endswith(suf) for o in res["outputs"]), suf
    S = read_tsv(f"{out}.distance.stats.tsv").set_index("gene")
    assert list(S.index) == ["UMOD"]
    u = S.loc["UMOD"]
    assert u["frac_beta"] < 0 and u["frac_z"] < -5 and u["frac_q"] <= u["frac_p"] * 1.0001 + 1e-12
    assert (u["dataset"], u["sample"], u["unit"]) == ("toy-single", "toy-single", "bins:20")
    for col in ("frac_null_sd", "frac_p_perm", "adj_z", "excl_z", "d_left_z", "edge_z", "F1_z", "n_perm"):
        assert col in S.columns, col
    assert S["n_perm"].iloc[0] == 3
    smp = res["samples"][0]
    assert smp["qc"]["n_structures"] == 5 and smp["replicates"][0]["n_units"] > 1000
    assert {g["key"] for g in res["gates"]} >= {"structure_sigma_um", "unit_min_count", "host_min_fraction"}
    prov = json.loads(Path(f"{out}.distance.provenance.json").read_text())
    assert prov["params"]["values"]["structure_min_density"] == 0.02 and prov["notes"]["qc"]["n_structures"] == 5
    st = read_tsv(f"{out}.distance.structures.tsv")
    assert len(st) == 5 and "count_NPHS1" in st.columns
    # the whole-sample molecule table was read with the layers the run needs
    assert [getattr(ly, "id", ly) for ly in toy["calls"]["molecules"][0]["layers"]] == ["t12-f3"]


def test_profile_distance_values_and_errors(toy, run_json):
    out = toy["out"]
    base = ["profile", "distance", toy["catalog"], "--structure-genes", "NPHS1", "--units", "bins:20", "-g", "UMOD"]
    # a tuned value missing: exit 4 naming the Parameter-file key and the flag
    code, p = run_json(*base, *TUNED[2:], "-o", str(out))
    assert code == 4 and "profile_distance.structure_sigma_um" in p["message"] and "--structure-sigma" in p["message"]
    # the same values from a Parameter file
    pf = toy["tmp"] / "params.yaml"
    pf.write_text("profile_distance:\n  structure_sigma_um: 8\n  structure_min_fraction: 0.2\n"
                  "  structure_min_density: 0.02\n  structure_min_area_um2: 500\n  structure_min_count: 20\n"
                  "  unit_min_count: {value: 5, class: TUNED, source: synthetic test}\n  near_um: 250\n"
                  "  bands_um: [0, 40, 100, 200]\n")
    code, p = run_json(*base, "--params", str(pf), "--units", "cells", "-o", str(out) + "c")
    assert code == 0, p.get("message")
    gates = {g["key"]: g for g in p["result"]["gates"]}
    assert gates["unit_min_count"]["class"] == "TUNED" and gates["near_um"]["value"] == 250
    assert gates["bands_um"]["origin"] == "params-file" and gates["bands_um"]["value"] == [0, 40, 100, 200]
    B = read_tsv(f"{out}c.distance.bands.tsv")
    assert sorted(B["d_start"].unique()) == [0, 40, 100, 200]
    # the bands have no code default: missing from both the flag and the file, exit 4 naming the key and the flag
    code, p = run_json(*base, *TUNED[:-2], "-o", str(out) + "x")
    assert code == 4 and "profile_distance.bands_um" in p["message"] and "--bands" in p["message"]
    assert gates["tissue_rel_threshold"]["origin"] == "default"
    S = read_tsv(f"{out}c.distance.stats.tsv")
    assert S["unit"].iloc[0] == "cells" and S["frac_beta"].iloc[0] < 0
    # host factors need their share floor; a structure nobody has: exit 4
    code, p = run_json(*base, *TUNED, "--host-factors", "t12-f3:1", "-o", str(out) + "x")
    assert code == 4 and "host_min_fraction" in p["message"]
    code, p = run_json(*base, *TUNED[:4], "--structure-min-density", "50", *TUNED[6:], "-o", str(out) + "x")
    assert code == 4 and "no structure" in p["message"]
    for bad in (("--units", "hex"), ("--null", "perm:3"), ("--bands", "5,10")):
        code, p = run_json(*base, *TUNED, *bad, "-o", str(out) + "x")
        assert code == 4, bad
    code, p = run_json(*base, *TUNED, "--structure-factors", "t12-f3:0", "-o", str(out) + "x")
    assert code == 2                                      # the two structure sources exclude each other
    code, p = run_json(*base, *TUNED, "-g", "NOPE", "-o", str(out) + "x")
    assert code == 4


def test_profile_distance_per_roi_and_factors(toy, run_json, tmp_path):
    out = toy["out"]
    rois = []
    for name, x0, x1 in (("left", 0, 600), ("right", 600, 1200)):
        f = tmp_path / f"{name}.geojson"
        f.write_text(json.dumps({"type": "Feature", "properties": {"name": name}, "geometry": {
            "type": "Polygon", "coordinates": [[[x0, 0], [x1, 0], [x1, 1200], [x0, 1200], [x0, 0]]]}}))
        rois += ["-r", str(f)]
    code, p = run_json("profile", "distance", toy["catalog"], "--structure-factors", "t12-f3:0", "--units", "bins:20",
                       "--all-genes", *TUNED, *rois, "--per-roi", "-o", str(out))
    assert code == 0, p.get("message")
    reps = p["result"]["samples"][0]["replicates"]
    assert [r["replicate"] for r in reps] == ["left", "right"]
    left = read_tsv(f"{out}.left.distance.stats.tsv").set_index("gene")
    assert left["replicate"].iloc[0] == "left" and left.loc["UMOD", "frac_z"] < -3
    assert "NPHS1" in left.index and len(left) == 12           # --all-genes reports every gene with molecules
    assert Path(f"{out}.distance.grid.npz").exists()


def test_profile_distance_sample_all_and_meta(tmp_path, monkeypatch, run_json):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_multi(tmp_path / "multi")
    frames = {"a": _toy_molecules(seed=0), "b": _toy_molecules(seed=5)}

    def loader(ds, *a, **kw):
        return frames[ds.sample].copy()

    patch_loaders(monkeypatch, molecules=loader)
    out = tmp_path / "res" / "m"
    code, p = run_json("profile", "distance", str(cat), "--sample", "all", "--structure-genes", "NPHS1",
                       "--units", "bins:20", "--all-genes", *TUNED, "-o", str(out))
    assert code == 0, p.get("message")
    assert [s["sample"] for s in p["result"]["samples"]] == ["a", "b"]
    files = [f"{out}.a.distance.stats.tsv", f"{out}.b.distance.stats.tsv"]
    assert all(Path(f).exists() for f in files)
    sheet = tmp_path / "sheet.tsv"
    sheet.write_text("sample\tdonor\na\tD1\nb\tD2\n")
    # rim and far have no code default: exit 4 naming the key and the flag, then from the flags
    code, m = run_json("profile", "meta", *files, "--sample-sheet", str(sheet), "-o", str(tmp_path / "res" / "m0"))
    assert code == 4 and "profile_distance.rim_um" in m["message"] and "--rim" in m["message"]
    code, m = run_json("profile", "meta", *files, "--sample-sheet", str(sheet), *RIMFAR,
                       "-o", str(tmp_path / "res" / "meta"))
    assert code == 0, m.get("message")
    assert {g["key"]: g["value"] for g in m["result"]["gates"]} == {"rim_um": 40, "far_um": 200}
    assert m["result"]["donors"] == {"toy-multi/a": "D1", "toy-multi/b": "D2"}
    M = read_tsv(tmp_path / "res" / "meta.meta.genes.tsv").set_index("gene")
    per = [read_tsv(f).set_index("gene").loc["UMOD"] for f in files]
    b = np.array([r["frac_beta"] for r in per])
    se = np.array([r["frac_se"] for r in per])
    dl = stats.dersimonian_laird(b, se)
    assert M.loc["UMOD", "frac_beta"] == pytest.approx(dl.estimate, rel=1e-5)
    assert M.loc["UMOD", "frac_n_donors"] == 2
    for suf in (".meta.samples.tsv", ".meta.bands_donor.tsv", ".meta.rim.tsv", ".meta.shape.tsv",
                ".meta.provenance.json"):
        assert (tmp_path / "res" / f"meta{suf}").exists(), suf
    rim = read_tsv(tmp_path / "res" / "meta.meta.rim.tsv").set_index("gene")
    assert rim.loc["UMOD", "log2_frac_mean"] > 0                # more UMOD at the rim
    # each Sample its own donor; and without a donor source: exit 4
    code, m = run_json("profile", "meta", *files, "--donor-field", "sample", *RIMFAR,
                       "-o", str(tmp_path / "res" / "m2"))
    assert code == 0 and m["result"]["donors"] == {"toy-multi/a": "toy-multi/a", "toy-multi/b": "toy-multi/b"}
    code, m = run_json("profile", "meta", *files, "-o", str(tmp_path / "res" / "m3"))
    assert code == 4 and "donor" in m["message"]
    code, m = run_json("profile", "meta", files[0], files[0], "--donor-field", "sample",
                       "-o", str(tmp_path / "res" / "m4"))
    assert code == 4 and "two stats tables" in m["message"]
    # bins and cells are not combined
    cells = tmp_path / "res" / "cells.distance.stats.tsv"
    t = read_tsv(files[1])
    t["unit"] = "cells"
    t.to_csv(cells, sep="\t", index=False)
    code, m = run_json("profile", "meta", files[0], str(cells), "--donor-field", "sample",
                       "-o", str(tmp_path / "res" / "m5"))
    assert code == 4 and "unit kinds" in m["message"]


def test_profile_band_cli(tmp_path, monkeypatch, run_json):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "toy")
    rng = np.random.default_rng(0)
    n = 40000
    r = rng.uniform(900, 1000, n)
    th = np.radians(rng.uniform(-60, 60, n))
    k1 = np.where(r > 950, 0, 1)                              # outer half label 0, inner half label 1
    other = 5000
    ox, oy = rng.uniform(-200, 200, other), rng.uniform(-200, 200, other)
    x = np.r_[r * np.cos(th), ox]
    y = np.r_[r * np.sin(th), oy]
    genes = np.r_[np.where(r > 950, "NPHS1", "UMOD"), np.full(other, "UMOD")]
    mol = mol_frame(x, y, genes, np.r_[k1, np.full(other, 2)])
    patch_loaders(monkeypatch, molecules=mol)
    out = tmp_path / "res" / "b"
    code, p = run_json("profile", "band", str(cat), "--center", "0,0", "--theta", "-60,60",
                       "--band-mask", "t12-f3:0,1", "--quantiles", "0,1", "--angle-bins", "60", "--depth", "4",
                       "--arc-bin", "200", "-l", "t12-f3", "-g", "NPHS1,UMOD", "--weight", "top", "-o", str(out))
    assert code == 0, p.get("message")
    res = p["result"]
    assert res["arc_length_um"] == pytest.approx(950 * np.radians(120), rel=0.02)
    assert res["median_thickness_um"] == pytest.approx(100, abs=5)
    dep = read_tsv(f"{out}.band.depth.tsv")
    f0 = dep[dep.K == 0].set_index("bin")["fraction"]
    assert f0[0] > 0.95 and f0[3] < 0.05                     # label 0 outside (depth 0), label 1 inside
    assert dep.groupby("bin")["bin_molecules"].first().sum() == res["counts"]["in_depth_range"] > 0.99 * n
    arc = read_tsv(f"{out}.band.arc.tsv")
    assert arc["s_end"].max() == pytest.approx(res["arc_length_um"])
    gt = read_tsv(f"{out}.band.depth.genes.tsv")
    nphs1 = gt[gt.gene == "NPHS1"]
    assert nphs1[nphs1["bin"] >= 2]["count"].sum() < 0.002 * nphs1["count"].sum()   # NPHS1 only in the outer half
    geo = json.loads(Path(f"{out}.band.geometry.json").read_text())
    assert len(geo["r_in_um"]) == 60 and geo["depth_edges"] == [0, 0.25, 0.5, 0.75, 1]
    roi = json.loads(Path(f"{out}.band.roi.geojson").read_text())
    assert roi["catalogId"] == "toy-single"
    # wrap through 180 parses with negative numbers; no band given: exit 4
    code, p = run_json("profile", "band", str(cat), "--center", "0,0", "--theta", "120,-120", "-o", str(out) + "x")
    assert code == 4 and "--band-mask" in p["message"]
