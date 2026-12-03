"""The crosstab sums are kept once, in cartoagent-lite (docs/adr/0022-cartoagent-lite-is-the-base.md):
summaries.joint_matrix and crosstab, stats.table_agreement, the cell-label join of molecules.attach_cell_layer, the
rows and columns `plot crosstab` shows and the spatial tables of compare-models are lite's; the table cartoagent
writes is lite's plus the sample and dataset columns; and each gives what cartoagent's own code gave before the move
(kept here as written then). Offline, made-up molecule tables with cell ids."""

import inspect
import logging
import math

import numpy as np
import pandas as pd
import pytest

from cartoagent import compare as CM, lite, molecules as M, stats, summaries as S
from cartoagent.commands import crosstab as XC, plot as PL
from cartoagent.errors import UserFixableError

lx = lite.load("crosstab")
lc = lite.load("composition")
lm = lite.load("compare_models")


class FakeLayer:
    def __init__(self, lid, n, kind="decode"):
        self.ds, self.id, self.kind, self.n_labels = None, lid, kind, n
        self.names = {k: f"{lid}{k}" for k in range(n)}
        self.colors = pd.DataFrame({"K": range(n), "hex": [f"#0000{k:02x}" for k in range(n)]})
        self.hard = kind != "decode"


class Ds:
    sample, name = "s1", "d1"


