"""Label groups, marker shares and the Sankey drawing are cartoagent-lite's (docs/adr/0022): cartoagent's modules hand
out lite's objects, with cartoagent's errors (exit 4) and log. Synthetic inputs only."""

import numpy as np
import pandas as pd
import pytest

from cartoagent import groups as G, lite, markershares as MS, plotting as P
from cartoagent.commands import groups as cmd_groups, sankey as cmd_sankey
from cartoagent.errors import UserFixableError

_lg = lite.load("groups")
_ms = lite.load("marker_shares")
_sk = lite.load("sankey")
_fs = lite.load("figstyle")


def test_one_implementation():
    assert G.remap_slots is _lg.remap_slots and G.annotate_crosstab is _lg.annotate_crosstab
    assert G.annotate_composition is _lg.annotate_composition and G.members_by_group is _lg.members_by_group
    assert issubclass(G.Groups, _lg.Groups) and G.Rule is _lg.Rule
    assert MS.GeneSet is _ms.GeneSet and MS.columns is _ms.columns and MS.matching_mask is _ms.matching_mask
    assert P.alluvial is _sk.alluvial and P.alluvial_layout is _sk.alluvial_layout
    assert P.spread_positions is _sk.spread_positions and P.add_axes_mm is _fs.add_axes_mm
    assert cmd_sankey.lump_small is _sk.lump_small and cmd_sankey.order_nodes is _sk.order_nodes


def test_groups_errors_and_colour_table(tmp_path):
    p = tmp_path / "g.tsv"
    p.write_text("group\tcolor\nA\t#ff0000\n\nlayer\tlabel\tgroup\nL\t0\tA\nL\t*\tB\n")
    g = G.load_groups(p)
    assert isinstance(g, G.Groups) and g.names == ["A", "B"]
    t = g.k_table(with_ungrouped=True)
    assert t["name"].tolist() == ["A", "B", G.UNGROUPED] and t["hex"].iloc[0] == "#ff0000"
    with pytest.raises(UserFixableError):
        g.index("nope")
    with pytest.raises(UserFixableError, match="empty map"):
        G.write_groups(tmp_path / "e.tsv", g.table, [])
    r = cmd_groups.resolve_table(g, {"L": {0: "x", 1: "y"}})
    assert r[["K", "group"]].values.tolist() == [[0, "A"], [1, "B"]]


def test_crosstab_groups_columns(tmp_path):
    p = tmp_path / "g.tsv"
    p.write_text("group\tcolor\tbackground\nA\t#ff0000\tfalse\nO\t#bdbdbd\ttrue\n\nlayer\tlabel\tgroup\nL\t0\tA\n*\t*\tO\n")
    g = G.load_groups(p)
    ct = pd.DataFrame({"roi": "r", "layer_a": "L", "K_a": [0, 1], "name_a": ["A", "O"], "layer_b": "M",
                       "K_b": [1, 1], "name_b": ["O", "O"], "joint": [1.0, 2.0], "color_a": "#000000",
                       "color_b": "#000000"})
    out = G.annotate_crosstab(ct, g, {"L": {0: "A", 1: "O", 2: "O"}, "M": {0: "O", 1: "O"}})
    assert out["color_a"].tolist() == ["#ff0000", "#bdbdbd"] and out["members_a"].tolist() == ["0", "1,2"]
    assert out["background_a"].tolist() == [False, True] and out["background_b"].tolist() == [True, True]
    assert list(out.columns[-7:]) == ["color_a", "color_b", "groups", "members_a", "members_b", "background_a",
                                      "background_b"]


def test_marker_share_errors_are_exit_4():
    with pytest.raises(UserFixableError, match="NAME=G1,G2"):
        MS.parse_gene_set_args(["nogenes"])
    gs = MS.GeneSet("x", ["G"], MS.parse_match("a:9"), "a:9")
    with pytest.raises(UserFixableError):
        MS.matching_ks(gs, "a", {0: "n"})
    tab = pd.DataFrame({"set": "x", "layer": "a", "K": [0, -1], "name": ["n", MS.NO_CALL], "fraction": [1.0, 0.0],
                        "roi": MS.POOLED, "matching": [np.nan, np.nan], "total_mass": 1.0, "coverage": 1.0,
                        "match": [np.nan, np.nan]})
    out = MS.recompute_matching(tab, [MS.GeneSet("x", ["G"], MS.parse_match("a:0"), "a:0")])
    assert out["matching"].tolist() == [True, False] and out["match"].tolist() == ["a:0", "a:0"]
