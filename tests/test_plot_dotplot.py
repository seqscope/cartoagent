"""`cartoagent plot dotplot` (cartoagent/dotplot.py + commands/_plot/dotplot.py) on synthetic pseudobulk and markers
tables: the metrics (share within method, punkst fold change vs pseudobulk rate ratio, the 'others' row, label groups)
and a smoke test of the figure with two blocks, gene themes and an 'others' row. Offline."""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import dotplot as D
from cartoagent.errors import UserFixableError

GENES = ["NPHS1", "NPHS2", "PECAM1", "VWF", "CD3E", "CD19", "MS4A1", "ACTA2"]
THEMES = "Podocyte:NPHS1,NPHS2;Endothelium:PECAM1,VWF;Immune / lymphoid:CD3E,CD19,MS4A1"


def _pb(path, n_labels, seed, genes=GENES):
    """gene 0 .. n-1 counts (the `cartoagent pseudobulk` layout) with one strong label per gene."""
    rng = np.random.default_rng(seed)
    m = rng.poisson(3.0, size=(len(genes), n_labels)).astype(float)
    for i in range(len(genes)):
        m[i, i % n_labels] += 200.0 * (1 + i % 3)
    df = pd.DataFrame(m, columns=[str(k) for k in range(n_labels)])
    df.insert(0, "gene", genes)
    df.to_csv(path, sep="\t", index=False)
    return path


def _markers(path, layer, rows):
    """A `cartoagent markers` 1-vs-rest table: rows [(K, gene, fold_change)]."""
    df = pd.DataFrame([{"layer": layer, "K": k, "name": f"label{k}", "rank": i + 1, "gene": g, "fold_change": f,
                        "log10p": 50.0, "chi2": 300.0, "count": 100, "gene_total": 200}
                       for i, (k, g, f) in enumerate(rows)])
    df.to_csv(path, sep="\t", index=False)
    return path


def _colors(path, n):
    pal = ["#00e5ff", "#ff8c00", "#ff4fd8", "#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#a65628"]
    names = ["Podocyte", "Endothelium", "Mesangial cell", "Immune", "B cell", "T cell", "Stroma", "Tubule"]
    pd.DataFrame({"K": range(n), "name": names[:n], "hex": pal[:n]}).to_csv(path, sep="\t", index=False)
    return path


# ---------------------------------------------------------------- metrics

def test_shares_sum_to_one_per_gene_per_block(tmp_path):
    pb = D.read_pseudobulk(_pb(tmp_path / "a.pseudobulk.tsv", 6, 1))
    rows = [{"K": k, "members": [k]} for k in range(6)]
    m = D.method_metrics(pb, rows, GENES)
    s = m.groupby("gene")["share_within_method"].sum()
    assert np.allclose(s.to_numpy(), 1.0)
    # shown labels + the lumped 'others' row also cover the gene's molecules exactly once
    rows = [{"K": 0, "members": [0]}, {"K": 3, "members": [3]}, {"K": D.OTHER_K, "members": [1, 2, 4, 5]}]
    m = D.method_metrics(pb, rows, GENES)
    assert np.allclose(m.groupby("gene")["share_within_method"].sum().to_numpy(), 1.0)
    # the 'others' row always takes the pseudobulk ratio
    assert set(m.loc[m.K == D.OTHER_K, "enrichment_source"]) == {D.SRC_RATIO}


def test_enrichment_punkst_where_reported_else_rate_ratio(tmp_path):
    pb = D.read_pseudobulk(_pb(tmp_path / "a.pseudobulk.tsv", 4, 2))
    fold = {("NPHS1", 0): 8.0}
    m = D.method_metrics(pb, [{"K": 0, "members": [0]}], GENES, fold).set_index("gene")
    assert m.at["NPHS1", "log2_enrichment"] == pytest.approx(3.0)
    assert m.at["NPHS1", "enrichment_source"] == D.SRC_PUNKST
    # NPHS2 not reported by punkst: log2[((c+.5)/(Nk+.5)) / ((cg-c+.5)/(N-Nk+.5))]
    c = pb.at["NPHS2", 0]
    cg = pb.loc["NPHS2"].sum()
    nk = pb[0].sum()
    n = pb.to_numpy().sum()
    want = math.log2(((c + .5) / (nk + .5)) / ((cg - c + .5) / (n - nk + .5)))
    assert m.at["NPHS2", "log2_enrichment"] == pytest.approx(want)
    assert m.at["NPHS2", "enrichment_source"] == D.SRC_RATIO
    assert m.at["NPHS2", "share_within_method"] == pytest.approx(c / cg)


