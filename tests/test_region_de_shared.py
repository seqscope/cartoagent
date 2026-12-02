"""The tables of `de region` and `markers --compare` and what `plot de` shows are kept once, in cartoagent-lite
(docs/adr/0022-cartoagent-lite-is-the-base.md): de.tidy_pixel, tidy_da, filter_max_pval and summarize,
markers.tidy_compare and the ranking, and plot's de_sides, de_significant, de_top_genes and factor order are lite's;
cartoagent passes its own false discovery rate (stats.bh_from_log10p), builds punkst's arguments from lite's lists,
and turns lite's stop into its own error. Offline, made-up punkst tables."""

import inspect

import numpy as np
import pandas as pd
import pytest

from cartoagent import lite, stats as ST
from cartoagent.commands import de as DE, markers as MK, plot as PL
from cartoagent.errors import UserFixableError

rde = lite.load("region_de")
pr = lite.load("punkst_run")
NAMES = {0: "zero", 1: "one"}


@pytest.fixture()
def prefix(tmp_path):
    pre = tmp_path / "t"
    (tmp_path / "t.A_vs_B.tsv").write_text(
        "Slice\tFeature\tBeta\tlog10p\tPi0\tPi1\tTotalCount\n0\tG1\t1.5\t12\t0.1\t0.2\t50\n0\tG2\t-0.8\t3\t0.1\t0.2\t50\n"
        "1\tG1\t-2\t30\t0.1\t0.2\t50\n1\tG4\t0.4\tinf\t0.1\t0.2\t50\n")
    (tmp_path / "t.A_vs_B.da.tsv").write_text(
        "Slice\tCount0\tCount1\tFC\tChi2\tlog10p\n0\t100\t300\t2.5\t9\t4\n1\t80\t20\t0.4\t7\t3\n")
    (tmp_path / "t.nobs.tsv").write_text(
        "Slice\tData\tnUnits\tTotalCount\n0\tA\t30\t100\n0\tB\t40\t300\n1\tA\t20\t80\n1\tB\t4\t20\n")
    (tmp_path / "t.sums.tsv").write_text(
        "Slice\tData\tFeature\tTotalCount\n0\tA\tG1\t0.4\n0\tB\tG1\t25\n0\tA\tG2\t20\n0\tB\tG2\t9\n1\tA\tG1\t40\n")
    return str(pre)


def test_tidy_tables_are_lites_with_cartoagents_fdr(prefix):
    ours = DE.tidy_pixel(prefix, "A", "B", NAMES, 10)
    theirs = rde.tidy_pixel(prefix, "A", "B", NAMES, 10, fdr=ST.bh_from_log10p)
    pd.testing.assert_frame_equal(ours, theirs)
    assert np.array_equal(ours["fdr"].to_numpy(), ST.bh_from_log10p(ours["log10p"]))
    assert np.allclose(rde.fdr_from_log10p(ours["log10p"]), ours["fdr"]), "lite's own correction gives the same"
    pd.testing.assert_frame_equal(DE.tidy_da(prefix, "A", "B", NAMES, 10), rde.tidy_da(prefix, "A", "B", NAMES, 10))
    assert DE.filter_max_pval is rde.filter_max_pval and DE.summarize is rde.summarize
    assert DE.TIDY_COLS is rde.TIDY_COLS and DE.bh_fdr is ST.bh_from_log10p
    with pytest.raises(UserFixableError, match="punkst wrote no"):
        DE.tidy_pixel(prefix + "-none", "A", "B", NAMES)
    with pytest.raises(UserFixableError, match="punkst wrote no"):
        DE.tidy_da(prefix + "-none", "A", "B", NAMES)


def test_no_copy_of_the_tables_is_left():
    for fn in (DE.tidy_pixel, DE.tidy_da, MK.tidy_compare, MK._rank, MK._base_tidy):
        assert "_rde." in inspect.getsource(fn), fn.__name__
    assert "def _add_nobs" not in inspect.getsource(DE) and "def summarize(" not in inspect.getsource(DE)


def test_punkst_arguments_come_from_lite(monkeypatch):
    class Ly:
        decode_id, n_labels = "m-pixel", 12
    assert DE.pmtiles_flags(Ly, "f.txt") == ["--pmtiles-feature-field", "gene", "--pmtiles-count-field", "count",
                                             "--pmtiles-factor-prefix", "m-pixel", "--K", 12, "--features", "f.txt"]
    ran = []
    monkeypatch.setattr(MK.tools, "run", lambda cmd: ran.append(cmd))
    thr = dict(min_fc=2, max_pval=0.01, min_count=5, min_gene_total=20)
    out = MK.run_dechisq(["a.tsv", "b.tsv"], "o.tsv", **thr)
    assert ran[-1] == ["punkst", *pr.de_chisq_pair_args("a.tsv", "b.tsv", "o.tsv", **thr)]
    assert "--neighbor-k" not in ran[-1] and set(out) == {"main"}
    out = MK.run_dechisq(["a.tsv"], "o.tsv", neighbors=3, **thr)
    assert ran[-1] == ["punkst", *pr.de_chisq_args("a.tsv", "o.tsv", neighbors=3, **thr)]
    assert ran[-1][-2:] == ["--neighbor-k", 3] and str(out["neighbors"]) == "o.1vsNeighbors.tsv"


def test_compare_table_is_lites(tmp_path, caplog):
    raw = tmp_path / "c.tsv"
    raw.write_text("gene\tfactor\tChi2\tpval\tFoldChange\tgene_total\tlog10pval\tCount1\tCount2\n"
                   "G1\t0\t50\t\t3.0\t40\t11\t30\t10\nG2\t0\t20\t\t0.2\t60\t5\t10\t50\nG3\t0\t30\t\t0.5\t30\t7\t10\t20\n")
    pa = pd.DataFrame({0: [30.0, 10, 10]}, index=["G1", "G2", "G3"])
    pb = pd.DataFrame({0: [10.0, 50, 20]}, index=["G1", "G2", "G3"])
    with caplog.at_level("INFO", logger="cartoagent"):
        ours = MK.tidy_compare(raw, pa, pb, "A", "B", "m", NAMES, top=1)
    pd.testing.assert_frame_equal(ours, rde.tidy_compare(raw, pa, pb, "A", "B", "m", NAMES, top=1))
    assert "kept the top 1 genes per label: 2 of 3 rows" in caplog.text, "lite's note is cartoagent's log line"
    assert MK.MARKER_COLS is rde.MARKER_COLS and MK.COMPARE_COLS is rde.COMPARE_COLS
    with pytest.raises(UserFixableError, match="de-chisq wrote no"):
        MK.tidy_compare(tmp_path / "none.tsv", pa, pb, "A", "B", "m", NAMES)


def test_volcano_choices_are_lites(prefix):
    assert PL.de_sides is rde.de_sides and PL.de_significant is rde.de_significant
    assert PL.de_top_genes is rde.de_top_genes
    t = DE.tidy_pixel(prefix, "A", "B", NAMES, 10)
    sig = PL.de_significant(t)
    assert PL.de_factor_order(t, sig, None, 12) == ([0], [])
    assert PL.de_factor_order(t, sig, [1, 0], 12) == ([1, 0], [])
    with pytest.raises(UserFixableError, match=r"factor\(s\) \[7\] not in the DE table"):
        PL.de_factor_order(t, sig, [7], 12)
    with pytest.raises(UserFixableError, match="no significant rows"):
        PL.de_factor_order(t, sig & False, None, 12)
    src = inspect.getsource(PL._volcano)
    assert "_rde.volcano_ymax" in src and "_rde.label_positions" in src
