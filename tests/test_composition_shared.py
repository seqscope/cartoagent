"""The composition sums are kept once, in cartoagent-lite (docs/adr/0022-cartoagent-lite-is-the-base.md):
summaries.slots, composition and composition_summary and the bar segments of `plot composition` are lite's, the
table cartoagent writes is lite's table plus the sample and dataset columns, lite's stop comes out as cartoagent's
error and its note as a warning, and no copy of the sums is left in cartoagent. Offline, made-up molecule tables."""

import inspect
import logging

import numpy as np
import pandas as pd
import pytest

from cartoagent import lite, summaries as S
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError

lc = lite.load("composition")


class FakeLayer:
    def __init__(self, lid, n, kind="decode"):
        self.ds, self.id, self.kind, self.n_labels = None, lid, kind, n
        self.names = {k: f"{lid}{k}" for k in range(n)}
        self.colors = pd.DataFrame({"K": range(n), "hex": [f"#0000{k:02x}" for k in range(n)]})


class Ds:
    sample, name = "s1", "d1"


@pytest.fixture()
def table():
    return pd.DataFrame({
        "gene": list("abcabc"), "count": [1, 2, 1, 3, 1, 1], "roi": ["r1"] * 3 + ["r2"] * 3,
        "A_K1": [0, 1, 2, 0, -1, 1], "A_P1": [0.7, 0.6, 1.0, 0.5, 0.0, 0.9],
        "A_K2": [1, 0, -1, 2, -1, 2], "A_P2": [0.3, 0.4, 0.0, 0.5, 0.0, 0.1],
        "A_K3": [-1] * 6, "A_P3": [0.0] * 6,
        "B_K1": [0, 0, 1, 1, 0, -1], "B_P1": [1.0] * 5 + [0.0]})


LA, LB = FakeLayer("A", 3), FakeLayer("B", 2, kind="cell")


def lite_layers():
    return [lc.Layer(ly.id, ly.n_labels, dict(ly.names), dict(zip(ly.colors["K"], ly.colors["hex"])))
            for ly in (LA, LB)]


@pytest.mark.parametrize("hard", [False, True])
def test_composition_is_lites_table_plus_identity(table, hard):
    ours = S.composition(Ds(), table, layers=[LA, LB], hard=hard)
    theirs = lc.composition(table, lite_layers(), hard=hard)
    assert list(ours.columns) == list(theirs.columns) + ["sample", "dataset"]
    pd.testing.assert_frame_equal(ours[list(theirs.columns)], theirs)
    assert set(ours["sample"]) == {"s1"} and set(ours["dataset"]) == {"d1"}
    assert ours.loc[ours.layer == "A", "color"].tolist()[:3] == ["#000000", "#000001", "#000002"]


def test_slots_and_summary_are_lites(table):
    for (k, w), (k2, w2) in zip(S.slots(table, "A"), lc.slots(table, "A")):
        assert np.array_equal(k, k2) and np.array_equal(w, w2)
    with pytest.raises(UserFixableError, match="no columns for layer 'nope'"):
        S.slots(table, "nope")
    comp = S.composition(Ds(), table, layers=[LA, LB])
    pd.testing.assert_frame_equal(S.composition_summary(comp, table, top=2), lc.summary(comp, table, top=2))
    assert S.SUMMARY_COLS is lc.SUMMARY_COLS


def test_widening_note_is_a_warning(table, caplog):
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        c = S.composition(Ds(), table, layers=[FakeLayer("A", 2)])
    assert len(c) == 6 and "A: label 2 >= n_labels 2; widening" in caplog.text


def test_empty_table_does_not_look_up_names():
    class Lazy(FakeLayer):
        @property
        def names(self):
            raise AssertionError("names of a layer are read only for a region with molecules")

        @names.setter
        def names(self, value):
            pass
    empty = pd.DataFrame({"count": [], "roi": [], "A_K1": [], "A_P1": []})
    assert list(S.composition(Ds(), empty, layers=[Lazy("A", 3)]).columns) == S.COMPOSITION_COLS


def test_plot_bars_are_lites(table, caplog):
    comp = S.composition(Ds(), table, layers=[LA, LB])
    args = (comp, ["A", "B"], ["r1", "r2"], 2, 0.01, True)
    assert PL.composition_bars(*args) == lc.bars(*args)
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        PL.composition_bars(comp, ["A"], ["r1"], 0, 0.0, False, keep={"A": [7]})
    assert "A: --keep label(s) [7] not in the table" in caplog.text


def test_no_copy_of_the_sums_in_cartoagent():
    for fn in (S.slots, S.composition, S.composition_summary, PL.composition_bars):
        assert "bincount" not in inspect.getsource(fn) and "groupby" not in inspect.getsource(fn), fn.__name__
