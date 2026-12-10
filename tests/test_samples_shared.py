"""The Sample-level code that cartoagent takes from cartoagent-lite (docs/adr/0022, docs/adr/0002 as amended):
the tests written in Python that both packages need are one file of lite, and cartoagent/stats.py hands them on;
cartoagent/samplestats.py and `plot da` are lite's samples.py; `de samples` writes its contrast file and builds
punkst's arguments with lite's code. Offline: no network, no punkst."""
import numpy as np
import pandas as pd
import pytest

from cartoagent import lite, samplestats as SS, stats as ST
from cartoagent.commands import de as DE
from cartoagent.commands._plot import da as PD
from cartoagent.errors import UserFixableError

T = lite.load("stat_tests")
S = lite.load("samples")
SD = lite.load("sample_de")
PR = lite.load("punkst_run")


def test_one_copy_of_the_python_tests():
    assert ST.bh is T.bh and ST.bh_from_log10p is T.bh_from_log10p
    assert ST.perm_ranksum is T.perm_ranksum and ST.icc_oneway is T.icc_oneway and ST.ICCResult is T.ICCResult
    assert DE.bh_fdr is T.bh_from_log10p
    lp = np.array([12.0, 3.0, np.nan, np.inf, 0.1])
    rde = lite.load("region_de")
    assert np.array_equal(rde.fdr_from_log10p(lp), T.bh_from_log10p(lp), equal_nan=True)
    # values from cartoagent/stats.py before the move (5aa9141): the same draws for the same seed
    vals, labs = np.array([1, 2, 3, 4, 10, 11, 12, 13, 14.0]), np.array(["A"] * 4 + ["B"] * 5)
    assert ST.perm_ranksum(vals, labs, n_perm=20000, seed=0) == pytest.approx(0.015499225038748062, abs=0)
    rng = np.random.default_rng(5)
    y = np.repeat([0.0, 1.0, 2.0, 3.0], 3) + rng.normal(0, 0.05, 12)
    res = ST.icc_oneway(y, np.repeat(["d1", "d2", "d3", "d4"], 3), n_perm=2000, seed=0)
    assert res.icc == pytest.approx(0.9987889455453892, rel=1e-12) and res.p == pytest.approx(0.0004997501249375312)


def test_stat_tests_need_numpy_only():
    import re
    src = open(T.__file__).read()
    # the module may name scipy in a comment; it must not import it
    assert not re.search(r"^\s*(import|from)\s+(scipy|pandas)\b", src, re.M)


def test_samplestats_is_lites():
    for name in ("abundance_shift", "patterns", "replicate_table", "share_matrix", "shares_from_composition",
                 "block_shares", "similarity", "sex_table_raw", "sex_table_pseudobulk", "enriched_table",
                 "find_pairs", "paired_folds", "contrasts", "min_design_p", "unreplicated", "shares_long",
                 "summarize"):
        assert getattr(SS, name) is getattr(S, name), name
    assert SS.PSEUDO == 1e-5 and SS.DEFAULT_MARKERS is S.DEFAULT_MARKERS and SS.REST == "rest"


def test_plot_da_takes_its_choices_from_lite():
    W = pd.DataFrame({0: [0.7, 0.6, 0.3, 0.2], 1: [0.3, 0.4, 0.7, 0.8]}, index=list("abcd"))
    g = ["x", "x", "y", "y"]
    tab = SS.abundance_shift(W, g, ["x", "y"], n_perm=200)
    shares = SS.shares_long(W, list("abcd"), dict(zip("abcd", g)), ["x", "y"], {}, pd.Series(1.0, index=list("abcd")))
    assert PD.group_order(shares) == ["x", "y"] and PD.pick_contrast(tab, ["x", "y"]) == "x_vs_y"
    assert PD.pick_factors(tab, shares, "x_vs_y", "1,0") == [1, 0]
    assert PD.pick_factors(tab, shares, "x_vs_y", None, 1) == S.pick_factors(tab, shares, "x_vs_y", None, 1)
    assert PD.stat_text is S.stat_text and PD.GROUP_COLORS is S.GROUP_COLORS
    with pytest.raises(UserFixableError, match="--contrast q_vs_r not in the table"):
        PD.pick_contrast(tab, ["x", "y"], "q_vs_r")
    with pytest.raises(UserFixableError, match="--factors takes Factor ids"):
        PD.pick_factors(tab, shares, "x_vs_y", "one")
    with pytest.raises(UserFixableError, match=r"--factors \[7\] not in the table"):
        PD.pick_factors(tab, shares, "x_vs_y", "7")


def test_de_samples_contrast_file_and_arguments(tmp_path):
    pairs, names = SD.pair_contrasts(["a", "b", "c"])
    text = SD.contrast_text([("u1",), ("u2",), ("u3",)], ["r1", "r2", "r3"], ["a", "b", "c"], names,
                            SD.pair_signs(3, pairs))
    # the text `de samples` wrote before the move
    assert text == ("pmtiles\tregion\tlabel\ta_vs_b\ta_vs_c\tb_vs_c\nu1\tr1\ta\t-1\t-1\t0\nu2\tr2\tb\t1\t0\t-1\n"
                    "u3\tr3\tc\t0\t1\t1\n")
    f = tmp_path / "c.tsv"
    f.write_text(text)
    d = DE.read_contrast_file(f)
    assert d["contrasts"]["a_vs_c"] == (["a"], ["c"]) and d["has_region"] and DE._group_label(["a", "b"]) == "a+b"
    with pytest.raises(UserFixableError, match="no such file"):
        DE.read_contrast_file(tmp_path / "none.tsv")
    assert DE.CONTRAST_META is SD.CONTRAST_META and "confusion" in DE.CONTRAST_META
    a = PR.multi_conditional_de_args(["--contrast", "c.tsv"], ["--K", 4], "out", grid_size=20, min_count=10,
                                     min_gene_total=30, threads=8, perm=5, seed=2)
    assert a == ["multi-conditional-de-pixel", "--contrast", "c.tsv", "--K", 4, "--grid-size", 20, "--min-count",
                 10, "--min-count-per-feature", 30, "--threads", 8, "--perm", 5, "--seed", 2, "--out", "out"]
