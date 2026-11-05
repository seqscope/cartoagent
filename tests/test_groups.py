"""cartoagent.groups: groups file format, rule matching, drafting, remapping molecule tables and aggregating
finished composition / crosstab tables. Synthetic inputs only."""

import sys
import types

import numpy as np
import pandas as pd
import pytest

from cartoagent import groups as G
from cartoagent.errors import UserFixableError

GROUPS = """# test groups
group\tcolor\torder\tbackground
Podocyte\t#00e5ff\t1\tfalse
Endothelial\t#ff8c00\t2\t
Mesangial\t\t3\tno
All_Other\t#bdbdbd\t9\ttrue

layer\tlabel\tgroup\tname
t12_f48\t27\tPodocyte\tignored
t12-f48\t25\tEndothelial
t12-f48\t1\tEndothelial
xeniumranger\tPodocyte*\tPodocyte
xeniumranger\tEndothelium*\tEndothelial
xeniumranger\tMesangial*\tMesangial
topact\tpod\tPodocyte
topact\tENDO\tEndothelial
topact\tOther\tMix
*\t*\tAll_Other
"""


def _canonical_layer_id(layer):   # copy of the data layer's helper, used only while dataset.py is missing
    s = str(layer).strip().replace("_", "-")
    cell = s.endswith("-cell")
    s = s[:-len("-cell")] if cell else s
    s = s[:-len("-pixel")] if s.endswith("-pixel") else s
    return s + ("-cell" if cell else "")


@pytest.fixture(autouse=True)
def _dataset_ids(monkeypatch):
    try:
        import cartoagent.dataset  # noqa: F401
    except ImportError:
        monkeypatch.setitem(sys.modules, "cartoagent.dataset",
                            types.SimpleNamespace(canonical_layer_id=_canonical_layer_id))


@pytest.fixture()
def gfile(tmp_path):
    p = tmp_path / "t.groups.tsv"
    p.write_text(GROUPS)
    return p


class FakeLayer:
    def __init__(self, lid, names, kind="decode"):
        self.ds, self.id, self.kind = None, lid, kind
        self.names, self.n_labels, self.colors = names, len(names), None

    @property
    def top_k(self):
        return 3 if self.kind == "decode" else 1


def test_load_groups_table(gfile):
    g = G.load_groups(gfile)
    assert g.names == ["Podocyte", "Endothelial", "Mesangial", "All_Other", "Mix"]   # Mix appended (map only)
    assert g.index("Podocyte") == 0 and g.index("Mix") == 4 and g.index(G.UNGROUPED) == 5
    assert g.is_background("All_Other") and not g.is_background("Endothelial")
    assert g.color("Podocyte") == "#00e5ff" and g.color("Mesangial").startswith("#")
    with pytest.raises(UserFixableError):
        g.index("nope")


def test_rule_precedence(gfile):
    g = G.load_groups(gfile)
    assert g.group_of("t12-f48", 27) == "Podocyte"
    assert g.group_of("t12_f48_pixel", 25) == "Endothelial"          # any spelling of the layer id
    assert g.group_of("t12-f48", 3) == "All_Other"                    # '*' fallback
    assert g.group_of("xeniumranger-cell", 4, "Podocyte_1") == "Podocyte"   # model rule covers -cell
    assert g.group_of("topact", 0, "POD") == "Podocyte"                # exact name, case-insensitive
    assert g.group_of("topact", 9, "Other") == "Mix"


def test_unmatched_is_ungrouped(tmp_path, caplog):
    p = tmp_path / "g.tsv"
    p.write_text("layer\tlabel\tgroup\nA\t0\tX\n")
    g = G.load_groups(p)
    mp = g.resolve("A", {0: "a", 1: "b"})
    assert mp == {0: "X", 1: G.UNGROUPED} and "match no rule" in caplog.text
    assert g.uses_ungrouped(mp)


def test_bad_files(tmp_path):
    p = tmp_path / "g.tsv"
    p.write_text("group\tcolor\nA\t#000000\n")
    with pytest.raises(UserFixableError, match="no mapping rows"):
        G.load_groups(p)
    with pytest.raises(UserFixableError):
        G.load_groups(tmp_path / "missing.tsv")


