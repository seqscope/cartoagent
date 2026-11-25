"""`cartoagent coloc --self`: one more row per label with a == b, how much a label sits next to itself, against
random labelling of the occupied pixels of each window (cartoagent/coloc.py, Self pairs).

Offline, on synthetic molecule tables made here (as tests/test_coloc.py makes them). Checked: the formula of the
expected count against every shuffle of a small window; random labels give x1 where the tissue fills only half of
each window (and the even-spread null does not); tight clumps give far more; the ring; soft and hard labels; the
rows of two labels are the same with and without the option; the diagonal of the contacts table; `coloc calls`
and `plot neighbours` are not changed by the rows.
"""

import itertools
import json

import numpy as np
import pandas as pd
import pytest

from cartoagent import coloc as CX
from test_coloc import LAYER, _read, clustered, fake, molecules, pairs_of, row  # noqa: F401  (fake is a fixture)
from test_dataset import env, store  # noqa: F401  (fixtures)

BANDS = ("7", "15", "30", "ring:7-15", "ring:15-30")


def half_empty(seed=3, width=1000, height=750, n=60000, clumps=0):
    """Molecules only in the left half of every 250 um window (the right half is empty space). Labels 0 to 4 are
    dealt at random over the molecules. clumps: label 0 is instead only in this many tight clumps (3 um spread)
    inside the occupied half, and labels 1 to 4 are dealt at random."""
    rng = np.random.default_rng(seed)
    x = rng.integers(0, width // 250, n) * 250.0 + rng.uniform(0, 125, n)
    y = rng.uniform(0, height, n)
    k = rng.integers(1 if clumps else 0, 5, n)
    if clumps:
        c = np.stack([rng.integers(0, width // 250, clumps) * 250.0 + rng.uniform(15, 110, clumps),
                      rng.uniform(15, height - 15, clumps)], 1)
        p = (c[:, None, :] + rng.normal(0, 3, (clumps, 60, 2))).reshape(-1, 2)
        x, y, k = np.concatenate([x, p[:, 0]]), np.concatenate([y, p[:, 1]]), np.concatenate([k, np.zeros(len(p), int)])
    return molecules(x, y, k)


def own(pairs, a, radius):
    return row(pairs, a, a, radius)


# ---------------------------------------------------------------------------------------------- the formula

def test_expected_count_equals_the_mean_over_every_shuffle():
    """Seven occupied pixels with soft label vectors: the mean of O_aa over all 5040 ways to deal the vectors
    over the pixels is the formula, for the disk and for the ring."""
    rng = np.random.default_rng(0)
    pix = np.array([(0, 0), (1, 0), (3, 1), (4, 4), (0, 5), (6, 2), (2, 2)])        # pixel indices (2 um pixels)
    Mx = rng.uniform(0, 3, (len(pix), 3)) * (rng.random((len(pix), 3)) < 0.7)       # mass of 3 labels per pixel
    xy = (pix + 0.5) * 2.0
    d2 = ((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1)
    radii = [5.0, 9.0]
    disks = [((d2 < r ** 2) & (d2 > 0)).astype(float) for r in radii]
    A = disks + [disks[1] - disks[0]]                                                # 5, 9, ring 5-9
    mean = np.zeros((3, 3))
    perms = list(itertools.permutations(range(len(pix))))
    for perm in perms:
        Mp = Mx[list(perm)]
        mean += np.stack([np.einsum("pa,pq,qa->a", Mp, a, Mp) for a in A])
    mean /= len(perms)
    Pd = CX.pixel_pairs(pix[:, 0], pix[:, 1], radii)
    assert Pd.tolist() == [a.sum() for a in disks]                                   # ordered pairs of pixels
    P = np.array([Pd[0], Pd[1], Pd[1] - Pd[0]])
    E = CX.expected_self(Mx.sum(0), (Mx ** 2).sum(0), P, len(pix))
    assert E == pytest.approx(mean, rel=1e-10)
    assert (E > 0).all() and not np.allclose(E[0], E[2])
    # one pixel, or no pair of pixels within the band: nothing is expected
    assert not CX.expected_self(Mx.sum(0), (Mx ** 2).sum(0), P, 1).any()
    assert CX.pixel_pairs([0], [0], radii).tolist() == [0, 0]


def test_a_window_is_counted_whole_under_csr():
    assert CX.window_pixels(0, 250.0, 2.0) == 125 and CX.window_pixels(3, 250.0, 2.0) == 125
    assert CX.window_pixels(-1, 250.0, 2.0) == 125 and CX.window_pixels(1, 7.0, 2.0) in (3, 4)


# ---------------------------------------------------------------------------------------------- known answers

@pytest.mark.parametrize("soft", [True, False])
def test_random_labels_give_x1_in_a_half_empty_window_and_csr_does_not(soft):
    df = half_empty()
    lab = pairs_of(df, soft=soft, self_null="labelling", n_boot=200)[0]
    csr = pairs_of(df, soft=soft, self_null="csr", n_boot=0)[0]
    assert set(lab[lab["a"] == lab["b"]]["null"]) == {"labelling"} and set(lab[lab["a"] != lab["b"]]["null"]) == {"qi"}
    assert set(csr[csr["a"] == csr["b"]]["null"]) == {"csr"}
    for k in range(5):
        for band in BANDS:
            r = own(lab, k, band)
            assert r["fold"] == pytest.approx(1.0, abs=0.06), (k, band, r["fold"])
            assert r["ci_lo"] <= r["fold"] <= r["ci_hi"] and r["ci_lo"] < 1.06 and r["ci_hi"] > 0.94
            assert r["supported"] == 1 and r["n_windows"] == 12 and r["mode"] == ("soft" if soft else "hard")
            # the tissue fills half of each window: spread over the whole window every label looks clumped, x2
            c = own(csr, k, band)
            assert c["fold"] == pytest.approx(2.0, rel=0.12), (k, band, c["fold"])
            assert c["obs"] == pytest.approx(r["obs"])                 # the same pairs, another expected count


@pytest.mark.parametrize("soft", [True, False])
def test_tight_clumps_give_a_fold_well_above_x1_and_less_in_the_ring(soft):
    pairs = pairs_of(half_empty(seed=4, clumps=120), soft=soft, self_null="labelling", n_boot=200)[0]
    disk, ring = own(pairs, 0, "7"), own(pairs, 0, "ring:15-30")
    assert disk["fold"] > 3 and disk["ci_lo"] > 2 and disk["supported"] == 1
    assert own(pairs, 0, "15")["fold"] > 1.5
    assert ring["fold"] < 0.5 * disk["fold"]                           # 3 um clumps: little is left 15-30 um away
    for k in (1, 2, 3, 4):                                             # the labels without clumps stay near x1
        assert own(pairs, k, "7")["fold"] == pytest.approx(1.0, abs=0.15), k


def test_obs_is_the_brute_force_count_and_the_ring_is_the_difference_of_two_disks():
    df = half_empty(seed=5, width=250, height=250, n=3000)
    tok, labs, _ = CX.tokens_from_molecules(df, "L", None, soft=True)
    pairs = CX.run_region(tok, labs, self_null="labelling", n_boot=0)[0]
    li = {k: i for i, k in enumerate(labs)}
    key = tok["ix"].to_numpy() * 10_000_000 + tok["iy"].to_numpy()
    pid, uniq = pd.factorize(key)
    Mx = np.zeros((len(uniq), len(labs)))
    np.add.at(Mx, (pid, tok["token"].map(li).to_numpy()), tok["mass"].to_numpy())
    xy = np.stack([uniq // 10_000_000, uniq % 10_000_000], 1).astype(float) * 2.0
    d2 = ((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1)
    n, s2 = Mx.sum(0), (Mx ** 2).sum(0)
    for band, (r0, r1) in {"15": (0, 15), "30": (0, 30), "ring:15-30": (15, 30)}.items():
        A = ((d2 >= r0 ** 2) & (d2 < r1 ** 2) & (d2 > 0)).astype(float)
        for k in ("0", "3"):
            r = own(pairs, k, band)
            a = li[k]
            assert r["obs"] == pytest.approx(Mx[:, a] @ A @ Mx[:, a], rel=1e-9)
            assert r["exp"] == pytest.approx(A.sum() * (n[a] ** 2 - s2[a]) / (len(uniq) * (len(uniq) - 1)), rel=1e-9)
    for k in ("0", "3"):
        for c in ("obs", "exp"):
            assert own(pairs, k, "ring:15-30")[c] == pytest.approx(own(pairs, k, "30")[c] - own(pairs, k, "15")[c])


# ---------------------------------------------------------------------------------------------- nothing else moves

@pytest.mark.parametrize("soft", [True, False])
def test_rows_of_two_labels_are_the_same_with_and_without_self(soft):
    df = clustered(seed=7)
    kw = dict(soft=soft, n_boot=300, windows_table=True, contacts=True)
    tok, labs, _ = CX.tokens_from_molecules(df, "L", None, soft=soft)
    p0, w0, i0, c0 = CX.region_tables(tok, labs, **kw)
    p1, w1, i1, c1 = CX.region_tables(tok, labs, self_null="labelling", **kw)
    assert list(p0.columns) == CX.PAIR_COLS and "null" not in c0.columns        # no new column without the option
    assert list(p1.columns) == CX.PAIR_COLS + ["null"] and list(c1.columns) == CX.CONTACT_COLS + ["null"]
    cross = p1[p1["a"] != p1["b"]]
    pd.testing.assert_frame_equal(cross.drop(columns="null").reset_index(drop=True), p0, check_exact=True)
    assert cross.index.tolist() == list(range(len(p0)))                          # the self rows come after
    assert len(p1) == len(p0) + 5 * len(BANDS) and set(p1[p1["a"] == p1["b"]]["null"]) == {"labelling"}
    assert p0[["ci_lo", "ci_hi"]].notna().all().all()
    pd.testing.assert_frame_equal(w0, w1, check_exact=True)
    assert i1.pop("self_null") == "labelling" and i0 == i1
    # the contacts table: only exp, fold, the interval and the support of a == b are new
    off = c1["a"] != c1["b"]
    pd.testing.assert_frame_equal(c1[off].drop(columns="null"), c0[off], check_exact=True)
    same = ["roi", "a", "b", "radius", "band", "obs", "row_total", "row_share", "windows_used", "share_a", "share_b"]
    pd.testing.assert_frame_equal(c1[~off][same], c0[~off][same], check_exact=True)
    assert c0[~off][["exp", "fold", "ci_lo"]].isna().all().all()
    d = c1[~off].merge(p1[p1["a"] == p1["b"]], on=["a", "b", "radius"], suffixes=("", "_p"))
    assert len(d) == 5 * len(BANDS) and set(d["null"]) == {"labelling"} and set(c1[off]["null"]) == {"qi"}
    for c in ("obs", "exp", "fold", "log2fold", "ci_lo", "ci_hi", "n_windows", "supported", "ci_reliable"):
        assert d[c].to_numpy(float) == pytest.approx(d[c + "_p"].to_numpy(float), rel=1e-12), c
    # the same seed gives the same interval, another seed another one
    again = CX.region_tables(tok, labs, self_null="labelling", **kw)[0]
    pd.testing.assert_frame_equal(again, p1, check_exact=True)
    other = CX.region_tables(tok, labs, self_null="labelling", **dict(kw, seed=2))[0]
    assert not np.allclose(other["ci_lo"], p1["ci_lo"])


def test_bad_combinations_are_refused():
    tok, labs, _ = CX.tokens_from_molecules(clustered(seed=7), "L", None, soft=False)
    with pytest.raises(CX.ColocInputError, match="qi"):
        CX.run_region(tok, labs, soft=False, expect="nbr", self_null="labelling")
    with pytest.raises(CX.ColocInputError, match="labelling, csr"):
        CX.run_region(tok, labs, soft=False, self_null="poisson")


def test_calls_leave_self_rows_out():
    df = pd.concat([clustered(seed=7 + i).assign(roi=f"R{i}") for i in range(3)], ignore_index=True)

    def table(soft, self_null):
        parts = []
        for roi, g in df.groupby("roi"):
            tok, labs, _ = CX.tokens_from_molecules(g, "L", None, soft=soft)
            parts.append(CX.run_region(tok, labs, roi=roi, soft=soft, n_boot=200, self_null=self_null)[0])
        return pd.concat(parts, ignore_index=True)

    plain = CX.make_calls(table(True, None), table(False, None), "0", "15", "15-30")
    withs = CX.make_calls(table(True, "labelling"), table(False, "labelling"), "0", "15", "15-30")
    for a, b in zip(plain, withs):
        pd.testing.assert_frame_equal(a, b, check_exact=True)
    assert "0" not in set(withs[0]["partner"]) and set(withs[0]["partner"]) == {"1", "2", "3", "4"}


# ---------------------------------------------------------------------------------------------- the command

def test_cli_self_rows_tables_record_and_figures(run_json, fake, tmp_path):  # noqa: F811
    out = fake["out"]
    roi = fake["rois"]("r1", "r2", "r3")
    base = ["coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "-k", "all", "--boot", "100", "--contacts-table"]
    for mode in ("soft", "hard"):
        code, p = run_json(*base, f"--{mode}", "-o", str(out / f"plain.{mode}"))
        assert code == 0, p
        code, p = run_json(*base, f"--{mode}", "--self", "-o", str(out / f"own.{mode}"))
        assert code == 0, p
    a, b = _read(out / "plain.soft.pairs.tsv"), _read(out / "own.soft.pairs.tsv")
    assert "null" not in a.columns and list(b.columns) == [*a.columns[:a.columns.get_loc("expect") + 1], "null",
                                                           "layer", "sample", "dataset"]
    cross = b[b["a"] != b["b"]]
    pd.testing.assert_frame_equal(cross.drop(columns="null").reset_index(drop=True), a, check_exact=True)
    own_rows = b[b["a"] == b["b"]]
    assert len(own_rows) == 3 * 5 * 5 and set(own_rows["null"]) == {"labelling"} and set(cross["null"]) == {"qi"}
    assert set(own_rows[own_rows["a"] == "0"]["name_a"]) == {"Alpha"}
    assert (own_rows["name_a"] == own_rows["name_b"]).all() and own_rows["fold"].notna().all()
    # labels 0 to 3 sit in clusters, label 4 is the background everywhere
    r1 = own_rows[(own_rows["roi"] == "r1") & (own_rows["radius"] == "7")].set_index("a")["fold"]
    assert r1["2"] > 2 and r1["3"] > 2 and r1["4"] < r1["2"]
    # the Record says which null, and only when the option was given
    rec = json.loads((out / "own.soft.coloc.provenance.json").read_text())
    assert rec["params"]["self_null"] == "labelling" and rec["params"]["version"] == "coloc.2"
    assert any("a == b" in t for t in rec["notes"]["reading"])
    plain = json.loads((out / "plain.soft.coloc.provenance.json").read_text())
    assert "self_null" not in plain["params"] and not any("a == b" in t for t in plain["notes"]["reading"])
    ct = _read(out / "own.soft.contacts.tsv")
    diag = ct[ct["a"] == ct["b"]]
    assert diag[["exp", "fold", "ci_lo", "ci_hi"]].notna().all().all() and set(diag["null"]) == {"labelling"}
    # --contacts-table alone writes the same contacts table (the self folds are in it without --self), and the
    # pairs table of before; --no-self gives the contacts table without a self fold and without `null`
    pd.testing.assert_frame_equal(_read(out / "plain.soft.contacts.tsv"), ct, check_exact=True)
    assert plain["params"]["contacts_self_null"] == "labelling" and "contacts_self_null" not in rec["params"]
    code, p = run_json(*base, "--no-self", "-o", str(out / "bare"))
    assert code == 0, p
    bare = _read(out / "bare.contacts.tsv")
    assert "null" not in bare.columns and bare.query("a == b")["fold"].isna().all()
    pd.testing.assert_frame_equal(bare.query("a != b").reset_index(drop=True),
                                  ct.query("a != b").drop(columns="null").reset_index(drop=True), check_exact=True,
                                  check_dtype=False)
    pd.testing.assert_frame_equal(_read(out / "bare.pairs.tsv"), a, check_exact=True)
    assert "contacts_self_null" not in json.loads((out / "bare.coloc.provenance.json").read_text())["params"]
    code, p = run_json(*base, "--self", "--no-self", "-o", str(out / "bad"))
    assert code == 4 and "--no-self" in p["message"]
    # csr, and what is refused
    code, p = run_json(*base, "--self", "--self-null", "csr", "-o", str(out / "csr"))
    assert code == 0 and set(_read(out / "csr.pairs.tsv").query("a == b")["null"]) == {"csr"}
    assert json.loads((out / "csr.coloc.provenance.json").read_text())["params"]["self_null"] == "csr"
    code, p = run_json(*base, "--self-null", "csr", "-o", str(out / "bad"))
    assert code == 4 and "add --self" in p["message"]
    code, p = run_json(*base, "--hard", "--expect", "nbr", "--self", "-o", str(out / "bad"))
    assert code == 4 and "--expect qi" in p["message"]

    # `coloc calls` gives the same tables from the tables with self rows
    for name in ("plain", "own"):
        code, p = run_json("coloc", "calls", str(out / f"{name}.soft.pairs.tsv"), str(out / f"{name}.hard.pairs.tsv"),
                           "--focus", "0", "--radius", "15", "-o", str(out / f"{name}.c"))
        assert code == 0, p
    for suf in ("calls.tsv", "replication.tsv"):
        assert (out / f"own.c.{suf}").read_bytes() == (out / f"plain.c.{suf}").read_bytes()

    # `plot neighbours --diagonal blank` draws the same figure from a table with self rows: the label itself stays
    # a share, no fold (without the option the diagonal is drawn with its fold: tests/test_plot_neighbours_more.py)
    drawn = {}
    for name in ("plain", "own"):
        code, p = run_json("plot", "neighbours", str(out / f"{name}.soft.contacts.tsv"), "--band", "15,ring:15-30",
                           "--diagonal", "blank", "-o", str(out / f"fig.{name}"))
        assert code == 0, p
        drawn[name] = (out / f"fig.{name}.neighbours.tsv").read_bytes()
        assert (out / f"fig.{name}.neighbours.png").stat().st_size > 0
    assert drawn["plain"] == drawn["own"]


def test_help_says_what_the_self_rows_are(capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["coloc", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert e.value.code == 0
    for w in ("--self", "--self-null", "labelling", "csr", "clumping index", "never a self fold", "DIFFERENT pixels",
              "this is not that", "example:"):
        assert w in text, w
