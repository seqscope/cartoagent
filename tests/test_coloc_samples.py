"""`coloc calls`, `plot coloc` and `plot neighbours` with the tables of several Samples. A whole Sample is always the
region 'all', so tables of two Samples share a region name: each is a region of its own (SAMPLE/REGION), and no row
is dropped or counted twice. Offline, on tables made here."""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from cartoagent import coloc as CX
from test_coloc import hand_tables, pairs_row

SOFT = {"S1": (2.0, 1.5, 2.6), "S2": (0.5, 0.35, 0.7)}
HARD = {"S1": (1.8, 1.4, 2.2), "S2": (0.6, 0.5, 0.7)}


@pytest.fixture
def save(tmp_path):
    def write(name, rows, sample=None, dataset="D"):
        t = pd.DataFrame(rows)
        if sample is not None:
            t["sample"], t["dataset"] = sample, dataset
        path = tmp_path / name
        t.to_csv(path, sep="\t", index=False, float_format="%.6g")
        return str(path)
    return write


@pytest.fixture
def two(save):
    """The soft and the hard pairs table of two whole Samples: (soft S1, soft S2, hard S1, hard S2)."""
    return [save(f"{s}.{mode}.pairs.tsv", [pairs_row("all", "10", *vals[s], mode=mode)], s)
            for mode, vals in (("soft", SOFT), ("hard", HARD)) for s in ("S1", "S2")]


@pytest.fixture
def calls(run_json, tmp_path):
    """Run `coloc calls` for label 7 at 15 um: (exit code, answer, calls table or None)."""
    def run(soft, hard=None, *extra):
        tables = [",".join(v) for v in (soft, hard) if v]
        out = tmp_path / "x"
        code, p = run_json("coloc", "calls", *tables, "--focus", "7", "--radius", "15", *extra, "-o", str(out))
        t = pd.read_csv(f"{out}.calls.tsv", sep="\t", dtype={"partner": str}) if code == 0 else None
        return code, p, t
    return run


def contacts(sample, seed, layer="L", roi="all"):
    """A contacts table of one whole Sample with four labels."""
    rng = np.random.default_rng(seed)
    obs = np.triu(rng.integers(50, 500, (4, 4)).astype(float))
    obs = obs + np.triu(obs, 1).T
    return [{"roi": roi, "a": str(a), "b": str(b), "name_a": f"P{a}", "name_b": f"P{b}", "radius": "15", "band": "disk",
             "obs": obs[a, b], "row_total": obs[a].sum(), "row_share": obs[a, b] / obs[a].sum(),
             "exp": np.nan if a == b else 200.0, "fold": np.nan if a == b else obs[a, b] / 200.0,
             "n_windows": 12, "windows_used": 12, "supported": 1, "share_a": 0.25, "share_b": 0.25, "mode": "soft",
             "expect": "qi", "layer": layer, "sample": sample, "dataset": "D"} for a in range(4) for b in range(4)]


# ---------------------------------------------------------------------------------------------- coloc calls

def test_two_whole_samples_are_two_regions(calls, two, tmp_path):
    code, p, t = calls(two[:2], two[2:])
    assert code == 0, p
    assert t["roi"].tolist() == ["S1/all", "S2/all"] and t["fold"].tolist() == [2.0, 0.5]
    assert t["hard_fold"].tolist() == [1.8, 0.6] and t["call"].tolist() == ["up", "down"]
    rep = pd.read_csv(tmp_path / "x.replication.tsv", sep="\t").iloc[0]
    assert rep[["n_testable", "n_clear_up", "n_clear_down", "verdict"]].tolist() == [2, 1, 1, "conflicting"]
    assert p["result"]["regions"] == 2 and p["result"]["samples"] == 2
    names = {"S1/all": "all", "S2/all": "all"}
    assert p["result"]["regions_by_sample"] == names
    assert json.loads((tmp_path / "x.coloc-calls.provenance.json").read_text())["params"]["regions_by_sample"] == names


def test_a_sample_id_in_two_datasets_gets_the_dataset_too(calls, save):
    soft = [save(f"{d}.soft.pairs.tsv", [pairs_row("all", "10", *SOFT[s])], "101", d) for d, s in (("D", "S1"), ("E", "S2"))]
    hard = [save(f"{d}.hard.pairs.tsv", [pairs_row("all", "10", *HARD[s], mode="hard")], "101", d)
            for d, s in (("D", "S1"), ("E", "S2"))]
    code, p, t = calls(soft, hard)
    assert code == 0 and t["roi"].tolist() == ["D/101/all", "E/101/all"] and t["hard_fold"].tolist() == [1.8, 0.6], p


