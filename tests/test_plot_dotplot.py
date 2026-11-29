"""`cartoagent plot dotplot` (cartoagent/dotplot.py + commands/_plot/dotplot.py) on synthetic pseudobulk and markers
tables: the metrics (share within method, punkst fold change vs pseudobulk rate ratio, the 'others' row, label groups)
and a smoke test of the figure with two blocks, gene themes and an 'others' row. Offline."""

import json
import math
import re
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
    # one block per share: within a block the shares of a gene cannot add up above 1 (check_shares)
    tab = pd.DataFrame({"block": ["B1", "B2"], "label": ["a", "b"], "colour": "#000000", "gene": "G1", "theme": "",
                        "share_within_method": [1.0, 0.25], "log2_enrichment": [1.0, -1.0]})
    fig, _ = D.plot_dotplot(tab)
    sizes = [fig.axes[i].collections[0].get_sizes()[0] for i in (0, 1)]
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


# ---------------------------------------------------------------- the look of the figure (the tracked reference table)

REFERENCE = (Path(__file__).resolve().parents[1] / "runbooks" / "compare-models-kidney" / "common"
             / "05-flows-dotplots" / "results" / "glomeruli.dotplot.tsv")


def _svg_texts(svg):
    """[(style, other attributes, text)] of every <text> of an SVG written with text kept as text."""
    import html
    return [(style, rest, html.unescape(text))
            for style, rest, text in re.findall(r'<text style="([^"]*)"([^>]*)>([^<]*)</text>', svg)]


def _y(rest):
    m = re.search(r'\by="([-\d.]+)"', rest) or re.search(r"translate\([-\d.]+ ([-\d.]+)\)", rest)
    return float(m.group(1))


def test_reference_table_redraws_with_the_standard_look(tmp_path, run_json):
    """`--tidy` on the tracked table of the reference Runbook: bold method headers, numbered rows with colour
    chips in table order, bracketed themes, italic gene symbols and both legends. Always written into tmp_path
    (-o): without -o the redraw would land beside the tracked table."""
    before = REFERENCE.read_bytes()
    tab = pd.read_csv(REFERENCE, sep="\t", dtype={"label": str})
    D.check_tidy(tab, str(REFERENCE))                       # the reference passes the checks of a --tidy table
    blocks = list(dict.fromkeys(tab.block))
    rows = tab.drop_duplicates(["block", "label"])
    genes = list(dict.fromkeys(tab.gene))
    themes = list(dict.fromkeys(tab.theme))
    assert (len(tab), len(blocks), len(rows), len(genes), len(themes)) == (420, 3, 15, 28, 5)

    out = tmp_path / "redraw"
    code, res = run_json("plot", "dotplot", "--tidy", str(REFERENCE), "--title", "Glomeruli: marker genes by label",
                         "-o", str(out))
    assert code == 0, res.get("message")
    assert not res.get("warnings"), res.get("warnings")
    assert REFERENCE.read_bytes() == before
    made = {p.name for p in tmp_path.iterdir()}
    assert made == {"redraw.dotplot.pdf", "redraw.dotplot.png", "redraw.dotplot.svg",
                    "redraw.dotplot.plot.provenance.json"}        # a redraw writes no table
    texts = _svg_texts((tmp_path / "redraw.dotplot.svg").read_text())
    said = [t for _, _, t in texts]

    # bold method headers, top to bottom in the order of the table
    bold = [(s, r, t) for s, r, t in texts if "font-weight: 700" in s]
    assert [t for _, _, t in bold] == blocks == ["t12-f48", "snRNA-seq (scres1)", "Xenium Ranger cells"]
    assert [_y(r) for _, r, _ in bold] == sorted(_y(r) for _, r, _ in bold)
    # numbered rows, right-aligned beside the plot, in table order
    labels = [t for s, _, t in texts if "text-anchor: end" in s]
    assert labels == list(rows.label)
    assert all(re.match(r"^\d+:", t) or t in ("All other programs", "All other labels") for t in labels)
    assert sum(t.startswith("All other") for t in labels) == 3
    # one colour chip per row, in the row's colour
    svg = (tmp_path / "redraw.dotplot.svg").read_text()
    chips = re.findall(r'style="fill: (#[0-9a-f]{6}); stroke: #333333; stroke-width: 0\.3[;"]', svg)
    assert chips == [c.lower() for c in rows.colour]
    # themes: one bracket line each, and their headings (a long heading is wrapped onto two lines)
    assert len(re.findall(r'style="fill: none; stroke: #333333; stroke-width: 0\.5[;"]', svg)) == len(themes)
    small = " ".join(t for s, _, t in texts if "font-size: 6px" in s)
    for th in themes:
        assert all(word in small for word in th.split()), th
    # gene symbols: italic, turned by 90 degrees, in column order
    italic = [(r, t) for s, r, t in texts if "font-style: italic" in s]
    assert [t for r, t in italic if "rotate(-90)" in r] == genes
    assert [t for r, t in italic if "rotate(-90)" not in r] == ["Glomeruli: marker genes by label"]
    # both legends
    for word in ("Share of gene's", "molecules", "(within method)", "5%", "10%", "20%", "50%", "100%",
                 "vs other labels", "<\u22126", "\u22123", "0", "3", ">6"):
        assert word in said, word
    assert "<!-- log$_\\mathregular{2}$ enrichment -->" in svg     # 'log' with a subscript 2 (mathtext)
    assert svg.count("<image") == 1                                  # the colour bar
    assert len(set(re.findall(r'id="(PathCollection_\d+)"', svg))) == len(blocks)   # one set of dots per block