def test_absent_gene_has_no_dot(tmp_path):
    pb = D.read_pseudobulk(_pb(tmp_path / "a.pseudobulk.tsv", 3, 3, genes=GENES[:4]))
    m = D.method_metrics(pb, [{"K": 0, "members": [0]}], GENES[:5]).set_index("gene")
    assert np.isnan(m.at["CD3E", "share_within_method"]) and np.isnan(m.at["CD3E", "log2_enrichment"])


def test_several_pseudobulks_are_summed(tmp_path):
    a = _pb(tmp_path / "a.tsv", 3, 4)
    b = _pb(tmp_path / "b.tsv", 3, 5)
    s = D.read_pseudobulk([a, b])
    assert np.allclose(s.to_numpy(), D.read_pseudobulk(a).to_numpy() + D.read_pseudobulk(b).to_numpy())
    assert list(s.columns) == [0, 1, 2]


def test_parse_genes_and_errors(tmp_path):
    gb = D.parse_genes(THEMES)
    assert gb[0] == ("Podocyte", ["NPHS1", "NPHS2"]) and gb[2][0] == "Immune / lymphoid"
    assert D.parse_genes("A,B") == [("", ["A", "B"])]
    with pytest.raises(UserFixableError):
        D.parse_genes("X:A,B;Y:B")
    p = tmp_path / "genes.tsv"
    pd.DataFrame({"gene": ["A", "B", "C"], "theme": ["t1", "t1", "t2"]}).to_csv(p, sep="\t", index=False)
    assert D.read_genes_tsv(p) == [("t1", ["A", "B"]), ("t2", ["C"])]


def test_compare_markers_table_refused(tmp_path):
    p = tmp_path / "cmp.markers.tsv"
    pd.DataFrame({"layer": ["x"], "K": [0], "gene": ["A"], "fold_change": [2.0], "label_a": ["a"],
                  "label_b": ["b"]}).to_csv(p, sep="\t", index=False)
    with pytest.raises(UserFixableError):
        D.read_markers(p, "x")


# ---------------------------------------------------------------- command

def _inputs(tmp_path):
    pa = _pb(tmp_path / "progs.pseudobulk.tsv", 8, 11)
    pc = _pb(tmp_path / "clus.pseudobulk.tsv", 5, 12)
    mk = _markers(tmp_path / "progs.markers.tsv", "t12-f8", [(0, "NPHS1", 40.0), (1, "PECAM1", 12.0),
                                                             (4, "CD3E", 70.0), (5, "CD19", 0.6)])
    ca = _colors(tmp_path / "progs.colors.tsv", 8)
    cc = _colors(tmp_path / "clus.colors.tsv", 5)
    return pa, pc, mk, ca, cc