def test_a_name_of_one_sample_stays_as_it_is(calls, save, two):
    more = save("r1.soft.pairs.tsv", [pairs_row("R1", "10", 3.0, 2.0, 4.0)], "S1")
    code, p, t = calls([two[0], more, two[1]], two[2:])
    assert code == 0 and t["roi"].tolist() == ["S1/all", "R1", "S2/all"] and p["result"]["samples"] == 2


def test_the_hard_table_of_one_sample_only(calls, two):
    code, p, t = calls(two[:2], two[2:3])
    t = t.set_index("roi")
    assert code == 0 and t.at["S1/all", "hard_fold"] == 1.8 and t.at["S1/all", "status"] == "clear"
    assert t.at["S2/all", "status"] == "estimate only" and t.at["S2/all", "reason"] == "no_hard_row"
    assert any("no region S2/all" in w for w in p["warnings"])


def test_a_ring_of_another_sample_is_not_taken(calls, save):
    disk = save("s1.soft.pairs.tsv", [pairs_row("all", "10", 2.0, 1.5, 2.6)], "S1")
    ring = save("s2.soft.pairs.tsv", [pairs_row("all", "10", 1.4, 1.2, 1.6, radius="ring:15-30")], "S2")
    code, p, t = calls([disk, ring])
    t = t.set_index("roi")
    assert code == 0 and list(t.index) == ["S1/all", "S2/all"], p
    assert pd.isna(t.at["S1/all", "ring_fold"]) and t.at["S2/all", "status"] == "not estimated"


def test_a_region_given_twice(calls, save, two):
    """The same numbers count once, with a warning; different numbers stop, with or without a sample column."""
    code, p, once = calls(two[:1], two[2:3])
    assert code == 0 and not p["warnings"]
    code, p, twice = calls([two[0], two[0]], two[2:3])
    assert code == 0 and any("counted once" in w for w in p["warnings"])
    pd.testing.assert_frame_equal(once, twice)
    for sample in ("S1", None):
        a = save("a.soft.pairs.tsv", [pairs_row("R1", "10", 2.0, 1.5, 2.6)], sample)
        b = save("b.soft.pairs.tsv", [pairs_row("R1", "10", 0.5, 0.35, 0.7)], sample)
        code, p, _ = calls([a, b])
        assert code == 4 and "more than once with different numbers" in p["message"], p
        assert "fold x2 and x0.5" in p["message"] and "R1" in p["message"]


def test_a_shared_region_with_rows_of_no_sample_stops(calls, save, two):
    bare = save("bare.hard.pairs.tsv", [pairs_row("all", "10", 1.8, 1.4, 2.2, mode="hard")])
    code, p, _ = calls(two[:2], [bare])
    assert code == 4 and "do not say which Sample" in p["message"]


def test_tables_of_two_layers_stop(calls, save, two):
    other = save("o.soft.pairs.tsv", [{**pairs_row("all", "10", 0.5, 0.35, 0.7), "layer": "M"}], "S2")
    code, p, _ = calls([two[0], other])
    assert code == 4 and "different layers (L, M)" in p["message"]


def test_a_contacts_table_as_input_is_no_repeat(calls, save):
    """A contacts table has each pair in both directions, with the counts of its own direction."""
    ab = {**pairs_row("all", "10", 2.0, 1.5, 2.6), "row_total": 500.0}
    ba = {**ab, "a": "10", "b": "7", "obs": 101.0, "row_total": 400.0}
    code, p, t = calls([save("c.contacts.tsv", [ab, ba], "S1")])
    assert code == 0 and t["fold"].tolist() == [2.0], p
    assert not any("more than once" in w for w in p["warnings"])


def test_without_a_shared_name_the_tables_are_as_before(calls, save, tmp_path):
    """The bytes the command wrote before regions were named by Sample."""
    soft, hard = hand_tables()
    code, p, _ = calls([save("h.soft.pairs.tsv", soft, "S1")], [save("h.hard.pairs.tsv", hard, "S1")])
    assert code == 0 and p["result"]["regions_by_sample"] is None and p["result"]["samples"] == 1
    got = [hashlib.sha256((tmp_path / f"x.{k}.tsv").read_bytes()).hexdigest() for k in ("calls", "replication")]
    assert got == ["59fd24520416c488f44b8d893ff7d245441699c05fa627b5259f1d3f1d4f1de3",
                   "5ce77e0802136912481ff01184f40b400bec28f609c6986bd3be88e5731e3a23"]
    params = json.loads((tmp_path / "x.coloc-calls.provenance.json").read_text())["params"]
    assert "regions_by_sample" not in params


