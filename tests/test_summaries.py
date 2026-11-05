"""cartoagent.summaries on a small synthetic molecule table: composition, crosstab, pseudobulk, the punkst
indexed-TSV writer, and (when the tools are built) punkst prob-dot and spatula pseudobulk cross-checks."""

import struct

import numpy as np
import pandas as pd
import pytest

from cartoagent import summaries as S, tools
from cartoagent.errors import UserFixableError


class FakeLayer:
    """Layer stand-in: summaries accept Layer objects directly (no Catalog needed)."""

    def __init__(self, lid, n, kind="decode"):
        self.ds, self.id, self.kind, self.n_labels = None, lid, kind, n
        self.names = {k: f"{lid}{k}" for k in range(n)}
        self.colors = pd.DataFrame({"K": range(n), "hex": ["#123456"] * n})

    @property
    def hard(self):
        return self.kind != "decode"

    @property
    def columns(self):
        return [f"{self.id}_{a}{i}" for i in range(1, (2 if self.hard else 4)) for a in "KP"]


@pytest.fixture()
def table():
    """6 molecules in two ROIs; soft layer A (3 labels, top-3) and hard layer B (2 labels)."""
    rng = np.random.default_rng(0)
    n = 6
    return pd.DataFrame({
        "x": rng.uniform(0, 900, n), "y": rng.uniform(0, 900, n), "gene": list("abcabc"),
        "count": [1, 2, 1, 3, 1, 1], "roi": ["r1"] * 3 + ["r2"] * 3,
        "A_K1": [0, 1, 2, 0, -1, 1], "A_P1": [0.7, 0.6, 1.0, 0.5, 0.0, 0.9],
        "A_K2": [1, 0, -1, 2, -1, 2], "A_P2": [0.3, 0.4, 0.0, 0.5, 0.0, 0.1],
        "A_K3": [-1] * 6, "A_P3": [0.0] * 6,
        "B_K1": [0, 0, 1, 1, 0, -1], "B_P1": [1.0] * 5 + [0.0]})


LA, LB = FakeLayer("A", 3), FakeLayer("B", 2, kind="cell")


def test_composition_soft_and_hard(table):
    c = S.composition(None, table, layers=[LA, LB])
    a1 = c[(c.roi == "r1") & (c.layer == "A")].set_index("K")
    # r1: mol0 count1 (0:.7, 1:.3), mol1 count2 (1:.6, 0:.4), mol2 count1 (2:1)
    assert a1.mass.tolist() == pytest.approx([1.5, 1.5, 1.0])
    assert a1.fraction.sum() == pytest.approx(1.0) and a1.coverage.iloc[0] == pytest.approx(1.0)
    assert a1.n_molecules.tolist() == [1, 1, 1] and a1.name.tolist() == ["A0", "A1", "A2"]
    a2 = c[(c.roi == "r2") & (c.layer == "A")]
    assert a2.coverage.iloc[0] == pytest.approx(4 / 5)          # unlabeled molecule (count 1) of 5
    h = S.composition(None, table, layers=[LA], hard=True)
    assert h[h.roi == "r1"].mass.tolist() == [1.0, 2.0, 1.0]
    assert set(S.COMPOSITION_COLS) <= set(c.columns) and {"sample", "dataset"} <= set(c.columns)


def test_crosstab_joint_expected(table):
    ct = S.crosstab(None, table, LA, LB)
    r1 = ct[ct.roi == "r1"].set_index(["K_a", "K_b"])
    # joint(0, 0) = 1*.7 + 2*.4 ; joint(1, 0) = 1*.3 + 2*.6 ; joint(2, 1) = 1
    assert r1.at[(0, 0), "joint"] == pytest.approx(1.5) and r1.at[(1, 0), "joint"] == pytest.approx(1.5)
    assert r1.at[(2, 1), "joint"] == pytest.approx(1.0) and r1.at[(2, 0), "joint"] == 0
    tot = r1.joint.sum()
    assert r1.at[(0, 0), "expected"] == pytest.approx(1.5 * 3.0 / tot)
    assert r1.at[(2, 1), "log2oe"] > 0 > r1.at[(2, 0), "log2oe"]
    with pytest.raises(UserFixableError):
        S.crosstab(None, table, LA, LA)


def test_pseudobulk_and_filter(table, tmp_path):
    pb = S.pseudobulk(None, table, LA)
    r1 = pb["r1"].set_index("gene")
    assert list(pb["r1"].columns) == ["gene", "0", "1", "2"]
    assert r1.loc["b"].tolist() == pytest.approx([0.8, 1.2, 0.0])
    total = sum(t.iloc[:, 1:].to_numpy().sum() for t in pb.values())
    comp = S.composition(None, table, layers=[LA])
    assert total == pytest.approx(comp[comp.layer == "A"].mass.sum())
    kept, dropped = S.filter_min_count(pb["r1"], 1.5)
    assert dropped == 2 and kept.gene.tolist() == ["b"]
    out = S.write_punkst_pseudobulk(pb["r1"], tmp_path / "pb.tsv")
    assert out.read_text().startswith("Feature\t0\t1\t2\n")


def test_missing_layer_columns(table):
    with pytest.raises(UserFixableError):
        S.composition(None, table, layers=[FakeLayer("Z", 2)])


def test_write_indexed_tsv_layout(tmp_path):
    x, y = np.array([10.0, 600.0, 20.0]), np.array([10.0, 10.0, 700.0])
    K = np.array([[0], [1], [0]])
    P = np.array([[1.0], [0.5], [0.25]])
    pre = S.write_indexed_tsv(tmp_path / "m", x, y, [("a", K, P)])
    raw = (tmp_path / "m.index").read_bytes()
    assert raw[:8] == S.INDEX_MAGIC and len(raw) == 56 + 3 * 48       # three 500 um tiles
    body = (tmp_path / "m.tsv").read_bytes()
    st, en, n = struct.unpack_from("<QQI", raw, 56)
    assert n == 1 and body[st:en].decode().startswith("10.000\t10.000\t0\t1")
    assert pre.name == "m"


needs_punkst = pytest.mark.skipif(not tools.find_binary("punkst"), reason="punkst not built")
needs_spatula = pytest.mark.skipif(not tools.find_binary("spatula"), reason="spatula not built")


@needs_punkst
def test_probdot_matches_python_joint(table, tmp_path):
    tools.configure()
    ct = S.crosstab(None, table, LA, LB)
    check = S.add_log10p(ct, table, None, LA, LB, workdir=tmp_path)
    assert all(v["max_rel_diff"] < 1e-4 for v in check.values())
    assert ct.log10p.notna().any()


@needs_spatula
def test_spatula_pseudobulk_matches_python(table, tmp_path):
    tools.configure()
    pbs = S.pseudobulk(None, table, LA)
    res = S.verify_pseudobulk(None, table, LA, pbs, workdir=tmp_path)
    assert all(v["max_abs_diff"] < 1e-4 for v in res.values())