# ---------------------------------------------------------------- what --tidy accepts

def _reference(**changes):
    tab = pd.read_csv(REFERENCE, sep="\t", dtype={"label": str})
    return tab.assign(**changes) if changes else tab


def test_tidy_refuses_a_table_with_other_measures(tmp_path, run_json):
    """A table of another script (the share of all molecules of the region, an observed / expected ratio) is not a
    marker dot plot table, whatever it looks like."""
    tab = _reference()
    other = pd.DataFrame({"region": "glomeruli", "model": tab.block, "K": tab.K, "name": tab.label, "gene": tab.gene,
                          "count": tab["count"], "gene_capture": tab.share_within_method,
                          "fold_enrichment": 2.0 ** tab.log2_enrichment})
    p = tmp_path / "marker-dots.tsv"
    other.to_csv(p, sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--tidy", str(p), "-o", str(tmp_path / "x"))
    assert code == 4
    msg = res["message"]
    assert "this is not a marker dot plot table" in msg
    for col in ("block", "label", "colour", "theme", "share_within_method", "log2_enrichment"):
        assert col in msg.split("(the columns needed")[0], col
    assert "it has no column block, label, colour, theme, share_within_method, log2_enrichment" in msg
    assert msg.endswith("A table with other measures (for example the share of all molecules in the region) cannot "
                        "be redrawn as a marker dot plot: compute it with --block.")
    assert not list(tmp_path.glob("x.*"))


def test_tidy_refuses_shares_that_are_not_shares_within_the_method(tmp_path, run_json):
    tab = _reference()
    # 1. the columns renamed, the numbers still "of all molecules": share is no longer count / gene_total
    low = tab.assign(share_within_method=(tab.share_within_method * 0.8).round(6))
    with pytest.raises(UserFixableError, match="share_within_method is not count / gene_total in .* row"):
        D.check_tidy(low)
    p = tmp_path / "renamed.tsv"
    low.to_csv(p, sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--tidy", str(p), "-o", str(tmp_path / "x"))
    assert code == 4 and "count / gene_total" in res["message"] and "compute it with --block" in res["message"]
    assert "PDPN in '31:" in res["message"]                       # names the first row that is off
    # 2. the same without the count columns: an 'All other ...' row means the shares of a gene add up to 1
    with pytest.raises(UserFixableError, match="add up to 0.8, not 1, although the block shows every label"):
        D.check_tidy(low[D.TIDY_COLS + ["K"]])
    with pytest.raises(UserFixableError, match="not 1"):
        D.check_tidy(low[D.TIDY_COLS])                            # the row is known by its text, too
    # 3. shares above all of a gene's molecules
    high = tab.assign(share_within_method=(tab.share_within_method * 1.3).clip(upper=1.0))
    with pytest.raises(UserFixableError, match="more than 1"):
        D.check_tidy(high[D.TIDY_COLS])
    with pytest.raises(UserFixableError, match="must lie between 0 and 1"):
        D.check_tidy(tab.assign(share_within_method=tab.share_within_method * 1.3)[D.TIDY_COLS])
    # 4. a block that shows every label (its label totals make up the method total), without an 'others' row
    one = tab[tab.block == "t12-f48"]
    every = one.assign(label_total=one.method_total / one.label.nunique())
    every = every.assign(K=every.K.where(every.K != D.OTHER_K, 99))
    D.check_tidy(every)
    with pytest.raises(UserFixableError, match="not 1"):
        D.check_tidy(every.assign(share_within_method=every.share_within_method * 0.5,
                                  count=every["count"] * 0.5))
    # what stays allowed: chosen rows only (no 'others' row), and a gene without molecules in the method
    some = tab[tab.K != D.OTHER_K]
    D.check_tidy(some)
    D.check_tidy(some[D.TIDY_COLS])
    none = tab.copy()
    gene = none.gene.iloc[0]
    sel = (none.gene == gene) & (none.block == "t12-f48")
    none.loc[sel, ["share_within_method", "count", "gene_total"]] = 0.0
    D.check_tidy(none)


def test_group_and_label_rows_that_share_a_label_are_not_summed(tmp_path, run_json):
    """A label drawn in its own row and inside a group row counts twice on purpose (warned when computed): the
    shares of that block may add up above 1, and the table redraws."""
    pa, pc, mk, ca, cc = _inputs(tmp_path)
    g = tmp_path / "groups.tsv"
    g.write_text(GROUPS_TSV)
    code, res = run_json("plot", "dotplot", "--block", f"Programs=t12-f8:{pa}:{mk}", "--rows",
                         "Programs:4,Lymphoid,others", "--genes", THEMES, "--groups", str(g),
                         "--colors", f"t12-f8:{ca}", "-o", str(tmp_path / "twice"))
    assert code == 0, res.get("message")
    assert any("more than one row" in w for w in res["warnings"])
    tab = pd.read_csv(tmp_path / "twice.dotplot.tsv", sep="\t", dtype={"members": str})
    assert tab.groupby("gene")["share_within_method"].sum().max() > 1.0
    code, res = run_json("plot", "dotplot", "--tidy", str(tmp_path / "twice.dotplot.tsv"), "-o",
                         str(tmp_path / "again"))
    assert code == 0, res.get("message")


def test_tidy_says_which_options_it_does_not_use(tmp_path, run_json):
    code, res = run_json("plot", "dotplot", "--tidy", str(REFERENCE), "--rows", "t12-f48:31,others",
                         "--label-mode", "name", "--others-name", "Rest", "--name-genes", "2", "--max-members", "3",
                         "--colors", "t12-f48:colours.tsv", "--groups", "groups.tsv", "--names", "t12-f48:names.tsv",
                         "--draft-names", "-d", "some-dataset", "-s", "a-sample", "-o", str(tmp_path / "w"))
    assert code == 0, res.get("message")
    said = [w for w in res["warnings"] if "--tidy redraws the table as it is" in w]
    assert len(said) == 1
    assert ("so --rows, --groups, --others-name, --max-members, --name-genes, --colors, --names, --draft-names, -d, "
            "-s, --label-mode were not used: the rows, their names and their colours come from the table. To change "
            "them, run the command with --block instead") in said[0]
    # one option: 'was'; the options that change the look, and the genes, are used and not named
    code, res = run_json("plot", "dotplot", "--tidy", str(REFERENCE), "--rows", "t12-f48:31", "--cell-mm", "3.2",
                         "--vlim", "4", "--genes", "Podocyte:PDPN,GPRC5A", "--title", "T", "--size-scale", "linear",
                         "-o", str(tmp_path / "w2"))
    assert code == 0, res.get("message")
    said = [w for w in res["warnings"] if "--tidy" in w]
    assert len(said) == 1 and "so --rows was not used" in said[0]
    assert res["result"]["genes"] == ["PDPN", "GPRC5A"]
    code, res = run_json("plot", "dotplot", "--tidy", str(REFERENCE), "--cell-mm", "3.2", "-o", str(tmp_path / "w3"))
    assert code == 0 and not [w for w in res.get("warnings", []) if "--tidy" in w]