# ---------------------------------------------------------------------------------------------- the figures

def test_plot_coloc_stops_on_a_repeated_region(run_json, calls, two, tmp_path):
    tabs = []
    for i in (0, 1):
        code, _, t = calls(two[i:i + 1], two[i + 2:i + 3])
        tabs.append(str(tmp_path / f"c{i}.calls.tsv"))
        t.to_csv(tabs[-1], sep="\t", index=False)
    code, p = run_json("plot", "coloc", *tabs, "-o", str(tmp_path / "f"))
    assert code == 4 and "coloc calls A.soft.pairs.tsv,B.soft.pairs.tsv" in p["message"]
    assert "counted twice" in p["message"] and "--focus 7" in p["message"]
    # the same region at two radii: another reason, another advice
    for col, a, b, words in (("radius", 15, 30, "different radii (15, 30)"),
                             ("ring", "ring:15-30", "ring:15-60", "different rings (15-30, 15-60)")):
        for path, v in zip(tabs, (a, b)):
            pd.read_csv(tabs[0], sep="\t").assign(**{col: v}).to_csv(path + ".v.tsv", sep="\t", index=False)
        code, p = run_json("plot", "coloc", *[t + ".v.tsv" for t in tabs], "-o", str(tmp_path / "f"))
        assert code == 4 and words in p["message"] and "coloc calls" not in p["message"], p
    code, p, _ = calls(two[:2], two[2:])
    code, p = run_json("plot", "coloc", str(tmp_path / "x.calls.tsv"), "-o", str(tmp_path / "f"))
    assert code == 0 and p["result"]["cols"] == ["S1/all", "S2/all"]


def test_plot_neighbours_puts_whole_samples_together(run_json, save, tmp_path):
    s1, s2 = contacts("S1", 1), contacts("S2", 2)
    files = [save("S1.contacts.tsv", s1), save("S2.contacts.tsv", s2)]
    code, p = run_json("plot", "neighbours", *files, "-o", str(tmp_path / "f"))
    assert code == 0 and p["result"]["rois"] == ["S1/all", "S2/all"], p
    t = pd.read_csv(tmp_path / "f.neighbours.tsv", sep="\t", dtype={"a": str, "b": str})
    got = t[(t.a == "0") & (t.b == "1")].iloc[0]
    want = [next(r["obs"] for r in rows if r["a"] == "0" and r["b"] == "1") for rows in (s1, s2)]
    assert got["obs"] == sum(want) and got["n_regions"] == 2 and got["fold"] == pytest.approx(sum(want) / 400)
    code, p = run_json("plot", "neighbours", *files, "--by-roi", "-o", str(tmp_path / "g"))
    assert code == 0 and p["result"]["rois"] == ["S1/all", "S2/all"]
    other = save("o.contacts.tsv", contacts("S2", 2, layer="M"))
    code, p = run_json("plot", "neighbours", files[0], other, "-o", str(tmp_path / "f"))
    assert code == 4 and "different layers (L, M)" in p["message"]
    code, p = run_json("plot", "neighbours", files[0], files[0], "-o", str(tmp_path / "f"))
    assert code == 4 and "more than once" in p["message"]


# ---------------------------------------------------------------------------------------------- the functions

def test_the_functions_stop_on_a_name_of_several_samples(two):
    soft, hard = CX.read_pairs(two[:2]), CX.read_pairs(two[2:])
    ct = pd.DataFrame(contacts("S1", 1) + contacts("S2", 2))
    for call in (lambda: CX.make_calls(soft, None, "7", "15"), lambda: CX.make_calls(soft[:1], hard, "7", "15"),
                 lambda: CX.region_shares(ct, ["all"]), lambda: CX.panel_table(ct, "15", ["all"])):
        with pytest.raises(CX.ColocInputError, match=r"stands for several Samples \(D/S1, D/S2\)"):
            call()
    (s, h, none), renamed = CX.regions_apart([soft, hard, None])
    assert none is None and s["roi"].tolist() == h["roi"].tolist() == ["S1/all", "S2/all"] == list(renamed)
    assert soft["roi"].tolist() == ["all", "all"]                      # the tables given are not changed
    same, renamed = CX.regions_apart([soft[:1], hard[:1]])
    assert not renamed and len(same[0]) == 1