def test_smoke_two_blocks_themes_others(tmp_path, run_json):
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    out = tmp_path / "fig" / "markers"
    code, res = run_json("plot", "dotplot",
                         "--block", f"Programs (LDA, K = 8)=t12-f8:{pa}:{mk}",
                         "--block", f"Clusters per pixel=clus:{pc}",
                         "--rows", "t12-f8:0,1,4,5,others", "--rows", "Clusters per pixel:0,1,3",
                         "--genes", THEMES, "--colors", f"t12-f8:{ca}", "--colors", f"clus:{cc}",
                         "-o", str(out))
    assert code == 0, res.get("message")
    res = res["result"]
    prefix = Path(f"{out}.dotplot")
    for ext in ("pdf", "png", "svg", "tsv", "plot.provenance.json"):
        assert Path(f"{prefix}.{ext}").exists(), ext
    tab = pd.read_csv(f"{prefix}.tsv", sep="\t")
    assert list(tab.columns[:7]) == D.TIDY_COLS
    assert list(dict.fromkeys(tab.block)) == ["Programs (LDA, K = 8)", "Clusters per pixel"]
    progs = tab[tab.block == "Programs (LDA, K = 8)"]
    assert list(dict.fromkeys(progs.label)) == ["0 Podocyte", "1 Endothelium", "4 B cell", "5 T cell",
                                                "All other programs"]
    # shown rows + others = every molecule of the gene in that method
    assert np.allclose(progs.groupby("gene")["share_within_method"].sum().to_numpy(), 1.0)
    # punkst fold change where the markers table reports the cell
    r = progs[(progs.K == 0) & (progs.gene == "NPHS1")].iloc[0]
    assert r.enrichment_source == D.SRC_PUNKST and r.log2_enrichment == pytest.approx(math.log2(40.0))
    assert res["blocks"][0]["punkst_cells"] == 4 and res["blocks"][1]["punkst_cells"] == 0
    assert set(tab.loc[tab.label == "All other programs", "colour"]) == {"#a6a6a6"}
    assert res["genes"] == GENES[:7] and res["themes"] == ["Podocyte", "Endothelium", "Immune / lymphoid"]
    prov = json.loads(Path(f"{prefix}.plot.provenance.json").read_text())
    assert prov["params"]["size_scale"] == "sqrt" and prov["params"]["vlim"] == 6.0
    assert str(prefix) + ".svg" in res["outputs"]
    # redraw from the tidy table, genes reordered and subset
    code, res2 = run_json("plot", "dotplot", "--tidy", f"{prefix}.tsv", "--genes", "Immune:CD19,CD3E",
                          "--size-scale", "linear", "-o", str(tmp_path / "redraw"))
    assert code == 0, res2.get("message")
    res2 = res2["result"]
    assert res2["genes"] == ["CD19", "CD3E"] and Path(tmp_path / "redraw.dotplot.png").exists()


def test_groups_rows_and_chip_colours(tmp_path, run_json):
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    g = tmp_path / "groups.tsv"
    g.write_text("group\tcolor\torder\tbackground\nPodocyte\t#00b4d8\t1\tfalse\nLymphoid\t#e41a1c\t2\tfalse\n"
                 "Other\t#bdbdbd\t3\ttrue\n\nlayer\tlabel\tgroup\nt12-f8\t0\tPodocyte\nt12-f8\t4\tLymphoid\n"
                 "t12-f8\t5\tLymphoid\n*\t*\tOther\n")
    code, res = run_json("plot", "dotplot", "--block", f"Programs=t12-f8:{pa}:{mk}", "--rows",
                         "Programs:0,Lymphoid,others", "--genes", THEMES, "--groups", str(g),
                         "--colors", f"t12-f8:{ca}", "-o", str(tmp_path / "grp"))
    assert code == 0, res.get("message")
    tab = pd.read_csv(tmp_path / "grp.dotplot.tsv", sep="\t", dtype={"members": str})
    assert list(dict.fromkeys(tab.label)) == ["0 Podocyte", "4, 5 Lymphoid", "All other programs"]
    assert set(tab.loc[tab.label == "0 Podocyte", "colour"]) == {"#00b4d8"}    # group colour on the chip
    lym = tab[tab.label == "4, 5 Lymphoid"]
    assert set(lym.enrichment_source) == {D.SRC_RATIO} and set(lym.members) == {"4,5"}
    assert np.allclose(tab.groupby("gene")["share_within_method"].sum().to_numpy(), 1.0)


GROUPS_TSV = ("group\tcolor\torder\tbackground\nPodocyte\t#00b4d8\t1\tfalse\nLymphoid\t#e41a1c\t2\tfalse\n"
              "Other\t#bdbdbd\t3\ttrue\n\nlayer\tlabel\tgroup\nt12-f8\t0\tPodocyte\nt12-f8\t4\tLymphoid\n"
              "t12-f8\t5\tLymphoid\n*\t*\tOther\n")


