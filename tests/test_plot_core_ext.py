"""Plot core extensions: `plot crosstab --style dot`, label groups with member ids, `sankey --group-mode color`
and `--names` on the plot commands.

Offline: synthetic crosstab / composition tables in tmp_path, a groups file, a Names table, and the small local
Catalog of test_cmd_compare (its molecule extract pre-placed in the cache) for the Sankey."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import groups as G, plotting as P
from cartoagent.commands import plot as C, sankey as SK
from cartoagent.tsv import read_tsv
from test_cmd_compare import BBOX, cache, synth  # noqa: F401  (fixtures)
from test_cmd_plot import HEX, NAMES, _tsv, composition_df

# ---------------------------------------------------------------- synthetic crosstab


def crosstab_block(n_a=8, n_b=7, seed=0, roi="tumour", coverage=0.873):
    """One (roi, layer_a, layer_b) block with a strong diagonal and a few light rows/columns."""
    rng = np.random.default_rng(seed)
    joint = rng.gamma(0.4, 10, size=(n_a, n_b))
    for i in range(min(n_a, n_b) - 2):
        joint[i, i] += 300 * (1 + i % 3)
    joint[-2:] *= 0.02                      # two light rows
    joint[:, -1] *= 0.02                    # one light column
    rs, cs, tot = joint.sum(1), joint.sum(0), joint.sum()
    rows = []
    for a in range(n_a):
        for b in range(n_b):
            ex = rs[a] * cs[b] / tot
            rows.append({"roi": roi, "layer_a": "sc-lda", "K_a": a, "name_a": f"Cell type {a} (CD{a}A, CD{a}B, CD{a}C)",
                         "layer_b": "t12-f7", "K_b": b, "name_b": f"Program {b}", "joint": joint[a, b],
                         "expected": ex, "log2oe": np.log2((joint[a, b] + 0.5) / (ex + 0.5)),
                         "frac_of_a": joint[a, b] / rs[a], "frac_of_b": joint[a, b] / cs[b], "log10p": 3.0,
                         "both_coverage": coverage, "total": tot})
    return pd.DataFrame(rows)


GROUPS = ("group\tcolor\torder\tbackground\nMacrophage\t#d4a6ff\t1\tfalse\nT cell\t#3ad83a\t2\tfalse\n"
          "All other\t#a6a6a6\t9\ttrue\n\nlayer\tlabel\tgroup\n*\t0\tMacrophage\n*\t1\tMacrophage\n*\t3\tT cell\n"
          "*\t*\tAll other\n")


# ---------------------------------------------------------------- label text

def test_label_text_modes():
    assert P.label_text(10, "Macrophage", "members:name", members=[10, 37]) == "10, 37 Macrophage"
    assert P.label_text(10, "Macrophage", "name (members)", members="10,37") == "Macrophage (10, 37)"
    assert P.label_text(13, "B cell", "members:name") == "13 B cell"             # a plain label lists itself
    assert P.label_text(2, "All other", "members:name", members=[]) == "All other"   # background: name alone
    assert P.label_text(1, "T", "members:name", members=[1, 2, 3, 4, 5], max_members=2) == "1, 2, +3 T"
    assert P.label_text(1, "T", "name (members)", members=[1, 2, 3], max_members=0) == "T (+3)"
    # gene lists in parentheses: first N genes, no ellipsis; non-gene parentheses kept
    assert P.label_text(4, "Podocyte (NPHS1, NPHS2, PODXL)", "K:name", name_genes=2) == "4:Podocyte (NPHS1, NPHS2)"
    assert P.shorten_genes("Tumour (P2) epithelium (EPCAM, KRT20, CDX2)", 1) == "Tumour (P2) epithelium (EPCAM)"
    assert P.shorten_genes("Mixed (early, late, mid)", 1) == "Mixed (early, late, mid)"
    assert P.shorten_genes("A (CD3E, CD4; FOXP3, IL2RA)", 1) == "A (CD3E; FOXP3)"
    assert P.label_text(3, "x (A1, B2)", "K:name") == "3:x (A1, B2)"              # default: unchanged
    for mode in ("K", "name", "K:name"):                                         # old modes unchanged
        assert P.label_text(5, "5", mode) == "5"
    assert set(P.MEMBER_MODES) <= set(P.LABEL_MODES)
    t = pd.DataFrame({"K": [0, 1], "name": ["Macrophage", "All other"], "hex": ["#ff0000", "#aaaaaa"]})
    assert P.table_entries(t, None, "members:name", members={0: ["10", "37"], 1: []}) == [
        ("10, 37 Macrophage", "#ff0000"), ("All other", "#aaaaaa")]


def test_groups_members_and_legend_entries(tmp_path):
    p = tmp_path / "g.groups.tsv"
    p.write_text(GROUPS)
    g = G.load_groups(p)
    names = {0: "Mac A", 1: "Mac B", 2: "Fibro", 3: "CD4 T", 4: "Endo"}
    assert G.members_by_group(g, "t12-f5", names) == {"Macrophage": [0, 1], "T cell": [3], "All other": []}
    assert G.members_by_group(g, "t12-f5", names, background=True)["All other"] == [2, 4]
    assert G.explicit_members(g, "t12-f5") == {"Macrophage": [0, 1], "T cell": [3]}
    ent = G.legend_entries(g, "t12-f5", names, mode="members:name", background_hex=None)
    assert ent == [("0, 1 Macrophage", "#d4a6ff"), ("3 T cell", "#3ad83a"), ("All other", "#a6a6a6")]
    assert G.legend_entries(g, "t12-f5", names, mode="name (members)", max_members=1,
                            background_hex=None)[0][0] == "Macrophage (0, +1)"
    # aggregated crosstabs carry the members of each group
    agg = G.aggregate_crosstab(crosstab_block(), g)
    row = agg[agg.name_a == "Macrophage"].iloc[0]
    assert row["members_a"] == "0,1" and not row["background_a"]
    assert bool(agg.loc[agg.name_a == "All other", "background_a"].iloc[0])
    members = C.table_members(agg, "layer_a", "K_a", "members_a", "background_a")
    assert members["sc-lda"][G.load_groups(p).index("Macrophage")] == ["0", "1"]
    assert members["sc-lda"][G.load_groups(p).index("All other")] == []


# ---------------------------------------------------------------- crosstab --style dot

def test_crosstab_lump_others_mass():
    d = crosstab_block()
    rows, cols = [0, 1, 2, 3, 4], [0, 1, 2, 3, 4, 5]
    blk, info = C.crosstab_lump_others(d, rows, cols)
    assert info["rows"] == [5, 6, 7] and info["cols"] == [6]
    removed_rows = d[~d.K_a.isin(rows)]["joint"].sum()
    removed_cols = d[~d.K_b.isin(cols)]["joint"].sum()
    other_row = blk[blk.K_a == C.OTHER_K]
    other_col = blk[blk.K_b == C.OTHER_K]
    assert other_row["joint"].sum() == pytest.approx(removed_rows) == pytest.approx(info["row_mass"])
    assert other_col["joint"].sum() == pytest.approx(removed_cols) == pytest.approx(info["col_mass"])
    assert blk["joint"].sum() == pytest.approx(d["joint"].sum())               # nothing lost
    # kept cells are punkst's values, untouched; lumped cells are re-derived from the sums
    kept = blk[(blk.K_a >= 0) & (blk.K_b >= 0)].set_index(["K_a", "K_b"])
    orig = d.set_index(["K_a", "K_b"])
    for c in ("joint", "log2oe", "frac_of_a", "frac_of_b", "log10p"):
        assert np.allclose(kept[c], orig.loc[kept.index, c])
    assert other_row["frac_of_a"].sum() == pytest.approx(1.0)                   # the lumped row's shares
    for k in rows:                                                              # a kept row's shares still add to 1
        assert blk.loc[blk.K_a == k, "frac_of_a"].sum() == pytest.approx(1.0)
    assert other_row["log10p"].isna().all() and other_row["name_a"].iloc[0] == "All other sc-lda labels"
    assert other_col["name_b"].iloc[0] == "All other t12-f7 labels"
    tot = d["joint"].sum()
    cell = blk[(blk.K_a == C.OTHER_K) & (blk.K_b == C.OTHER_K)].iloc[0]
    exp = removed_rows * removed_cols / tot
    assert cell["expected"] == pytest.approx(exp)
    assert cell["log2oe"] == pytest.approx(np.log2((cell["joint"] + 0.5) / (exp + 0.5)))


def test_dot_order_and_bars():
    d = crosstab_block()
    ro, co = C.dot_order(d, [3, 0, 1, C.OTHER_K], [2, 0, 1, 3, C.OTHER_K])
    mass = d.groupby("K_a")["joint"].sum()
    assert ro[:-1] == sorted([3, 0, 1], key=lambda k: -mass[k]) and ro[-1] == C.OTHER_K
    assert co[-1] == C.OTHER_K
    best = d.loc[d.groupby("K_b")["joint"].idxmax()].set_index("K_b")["K_a"]
    pos = [ro.index(best[c]) if best[c] in ro else 99 for c in co[:-1]]
    assert pos == sorted(pos)                                                   # columns follow their partner
    assert C.dot_order(d, [3, 0], [2, 0], rows_given=True, cols_given=True) == ([3, 0], [2, 0])
    assert C.parse_bars("top,right") == {"top", "right"} and C.parse_bars(None) == set()
    with pytest.raises(C.UserFixableError):
        C.parse_bars("left")


def test_cmd_crosstab_dot(tmp_path, run_json):
    tsv = _tsv(crosstab_block(), tmp_path / "x.crosstab.tsv")
    out = tmp_path / "dot"
    code, res = run_json("plot", "crosstab", str(tsv), "--style", "dot", "--bars", "top,right", "--others",
                         "--coverage", "--min-share", "0.02", "--name-genes", "1", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["style"] == "dot" and r["value"] == "log2oe" and r["size"] == "frac_of_a"
    (b,) = r["blocks"]
    d = crosstab_block()
    tot = d["joint"].sum()
    assert b["rows"][-1] == C.OTHER_K and b["cols"][-1] == C.OTHER_K and b["coverage"] == pytest.approx(0.873)
    removed = d[d.K_a.isin(b["others"]["rows"])]["joint"].sum()
    assert b["others"]["row_mass"] == pytest.approx(removed, rel=1e-5)
    assert b["row_share"][str(C.OTHER_K)] == pytest.approx(removed / tot, abs=1e-5)       # JSON keys are text
    shown = [k for k in b["rows"] if k != C.OTHER_K]
    mass = d.groupby("K_a")["joint"].sum()
    assert shown == sorted(shown, key=lambda k: -mass[k])                      # rows by mass
    png = Path(f"{out}.crosstab.png")
    assert png.exists() and Path(f"{out}.crosstab.pdf").exists()
    w, h = Image.open(png).size
    assert 600 < w < 4000 and 400 < h < 4000
    prov = json.loads(Path(f"{out}.crosstab.plot.provenance.json").read_text())
    assert prov["params"]["style"] == "dot" and prov["params"]["vlim"] == 4.0
    assert prov["params"]["size_ref"] == [1.0, 5.0, 20.0, 50.0] and prov["params"]["bars"] == ["right", "top"]
    assert prov["notes"]["lumped"]["rows"] == b["others"]["rows"]
    # explicit rows / columns, fraction colours, no bars
    code, res = run_json("plot", "crosstab", str(tsv), "--style", "dot", "--rows", "2,0", "--cols", "0,2,1",
                         "--color", "frac_of_b", "--size", "frac_of_b", "--size-ref", "10,50", "-o",
                         str(tmp_path / "dot2"))
    assert code == 0, res
    (b,) = res["result"]["blocks"]
    assert b["rows"] == [2, 0] and b["cols"] == [0, 2, 1] and "others" not in b
    code, res = run_json("plot", "crosstab", str(tsv), "--style", "dot", "--size-ref", "0,200", "-o",
                         str(tmp_path / "bad"))
    assert code == 4


def test_cmd_crosstab_dot_groups_members(tmp_path, run_json):
    tsv = _tsv(crosstab_block(), tmp_path / "x.crosstab.tsv")
    gp = tmp_path / "g.groups.tsv"
    gp.write_text(GROUPS)
    seen = []
    orig = C._lab

    def spy(args, k, name, members=None):
        s = orig(args, k, name, members)
        seen.append(s)
        return s
    import cartoagent.commands.plot as mod
    mod._lab = spy
    try:
        code, res = run_json("plot", "crosstab", str(tsv), "--style", "dot", "--groups", str(gp),
                             "--label-mode", "members:name", "-o", str(tmp_path / "g"))
    finally:
        mod._lab = orig
    assert code == 0, res
    assert "0, 1 Macrophage" in seen and "3 T cell" in seen and "All other" in seen
    assert res["result"]["grouped"] and res["result"]["order"] == "K"


# ---------------------------------------------------------------- --names

def names_table(path):
    path.write_text("K\tname\tstatus\tevidence_top_genes\tevidence_source\tnote\n"
                    "0\tGlomerular podocyte\tapproved\tNPHS1\tmarkers\t\n"
                    "1\tDraft endothelium\tdraft\tPECAM1\tmarkers\t\n"
                    "2\tRejected name\trejected\t\t\t\n")
    return path


def _capture_legends(monkeypatch):
    seen = []
    orig = P.place_legends

    def spy(fig, specs, *a, **kw):
        seen.extend(specs)
        return orig(fig, specs, *a, **kw)
    monkeypatch.setattr(P, "place_legends", spy)
    return seen


def test_names_relabel_legend(tmp_path, run_json, monkeypatch):
    tsv = _tsv(composition_df(), tmp_path / "x.composition.tsv")
    nt = names_table(tmp_path / "kid.f6.tsv")
    seen = _capture_legends(monkeypatch)
    code, res = run_json("plot", "composition", str(tsv), "--names", f"f6:{nt}", "-o", str(tmp_path / "a"))
    assert code == 0, res
    f6 = [s for s in seen if s["title"] == "f6"][0]
    labels = [lab for lab, _ in f6["entries"]]
    assert "0:Glomerular podocyte" in labels and f"1:{NAMES[1]}" in labels         # draft row not applied
    assert f"2:{NAMES[2]}" in labels and "2:Rejected name" not in labels           # rejected never
    cell = [s for s in seen if s["title"] == "cellA-cell"][0]
    assert f"0:{NAMES[0]}" in [lab for lab, _ in cell["entries"]]                  # other layers untouched
    prov = json.loads((tmp_path / "a.composition.plot.provenance.json").read_text())
    assert prov["params"]["names"] == {"f6": str(nt)} and "names_note" not in prov["params"]
    assert res["result"]["names_note"] is None

    seen.clear()
    code, res = run_json("plot", "composition", str(tsv), "--names", f"f6:{nt}", "--draft-names",
                         "-o", str(tmp_path / "b"))
    assert code == 0, res
    f6 = [s for s in seen if s["title"] == "f6"][0]
    assert "1:Draft endothelium" in [lab for lab, _ in f6["entries"]]
    prov = json.loads((tmp_path / "b.composition.plot.provenance.json").read_text())
    assert prov["params"]["names_note"] == "draft names" and prov["notes"]["names"]["f6"]["draft_k"] == [1]
    assert res["result"]["names_note"] == "draft names"

    code, res = run_json("plot", "composition", str(tsv), "--names", f"f6:{tmp_path / 'missing.tsv'}",
                         "-o", str(tmp_path / "c"))
    assert code == 4


def test_names_relabel_crosstab_similarity_panel(tmp_path, run_json, monkeypatch):
    from test_cmd_plot import crosstab_df, similarity_df
    nt = names_table(tmp_path / "kid.f6.tsv")
    ct = _tsv(crosstab_df(), tmp_path / "x.crosstab.tsv")
    seen = []
    orig = C._lab
    monkeypatch.setattr(C, "_lab", lambda args, k, name, members=None: seen.append(orig(args, k, name, members))
                        or seen[-1])
    code, res = run_json("plot", "crosstab", str(ct), "--roi", "glom", "--names", f"f6:{nt}", "-o",
                         str(tmp_path / "ct"))
    assert code == 0, res
    assert "0:Glomerular podocyte" in seen and f"0:{NAMES[0]}" in seen               # columns f6, rows cellA-cell
    seen.clear()
    sim = _tsv(similarity_df(), tmp_path / "s.compare-models.tsv")
    code, res = run_json("plot", "similarity", str(sim), "--names", f"f6:{nt}", "-o", str(tmp_path / "s"))
    assert code == 0, res
    assert "0:Glomerular podocyte" in seen
    # panel: a legend TSV relabelled; a groups legend with a members column lists its members
    png = tmp_path / "glom.f6.png"
    Image.new("RGB", (40, 20), "red").save(png)
    leg = _tsv(pd.DataFrame({"K": [0, 1], "name": [NAMES[0], NAMES[1]], "hex": [HEX[0], HEX[1]]}),
               tmp_path / "f6.legend.tsv")
    gleg = _tsv(pd.DataFrame({"layer": ["xr-cell"] * 2, "K": [0, 1], "name": ["Macrophage", "All other"],
                              "color": ["#d4a6ff", "#a6a6a6"], "members": ["10,37", "1,2,3"],
                              "background": [False, True]}), tmp_path / "g.legend.tsv")
    legs = _capture_legends(monkeypatch)
    code, res = run_json("plot", "panel", str(png), "--um-per-px", "1", "--legend", f"f6:{leg}",
                         "--legend", f"xr-cell:{gleg}", "--label-mode", "members:name", "--names", f"f6:{nt}",
                         "-o", str(tmp_path / "p"))
    assert code == 0, res
    entries = {s["title"]: [lab for lab, _ in s["entries"]] for s in legs}
    assert entries["f6"] == ["0 Glomerular podocyte", f"1 {NAMES[1]}"]
    assert entries["xr-cell"] == ["10, 37 Macrophage", "All other"]


def test_panel_groups_file_members(tmp_path):
    from types import SimpleNamespace
    gp = tmp_path / "g.groups.tsv"
    gp.write_text(GROUPS)
    gleg = _tsv(pd.DataFrame({"layer": ["t12-f5"] * 3, "K": [0, 1, 2], "name": ["Macrophage", "T cell", "All other"],
                              "color": ["#d4a6ff", "#3ad83a", "#a6a6a6"]}), tmp_path / "g.legend.tsv")
    args = SimpleNamespace(groups=str(gp), colors=[], names=[], draft_names=False, dataset=None)
    mem, grouped = C._legend_members(str(gleg), "t12-f5", C.Palette(args), args)
    assert grouped and mem == {0: [0, 1], 1: [3], 2: []}
    plain = _tsv(pd.DataFrame({"K": [0, 1], "name": ["Podocyte", "Endo"], "hex": ["#ff0000", "#00ff00"]}),
                 tmp_path / "p.legend.tsv")
    assert C._legend_members(str(plain), "t12-f5", C.Palette(args), args) == (None, False)


# ---------------------------------------------------------------- sankey --group-mode color

SANKEY_GROUPS = ("group\tcolor\torder\tbackground\nAlpha\t#e41a1c\t1\tfalse\nBeta\t#377eb8\t2\tfalse\n"
                 "Rest\t#bdbdbd\t3\ttrue\n\nlayer\tlabel\tgroup\nt12-f4\t0\tAlpha\nt12-f4\t1\tAlpha\n"
                 "t12-f4\t2\tBeta\nxr-cell\t0\tAlpha\nxr-cell\t1\tBeta\nxr-cell\t2\tBeta\n*\t*\tRest\n")


def test_merge_by_group_matches_remap():
    res = {"nodes": [{0: 1.0, 1: 2.0, -1: 0.5}, {0: 2.0, 1: 1.5}],
           "flows": [{(0, 0): 1.0, (1, 0): 1.0, (1, 1): 1.0, (-1, 1): 0.5}]}
    m = SK.merge_by_group(res, [{0: 0, 1: 0}, {0: 0, 1: 1}])
    assert m["nodes"][0] == {0: 3.0, -1: 0.5} and m["flows"][0] == {(0, 0): 2.0, (0, 1): 1.0, (-1, 1): 0.5}
    o = SK.order_nodes({"nodes": [{0: 1.0, 1: 3.0, 2: 2.0, -1: 1.0}]}, "groups", [{0: 1, 1: 0, 2: 1}])
    assert o == [[1, 2, 0, -1]]                                                 # by group, then mass


def test_sankey_group_color_mode(synth, tmp_path, run_json):  # noqa: F811
    gp = tmp_path / "s.groups.tsv"
    gp.write_text(SANKEY_GROUPS)
    code, js = run_json("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--groups", str(gp),
                        "--no-html", "-o", str(tmp_path / "merged"))
    assert code == 0, js
    code, js = run_json("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--groups", str(gp),
                        "--group-mode", "color", "--group-headers", "--label-mode", "K:name", "--no-html",
                        "-o", str(tmp_path / "color"))
    assert code == 0, js
    chk = js["result"]["group_flow_check"]["bbox"]
    assert chk["ok"] and chk["max_abs_diff"] < 1e-9
    nodes = read_tsv(tmp_path / "color.sankey.nodes.tsv")
    flows = read_tsv(tmp_path / "color.sankey.tsv")
    mnodes = read_tsv(tmp_path / "merged.sankey.nodes.tsv")
    mflows = read_tsv(tmp_path / "merged.sankey.tsv")
    g = G.load_groups(gp)
    # label nodes: coloured by group, ordered by group then mass
    lab = nodes[nodes.K >= 0]
    assert (lab["color"] == lab["group"].map(g.color)).all()
    for _, col in nodes.groupby("column"):
        gk = [k for k in col["group_K"] if k >= 0]
        assert gk == sorted(gk)
    # per-label flows summed by group = the merged flows
    gof = {(r.layer, r.K): (r.group_K if r.K >= 0 else r.K) for r in nodes.itertuples()}
    f = flows.assign(a=[gof[(r.layer_from, r.K_from)] for r in flows.itertuples()],
                     b=[gof[(r.layer_to, r.K_to)] for r in flows.itertuples()]).groupby(["a", "b"])["mass"].sum()
    m = mflows.groupby(["K_from", "K_to"])["mass"].sum()
    assert set(f.index) == set(m.index)
    for key, v in m.items():
        assert f[key] == pytest.approx(v)
    n = nodes.assign(gk=[gof[(r.layer, r.K)] for r in nodes.itertuples()]).groupby(["layer", "gk"])["mass"].sum()
    for r in mnodes.itertuples():
        assert n[(r.layer, r.K)] == pytest.approx(r.mass)
    assert "group_mode" in json.loads((tmp_path / "color.sankey.provenance.json").read_text())["params"]
    assert Path(tmp_path / "color.sankey.png").exists()
    # errors: color mode without groups, headers without color mode, --min-node in color mode
    for argv in (["--group-mode", "color"], ["--groups", str(gp), "--group-headers"],
                 ["--groups", str(gp), "--group-mode", "color", "--min-node", "0.1"]):
        code, js = run_json("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--no-html",
                            "-o", str(tmp_path / "x"), *argv)
        assert code == 4, (argv, js)


def test_sankey_merge_members_labels(synth, tmp_path, run_json):  # noqa: F811
    gp = tmp_path / "s.groups.tsv"
    gp.write_text(SANKEY_GROUPS)
    code, js = run_json("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--groups", str(gp),
                        "--label-mode", "members:name", "--no-html", "-o", str(tmp_path / "m"))
    assert code == 0, js
    nodes = read_tsv(tmp_path / "m.sankey.nodes.tsv")
    lab = dict(zip(zip(nodes.layer, nodes.label), nodes.members))
    assert ("t12-f4", "0, 1 Alpha") in lab and ("xr-cell", "1, 2 Beta") in lab
    assert ("t12-f4", "Rest") in lab                                            # background: name alone


def test_names_runbook_table_wins_over_input_table_names(tmp_path, monkeypatch):
    """Without --names, a plot applies the active Runbook's Names table (runbook.yaml `names:`) over the names an
    input table carries: those were written when the table was computed, possibly before the names changed."""
    import argparse
    from cartoagent import names as nmod
    from cartoagent.commands import plot as PLT
    nt = names_table(tmp_path / "kid.f6.tsv")
    monkeypatch.setattr(PLT.Palette, "dataset", lambda self: object())
    monkeypatch.setattr(nmod, "runbook_table", lambda ds, layer: nt if layer == "f6" else None)
    pal = PLT.Palette(argparse.Namespace(names=None, draft_names=True, colors=None))
    t = pal.table("f6", [0, 1, 2], names={0: "Old A", 1: "Old B", 2: "Old C"}, hexes={0: "#000000", 1: "#111111",
                                                                                     2: "#222222"})
    got = dict(zip(t["K"].astype(int), t["name"]))
    assert got == {0: "Glomerular podocyte", 1: "Draft endothelium", 2: "Old C"}        # rejected row never applied
    pal2 = PLT.Palette(argparse.Namespace(names=None, draft_names=False, colors=None))
    t2 = pal2.table("f6", [0, 1], names={0: "Old A", 1: "Old B"}, hexes={0: "#000000", 1: "#111111"})
    assert dict(zip(t2["K"].astype(int), t2["name"])) == {0: "Glomerular podocyte", 1: "Old B"}   # draft needs the flag
    t3 = pal2.table("other", [0], names={0: "Kept"}, hexes={0: "#000000"})
    assert t3["name"].tolist() == ["Kept"]