def test_write_and_reload(tmp_path, gfile):
    g = G.load_groups(gfile)
    out = G.write_groups(tmp_path / "w.tsv", g.table, [{"layer": "A", "label": 0, "group": "Podocyte"}],
                         comment="hello")
    g2 = G.load_groups(out)
    assert g2.names == g.names and g2.group_of("A", 0) == "Podocyte"


def test_draft_rules():
    table, mapping, unmatched = G.draft({"L": {0: "Podocyte A", 1: "Endo", 2: "Fib"}},
                                        ["Pod=^pod", "L:Endo=endo"], fallback="Other")
    assert table.group.tolist() == ["Pod", "Endo", "Other"] and table.background.tolist() == [False, False, True]
    assert {(m["label"], m["group"]) for m in mapping} >= {(0, "Pod"), (1, "Endo"), ("*", "Other")}
    assert unmatched == {"L": [2]}
    with pytest.raises(UserFixableError):
        G.parse_rule("nogroup")


def test_remap_slots_merges_same_group():
    lut = np.array([0, 0, 1])
    K, P = G.remap_slots([[0, 1, 2], [2, -1, 5]], [[0.5, 0.3, 0.2], [0.9, 0.0, 0.1]], lut)
    assert K[0].tolist() == [0, 1, -1] and np.allclose(P[0], [0.8, 0.2, 0.0])
    assert K[1].tolist() == [1, -1, -1] and np.allclose(P[1], [0.9, 0, 0])   # K 5 beyond lut -> missing


def test_remap_table_and_group_layer(gfile):
    g = G.load_groups(gfile)
    ly = FakeLayer("t12-f48", {k: str(k) for k in range(28)})
    df = pd.DataFrame({"count": [1, 1], "roi": "r", "t12-f48_K1": [27, 25], "t12-f48_P1": [0.6, 0.7],
                       "t12-f48_K2": [1, 3], "t12-f48_P2": [0.4, 0.3], "t12-f48_K3": [-1, -1],
                       "t12-f48_P3": [0.0, 0.0]})
    out, glays, maps = G.remap_table(df, [ly], g)
    assert out["t12-f48_K1"].tolist() == [0, 1] and out["t12-f48_K2"].tolist() == [1, 3]
    gl = glays[0]
    assert isinstance(gl, FakeLayer) and gl.n_labels == len(g.names) and gl.names[0] == "Podocyte"
    assert ly.n_labels == 28                                       # the source layer is untouched
    assert maps["t12-f48"][27] == "Podocyte"


def test_aggregate_composition_and_crosstab(gfile):
    g = G.load_groups(gfile)
    comp = pd.DataFrame({"roi": "r", "layer": "t12-f48", "K": [1, 25, 27, 3], "name": ["1", "25", "27", "3"],
                         "color": "#000000", "mass": [2.0, 3.0, 5.0, 10.0], "n_molecules": [1, 1, 1, 1],
                         "fraction": 0.0, "coverage": 0.9})
    a = G.aggregate_composition(comp, g).set_index("name")
    assert a.at["Endothelial", "mass"] == 5.0 and a.at["Endothelial", "members"] == "1,25"
    assert a.at["All_Other", "fraction"] == pytest.approx(0.5) and bool(a.at["All_Other", "background"])
    with pytest.raises(UserFixableError):
        G.aggregate_composition(a.reset_index(), g)
    ct = pd.DataFrame({"roi": "r", "layer_a": "t12-f48", "K_a": [1, 25, 27], "name_a": ["1", "25", "27"],
                       "layer_b": "topact", "K_b": [0, 0, 1], "name_b": ["POD", "POD", "ENDO"],
                       "joint": [1.0, 2.0, 4.0]})
    x = G.aggregate_crosstab(ct, g)
    row = x[(x.name_a == "Endothelial") & (x.name_b == "Podocyte")].iloc[0]
    assert row.joint == 3.0 and row.frac_of_a == 1.0 and np.isnan(row.log10p)


def test_draw_color_table(gfile):
    g = G.load_groups(gfile)
    t, legend = G.draw_color_table(g, "t12-f48", {25: "x", 27: "y", 3: "z"})
    hx = dict(zip(t.K, t.hex))
    assert hx[27] == "#00e5ff" and hx[3] == G.DRAW_BACKGROUND_HEX
    assert [x[1] for x in legend] == ["Podocyte", "Endothelial", "All_Other"]