def test_group_row_and_label_row_with_the_same_k(tmp_path, run_json):
    """A group row's K (its group index, Lymphoid = 1) equals a label K (1): both rows keep their own label, colour,
    members and numbers, and the figure draws three rows."""
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    g = tmp_path / "groups.tsv"
    g.write_text(GROUPS_TSV)
    code, res = run_json("plot", "dotplot", "--block", f"Programs=t12-f8:{pa}:{mk}", "--rows",
                         "Programs:1,Lymphoid,others", "--genes", THEMES, "--groups", str(g),
                         "--colors", f"t12-f8:{ca}", "-o", str(tmp_path / "mix"))
    assert code == 0, res.get("message")
    assert res["result"]["blocks"][0]["rows"] == ["1 Endothelium", "4, 5 Lymphoid", "All other programs"]
    tab = pd.read_csv(tmp_path / "mix.dotplot.tsv", sep="\t", dtype={"members": str})
    assert list(dict.fromkeys(tab.label)) == ["1 Endothelium", "4, 5 Lymphoid", "All other programs"]
    endo, lym = tab[tab.label == "1 Endothelium"], tab[tab.label == "4, 5 Lymphoid"]
    assert set(endo.members) == {"1"} and set(lym.members) == {"4,5"}
    assert set(endo.colour) == {"#bdbdbd"} and set(lym.colour) == {"#e41a1c"}   # label 1 is in group Other
    assert (endo.share_within_method.to_numpy() != lym.share_within_method.to_numpy()).any()
    assert np.allclose(tab.groupby("gene")["share_within_method"].sum().to_numpy(), 1.0)
    fig, info = D.plot_dotplot(tab)
    assert info["blocks"][0][1] == ["1 Endothelium", "4, 5 Lymphoid", "All other programs"]
    ax = fig.axes[0]
    assert len(ax.get_yticklabels()) == 3
    assert ax.collections[0].get_offsets().shape[0] == 3 * 7          # every row x gene drawn once