def make_table(n=400, seed=5):
    rng = np.random.default_rng(seed)
    k1 = rng.integers(-1, 4, n)
    p1 = np.where(k1 >= 0, rng.uniform(0.4, 1.0, n), 0.0)
    k2 = np.where(k1 >= 0, (k1 + 1) % 4, -1)
    b = rng.integers(-1, 3, n)
    return pd.DataFrame({
        "x": rng.uniform(0, 100, n).round(2), "y": rng.uniform(0, 100, n).round(2),
        "gene": rng.choice(list("abc"), n), "count": rng.integers(1, 4, n),
        "cell_id": [f"c{i}" if i >= 0 else "UNASSIGNED" for i in rng.integers(-1, 30, n)],
        "roi": np.where(np.arange(n) < n // 2, "r1", "r2"),
        "A_K1": k1, "A_P1": p1, "A_K2": k2, "A_P2": np.where(k1 >= 0, 1 - p1, 0.0),
        "A_K3": -1, "A_P3": 0.0, "B_K1": b, "B_P1": (b >= 0).astype(float)})


LA, LB = FakeLayer("A", 4), FakeLayer("B", 3, kind="cell")


# ---------------------------------------------------------------- cartoagent's code before the move

def old_joint_matrix(df, la, lb, na, nb, hard=False):
    J = np.zeros(na * nb)
    sb = S.slots(df, lb.id, hard)
    for ka, wa in S.slots(df, la.id, hard):
        for kb, wb in sb:
            ok = (ka >= 0) & (kb >= 0)
            if not ok.any():
                continue
            cnt = df["count"].to_numpy(dtype=float)[ok]
            J += np.bincount(ka[ok] * nb + kb[ok], weights=wa[ok] * wb[ok] / cnt, minlength=na * nb)
    return J.reshape(na, nb)


def old_crosstab(ds, df, la, lb, hard=False):
    na, nb = la.n_labels, lb.n_labels
    names_a = [la.names.get(k, str(k)) for k in range(na)]
    names_b = [lb.names.get(k, str(k)) for k in range(nb)]
    out = []
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        J = old_joint_matrix(g, la, lb, na, nb, hard)
        rs, cs, tot = J.sum(1), J.sum(0), J.sum()
        both = (g[f"{la.id}_K1"].to_numpy() >= 0) & (g[f"{lb.id}_K1"].to_numpy() >= 0)
        cnt = g["count"].to_numpy(dtype=float)
        ia, ib = np.nonzero(rs > 0)[0], np.nonzero(cs > 0)[0]
        KA, KB = np.repeat(ia, len(ib)), np.tile(ib, len(ia))
        joint = J[KA, KB]
        exp = rs[KA] * cs[KB] / tot if tot > 0 else np.zeros(len(KA))
        out.append(pd.DataFrame({
            "roi": roi_name, "layer_a": la.id, "K_a": KA, "name_a": [names_a[k] for k in KA],
            "layer_b": lb.id, "K_b": KB, "name_b": [names_b[k] for k in KB], "joint": joint,
            "expected": exp, "log2oe": np.log2((joint + 0.5) / (exp + 0.5)),
            "frac_of_a": joint / rs[KA], "frac_of_b": joint / cs[KB], "log10p": np.nan,
            "total": tot, "both_coverage": cnt[both].sum() / cnt.sum() if cnt.sum() else np.nan,
            "sample": ds.sample, "dataset": ds.name}))
    return pd.concat(out, ignore_index=True)


def old_table_agreement(table):
    J = np.asarray(table, np.float64)
    J = J[J.sum(axis=1) > 0][:, J.sum(axis=0) > 0] if J.size else J
    n = float(J.sum()) if J.size else 0.0
    if n <= 0 or min(J.shape) < 2:
        return {"nmi": math.nan, "ari": math.nan, "n": n}
    pa, pb, pj = J.sum(axis=1) / n, J.sum(axis=0) / n, J / n
    nz = pj > 0
    mi = float((pj[nz] * np.log(pj[nz] / np.outer(pa, pb)[nz])).sum())
    ha, hb = float(-(pa * np.log(pa)).sum()), float(-(pb * np.log(pb)).sum())

    def c2(x):
        return float((x * (x - 1) / 2).sum())

    sij, sa, sb = c2(J), c2(J.sum(axis=1)), c2(J.sum(axis=0))
    exp = sa * sb / (n * (n - 1) / 2) if n > 1 else math.nan
    mx = (sa + sb) / 2
    return {"nmi": max(0.0, 2 * mi / (ha + hb)) if ha + hb > 0 else math.nan,
            "ari": (sij - exp) / (mx - exp) if n > 1 and mx != exp else math.nan, "n": n}


def old_attach(df, lid, lab):
    lab = lab.dropna().drop_duplicates("cell_id")
    lut = pd.Series(pd.to_numeric(lab["K"], errors="coerce").values, index=lab["cell_id"].astype(str))
    cid = df["cell_id"].astype(str)
    k = cid.map(lut)
    in_cell = ~cid.isin(("UNASSIGNED", "", "nan", "NA", "-1")) & df["cell_id"].notna()
    unresolved = int((in_cell & k.isna()).sum())
    k = k.fillna(-1).astype("int16")
    df[f"{lid}_K1"] = k.values
    df[f"{lid}_P1"] = (k.values >= 0).astype("float32")
    return {"n_molecules": len(df), "in_cell": int(in_cell.sum()), "labeled": int((k >= 0).sum()),
            "unresolved_cells": unresolved}


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("hard", [False, True])
def test_crosstab_is_what_it_was(hard):
    t = make_table()
    ours = S.crosstab(Ds(), t, LA, LB, hard=hard)
    # 2026-12-02: the table gained a column after log10p (punkst's log2 fold change of a pair, log2 of observed over
    # expected, tile-op --prob-dot), named log2or until 2026-12-03 and log2fc since. It is empty until punkst's test
    # fills it; every other column is what it was.
    assert list(ours.columns).index("log2fc") == list(ours.columns).index("log10p") + 1 and ours["log2fc"].isna().all()
    assert "log2or" not in ours.columns
    pd.testing.assert_frame_equal(ours.drop(columns="log2fc"), old_crosstab(Ds(), t, LA, LB, hard=hard),
                                  check_exact=True)
    theirs = lx.crosstab(t, lc.Layer("A", 4, dict(LA.names)), lc.Layer("B", 3, dict(LB.names)), hard=hard)
    assert list(ours.columns) == list(theirs.columns) + ["sample", "dataset"]
    pd.testing.assert_frame_equal(ours[list(theirs.columns)], theirs, check_exact=True)
    g = t[t.roi == "r1"]
    assert np.array_equal(S.joint_matrix(g, LA, LB, 4, 3, hard), old_joint_matrix(g, LA, LB, 4, 3, hard))
    assert S.CROSSTAB_COLS is lx.CROSSTAB_COLS and S.PSEUDO == 0.5


def test_crosstab_stops_and_warnings(caplog):
    t = make_table()
    with pytest.raises(UserFixableError, match="--a and --b must be different layers"):
        S.crosstab(Ds(), t, LA, FakeLayer("A", 4))
    with pytest.raises(UserFixableError, match="no columns for layer 'Z'"):
        S.crosstab(Ds(), t, LA, FakeLayer("Z", 4))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        ct = S.crosstab(Ds(), t, FakeLayer("A", 2), LB)
    assert "A: label 3 >= n_labels 2; widening" in caplog.text and set(ct["K_a"]) == {0, 1, 2, 3}
    assert set(ct.loc[ct.K_a == 3, "name_a"]) == {"3"}, "a label beyond the declared ones is named by its number"


def test_colors_and_summary():
    t = make_table()
    ct = XC.add_colors(S.crosstab(Ds(), t, LA, LB), LA, LB)
    assert ct["color_a"].iloc[0] == "#000000" and set(ct["color_b"]) == {"#000000", "#000001", "#000002"}
    summ = XC.summarize(ct, top=2)
    assert [s["roi"] for s in summ] == ["r1", "r2"] and len(summ[0]["top"]) == 2
    J = ct[ct.roi == "r1"].pivot_table(index="K_a", columns="K_b", values="joint", aggfunc="sum").to_numpy()
    want = old_table_agreement(J)
    assert summ[0]["nmi"] == round(want["nmi"], 4) and summ[0]["ari"] == round(want["ari"], 4)


@pytest.mark.parametrize("table", [np.diag([5.0, 7.0, 3.0]), np.outer([10, 20, 30], [5, 15]), [[4, 6]], [],
                                   [[3.5, 0.5, 0.0], [0.25, 4.0, 1.0], [0.0, 0.0, 0.0]]])
def test_table_agreement_is_what_it_was(table):
    got, want = stats.table_agreement(table), old_table_agreement(table)
    assert got.keys() == want.keys()
    for k in got:
        assert got[k] == want[k] or (math.isnan(got[k]) and math.isnan(want[k])), k
    assert stats.table_agreement(table).keys() == lx.agreement(table).keys()


def test_cell_join_is_what_it_was(monkeypatch):
    t = make_table().drop(columns=["B_K1", "B_P1"])
    t.loc[3, "cell_id"] = None
    lab = pd.DataFrame({"cell_id": [f"c{i}" for i in range(25)] + ["c0"],
                        "K": [float(i % 3) if i % 7 else np.nan for i in range(25)] + [2.0]})
    a, b = t.copy(), t.copy()
    want = old_attach(a, "B", lab)
    monkeypatch.setattr(M, "_cell_label_table", lambda *args, **kw: (lab, "cells.pmtiles"))

    class Reg:
        name = "r"
    got = M.attach_cell_layer(b, None, FakeLayer("B", 3, kind="cell"), Reg(), route="pmtiles")
    pd.testing.assert_frame_equal(a, b, check_exact=True)
    assert got == {"layer": "B", "how": "cell_id", "source": "cells.pmtiles", **want}
    assert list(got) == ["layer", "how", "source", "n_molecules", "in_cell", "labeled", "unresolved_cells"]
    assert M.NO_CELL is lc.NO_CELL and M.CELL_MARGIN == 60.0
    assert np.array_equal(S.has_cell_id(b), lc.in_cell(b)) and not S.has_cell_id(b)[3]


def test_plot_selection_is_lites():
    ct = S.crosstab(Ds(), make_table(), LA, LB)
    d = ct[ct.roi == "r1"]
    for kw in ({}, {"min_share": 0.3}, {"top_rows": 2, "cols_k": [2, 0, 9]}):
        ours, theirs = PL.crosstab_select(d, **kw), lx.select(d, **kw)
        for x, y in zip(ours[:3], theirs[:3]):
            assert x.equals(y)
        assert ours[3] == theirs[3]
    for value in ("frac_of_a", "log2oe"):
        v1, j1, d1 = PL.crosstab_matrix(d, value, min_cell=30.0)
        v2, j2, d2 = lx.matrix(d, value, min_cell=30.0)
        assert v1.equals(v2) and j1.equals(j2) and d1 == d2


class Ref:
    def __init__(self, label, ks):
        self.label, self.ks, self.names = label, ks, {k: f"{label}{k}" for k in ks}
        self.sample, self.dataset = "s", "d"

        class _D:
            sample, name = "s", "d"
        self.ds = _D()


def test_spatial_tables_are_what_they_were():
    t = make_table()
    t = t.rename(columns={c: c.replace("A_", "a_").replace("B_", "b_") for c in t.columns})
    a, b = Ref("m:A", [0, 1, 2, 3]), Ref("m:B", [0, 1, 2])
    ct = CM.spatial_crosstab(a, b, t, coverage=0.97)
    la, lb = FakeLayer("a", 4), FakeLayer("b", 3)
    la.names, lb.names = a.names, b.names
    want = old_crosstab(Ds(), t, la, lb).assign(layer_a="m:A", layer_b="m:B", both_coverage=0.97, sample="s|s",
                                                dataset="d|d")
    # 2026-12-02: the column log2fc (punkst's log2 fold change, after log10p; log2or until 2026-12-03) is new and
    # empty without punkst's test
    assert ct["log2fc"].isna().all()
    pd.testing.assert_frame_equal(ct.drop(columns="log2fc"), want, check_exact=True)
    assert CM.add_spatial is lm.add_spatial and CM.spatial_agreement is lm.spatial_agreement
    pairs = pd.DataFrame([(i, j, 0.5) for i in range(4) for j in range(3)], columns=["K_a", "K_b", "similarity"])
    matched = pd.DataFrame({"status": ["matched"] * 3, "K_a": [0, 1, 2], "K_b": [0, 1, 2], "similarity": [0.9] * 3})
    p2, m2 = CM.add_spatial(pairs, matched, ct)
    j = ct.groupby(["K_a", "K_b"])["joint"].sum()
    assert np.isclose(p2.set_index(["K_a", "K_b"])["spatial_joint"].sort_index(), j.sort_index()).all()
    assert {"spatial_best_b", "spatial_agrees", "empty_factor"} <= set(m2.columns)
    assert CM.spatial_agreement(m2)["n_matched"] == 3


def test_spatial_pvalues_stay_in_cartoagent(monkeypatch):
    t = make_table()
    t = t.rename(columns={c: c.replace("A_", "a_").replace("B_", "b_") for c in t.columns})
    seen = []

    def fake(g, sa, sb, hard=False, workdir=None, keep=None):
        seen.append((sa.id, sb.id, workdir))
        return pd.DataFrame({"K_a": [0], "K_b": [1], "Joint": [1.0], "log10p": [12.5]})
    monkeypatch.setattr(S, "probdot_cross", fake)
    ct = CM.spatial_crosstab(Ref("A", [0, 1, 2, 3]), Ref("B", [0, 1, 2]), t, pvalue=True, workdir="w")
    assert seen == [("a", "b", "w")] * 2 and set(ct.loc[(ct.K_a == 0) & (ct.K_b == 1), "log10p"]) == {12.5}
    assert ct["log10p"].notna().sum() == 2


def test_no_copy_of_the_sums_in_cartoagent():
    for fn in (S.joint_matrix, S.crosstab, stats.table_agreement, M.attach_cell_layer, CM.spatial_crosstab,
               PL.crosstab_select, PL.crosstab_matrix):
        src = inspect.getsource(fn)
        assert "bincount" not in src and "pivot_table" not in src and "np.log" not in src, fn.__name__