def test_repeated_rows_and_duplicate_label_text_exit_4(tmp_path, run_json):
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    g = tmp_path / "groups.tsv"
    g.write_text(GROUPS_TSV)
    base = ["plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--genes", THEMES, "--colors", f"t12-f8:{ca}"]
    code, res = run_json(*base, "--rows", "P:0,0", "-o", str(tmp_path / "x"))
    assert code == 4 and "repeats" in res["message"]
    code, res = run_json(*base, "--rows", "P:Lymphoid,lymphoid", "--groups", str(g), "-o", str(tmp_path / "x"))
    assert code == 4 and "repeats" in res["message"]
    # two labels with the same name read the same in --label-mode name
    c2 = tmp_path / "same.colors.tsv"
    pd.DataFrame({"K": range(8), "name": ["Endo"] * 2 + [f"n{k}" for k in range(2, 8)],
                  "hex": ["#111111"] * 8}).to_csv(c2, sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--genes", THEMES, "--rows", "P:0,1,2",
                         "--colors", f"t12-f8:{c2}", "--label-mode", "name", "-o", str(tmp_path / "x"))
    assert code == 4 and "Endo" in res["message"] and "K:name" in res["message"]
    code, res = run_json("plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--genes", THEMES, "--rows", "P:0,1,2",
                         "--colors", f"t12-f8:{c2}", "-o", str(tmp_path / "ok"))
    assert code == 0 and res["result"]["blocks"][0]["rows"] == ["0 Endo", "1 Endo", "2 n2"]
    # a hand-edited tidy table with two rows of one label text
    tab = pd.read_csv(tmp_path / "ok.dotplot.tsv", sep="\t")
    tab.loc[tab.label == "0 Endo", "label"] = "1 Endo"
    tab.to_csv(tmp_path / "dup.tsv", sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--tidy", str(tmp_path / "dup.tsv"))
    assert code == 4 and "1 Endo" in res["message"]
    with pytest.raises(UserFixableError):
        D.plot_dotplot(tab[D.TIDY_COLS])                                 # without the K / members columns too


def test_dot_size_matches_the_source(tmp_path):
    """A 100% dot is the source's S_MAX = 56 pt^2 at the 2.9 mm cell; area ~ sqrt(share)."""
    tab = pd.DataFrame({"block": "B", "label": ["a", "b"], "colour": "#000000", "gene": "G1", "theme": "",
                        "share_within_method": [1.0, 0.25], "log2_enrichment": [1.0, -1.0]})
    fig, _ = D.plot_dotplot(tab)
    sizes = fig.axes[0].collections[0].get_sizes()
    assert sizes[0] == pytest.approx(D.S_MAX) and sizes[1] == pytest.approx(D.S_MAX * 0.5)


def test_names_table_draft_rows(tmp_path, run_json):
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    nt = tmp_path / "names.tsv"
    nt.write_text("K\tname\tstatus\n0\tGlomerular podocyte\tapproved\n1\tCapillary endothelium\tdraft\n")
    base = ["plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--rows", "P:0,1", "--genes", THEMES,
            "--colors", f"t12-f8:{ca}", "--names", f"t12-f8:{nt}"]
    code, res = run_json("plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--rows", "P:2,3", "--genes", THEMES,
                         "-o", str(tmp_path / "plain"))
    assert code == 0 and res["result"]["blocks"][0]["rows"] == ["2", "3"]   # no names: 'K', not 'K K'
    code, res = run_json(*base, "-o", str(tmp_path / "a"))
    assert code == 0, res.get("message")
    assert res["result"]["blocks"][0]["rows"] == ["0 Glomerular podocyte", "1 Endothelium"]
    code, res = run_json(*base, "--draft-names", "-o", str(tmp_path / "b"))
    assert code == 0, res.get("message")
    assert res["result"]["blocks"][0]["rows"] == ["0 Glomerular podocyte", "1 Capillary endothelium"]
    assert res["result"]["names_note"] == "draft names"
    prov = json.loads((tmp_path / "b.dotplot.plot.provenance.json").read_text())
    assert prov["params"]["names_note"] == "draft names"


def test_errors(tmp_path, run_json):
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    code, res = run_json("plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--genes", "A:NOPE1", "-o",
                         str(tmp_path / "x"))
    assert code == 4 and "NOPE1" in res["message"]
    code, res = run_json("plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--rows", "P:0,99", "--genes", THEMES,
                         "-o", str(tmp_path / "x"))
    assert code == 4
    code, res = run_json("plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--rows", "zzz:0", "--genes", THEMES,
                         "-o", str(tmp_path / "x"))
    assert code == 4 and "zzz" in res["message"]
    code, res = run_json("plot", "dotplot", "--block", f"P=t12-f8:{pa}", "--rows", "P:Lymphoid", "--genes",
                         THEMES, "-o", str(tmp_path / "x"))
    assert code == 4 and "--groups" in res["message"]


def test_svg_is_the_same_on_two_runs_with_a_fixed_date(tmp_path, run_json, monkeypatch):
    """A notebook step sets SOURCE_DATE_EPOCH: then the SVG (and the PDF) of two runs are the same bytes."""
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "946684800")
    made = []
    for name in ("one", "two"):
        out = tmp_path / name / "markers"
        code, res = run_json("plot", "dotplot", "--block", f"Programs (LDA, K = 8)=t12-f8:{pa}:{mk}",
                             "--block", f"Clusters per pixel=clus:{pc}",
                             "--rows", "t12-f8:0,1,4,5,others", "--rows", "Clusters per pixel:0,1,3",
                             "--genes", THEMES, "--colors", f"t12-f8:{ca}", "--colors", f"clus:{cc}", "-o", str(out))
        assert code == 0, res.get("message")
        made.append([Path(f"{out}.dotplot.{ext}").read_bytes() for ext in ("svg", "pdf")])
    assert made[0][0] == made[1][0] and made[0][1] == made[1][1]
