"""The marker dot plot is kept once, in cartoagent-lite (docs/adr/0022-cartoagent-lite-is-the-base.md, step 6):
cartoagent/dotplot.py, plotting.py and tsv.py hand out lite's objects, lite's errors and notes come out as
cartoagent's, no drawing code is left in cartoagent, the same table gives the same figure bytes from both packages,
and `plot dotplot --published` draws a Catalog's published tables. Offline."""

import hashlib
import json
import logging
import subprocess
from pathlib import Path

import pandas as pd
import pytest
import yaml

from cartoagent import colors, dotplot as D, lite, plotting as P, tools, tsv
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_single, write_table

ld = lite.load("dotplot")
fs = lite.load("figstyle")
tb = lite.load("tables")
ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "runbooks" / "compare-models-kidney" / "common" / "05-flows-dotplots" / "results" / "glomeruli.dotplot.tsv"


# ---------------------------------------------------------------- one copy

def test_every_name_is_lites_object():
    for name in D.SHARED + D.WARNS:
        f = getattr(D, name)
        assert f.__wrapped__ is getattr(ld, name), name
        assert f.__module__ == "cartoagent.dotplot", name
    for name in D.SAME:
        assert getattr(D, name) is getattr(ld, name), name
    for name in ("style", "dot_matrix", "label_text", "size_handles", "cmap", "mm", "members_text", "shorten_genes",
                 "dot_area_fraction", "pick_font", "_STYLED", "DIV_CMAP", "OTHER_COLOR", "LABEL_MODES"):
        assert getattr(P, name) is getattr(fs, name), name
    for name in ("read_tsv", "write_tsv", "read_header", "_open_text"):
        assert getattr(tsv, name) is getattr(tb, name), name


def test_missing_colour_is_the_same():
    assert colors.MISSING_HEX == fs.MISSING_HEX


# ---------------------------------------------------------------- errors and notes

def test_lite_errors_are_cartoagent_errors():
    with pytest.raises(D.DotplotError, match="--genes") as e:
        D.parse_genes("A:")
    assert isinstance(e.value, UserFixableError) and isinstance(e.value, ValueError)
    tab = D.text_as_breaks(tsv.read_tsv(REF, dtype={"label": str}))
    with pytest.raises(D.DotplotError, match="theme"):
        D.plot_dotplot(tab, theme_valign="middle")


def test_a_lite_warning_reaches_the_cartoagent_logger(caplog):
    labels = [0, 1, 2]
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        D.block_rows("B", "lay", labels, ["0", "1", "2", "others"], {}, {})
    assert any("'others' row is empty" in r.getMessage() for r in caplog.records)


def test_a_lite_warning_reaches_the_json_warnings(tmp_path, run_json, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pb = tmp_path / "pb.tsv"
    pd.DataFrame({"gene": ["A", "B"], "0": [5, 1], "1": [1, 5]}).to_csv(pb, sep="\t", index=False)
    code, res = run_json("plot", "dotplot", "--block", f"L=lay:{pb}", "--rows", "L:0,1,others",
                         "--genes", "A,B", "-o", str(tmp_path / "x"))
    assert code == 0, res
    assert any("'others' row is empty" in w for w in res["warnings"])


# ---------------------------------------------------------------- no drawing code left here

def test_no_drawing_code_is_left_in_cartoagent():
    thin = (ROOT / "cartoagent" / "dotplot.py").read_text()
    assert len(thin.splitlines()) < 120
    for word in ("add_axes", "scatter", "savefig", "plt.figure", "axvline", "np.log2", "groupby"):
        assert word not in thin, word
    cmd = (ROOT / "cartoagent" / "commands" / "_plot" / "dotplot.py").read_text()
    for word in ("add_axes", "scatter", "colorbar", "def method_metrics", "def block_rows", "def parse_block"):
        assert word not in cmd, word
    plot = (ROOT / "cartoagent" / "plotting.py").read_text()
    for word in ("def dot_matrix", "def style", "def label_text"):
        assert word not in plot, word
    assert "read_csv" not in (ROOT / "cartoagent" / "tsv.py").read_text()


# ---------------------------------------------------------------- the same figure from the same table

def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.mark.skipif(not REF.is_file(), reason="the reference tidy table is not in this checkout")
@pytest.mark.parametrize("look", [{}, {"theme_headings": "level", "cell_mm": 2.7, "theme_font_pt": 5,
                                       "block_title_align": "right"}])
def test_the_same_table_gives_the_same_bytes(tmp_path, run_json, monkeypatch, look):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "946684800")
    monkeypatch.chdir(tmp_path)
    opts = {"theme_headings": "--theme-headings", "cell_mm": "--cell-mm", "theme_font_pt": "--theme-font-pt",
            "block_title_align": "--block-title-align"}
    argv = [w for k, v in look.items() for w in (opts[k], str(v))]
    code, res = run_json("plot", "dotplot", "--tidy", str(REF), *argv, "-o", str(tmp_path / "ca"))
    assert code == 0, res
    res = res["result"]
    ca = tmp_path / "ca.dotplot"
    tab = ld.text_as_breaks(tb.read_tsv(REF, dtype={"label": str}))
    fs.style(6.5)
    fig, info = ld.plot_dotplot(tab, **look)
    assert [info["width_mm"], info["height_mm"]] == [res["width_mm"], res["height_mm"]]
    assert info["genes"] == res["genes"] and info["themes"] == res["themes"]
    fs.save_figure(fig, str(tmp_path / "lite"), dpi=300, formats=("png",), close=False)
    assert _sha(tmp_path / "lite.png") == _sha(f"{ca}.png")
    P.save_figure(fig, str(tmp_path / "litep"), dpi=300, formats=("pdf", "png", "svg"))
    for ext in ("pdf", "png", "svg"):
        assert _sha(tmp_path / f"litep.{ext}") == _sha(f"{ca}.{ext}"), ext


# ---------------------------------------------------------------- --published

@pytest.fixture
def published(tmp_path, monkeypatch):
    """make_single's Catalog with a published DE table for t12-f3, an isolated cache and no Runbook."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    folder = make_single(tmp_path / "data" / "single")
    write_table(folder / "t12-f3-bulk-de.tsv", ["gene", "factor", "Chi2", "pval", "FoldChange", "gene_total",
                                                "log10pval"],
                [["NPHS1", 0, 50.0, 1e-10, 8.0, 6, 10.0], ["UMOD", 1, 60.0, 1e-12, 9.0, 10, 12.0],
                 ["UMOD", 2, 1.0, 0.3, 1.1, 10, 0.5]])
    cat = yaml.safe_load((folder / "catalog.yaml").read_text())
    cat["assets"]["factors"][0]["de"] = "t12-f3-bulk-de.tsv"
    (folder / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return folder


def test_published_draws_the_catalogs_tables(published, tmp_path, run_json):
    out = tmp_path / "work" / "pub"
    code, res = run_json("plot", "dotplot", "-d", str(published), "--published", "t12-f3", "-o", str(out))
    assert code == 0, res
    assert res["result"]["genes"] == ["NPHS1", "UMOD"] and res["result"]["themes"] == ["0", "1"]
    assert any("fewer than 2 marker genes" in w for w in res["warnings"])
    rec = json.loads(Path(f"{out}.dotplot.plot.provenance.json").read_text())
    assert rec["params"]["published"] == [{"title": "t12-f3", "layer": "t12-f3"}]
    assert rec["params"]["top"] == 2 and rec["params"]["counts_table"] == {"t12-f3": "model"}
    assert rec["inputs"]["counts_tables"] and rec["inputs"]["marker_tables"]
    assert [p["gene"] for p in rec["notes"]["picked_genes"]] == ["NPHS1", "UMOD"]
    # the same numbers as lite's published_block on the same two tables
    tab = tsv.read_tsv(f"{out}.dotplot.tsv")
    pub = ld.Published(model="t12-f3", counts=ld.read_pseudobulk([published / "t12-f3-model.tsv"]),
                       counts_key="model", counts_from="m",
                       fold=ld.fold_changes(ld.published_de(tb.read_tsv(published / "t12-f3-bulk-de.tsv"))))
    want, _ = ld.published_block(pub, [("0", ["NPHS1"]), ("1", ["UMOD"])], warn=lambda *a: None)
    for col in ("share_within_method", "log2_enrichment", "count", "gene_total"):
        assert tab[col].round(5).tolist() == want[col].round(5).tolist(), col
    assert tab["enrichment_source"].tolist() == want["enrichment_source"].tolist()
    # a run without --published keeps its Record as it was
    code, res = run_json("plot", "dotplot", "--tidy", f"{out}.dotplot.tsv", "-o",
                         str(tmp_path / "work" / "again"))
    assert code == 0, res
    rec = json.loads((tmp_path / "work" / "again.dotplot.plot.provenance.json").read_text())
    assert not {"published", "top", "counts_table"} & set(rec["params"])
    assert not {"counts_tables", "marker_tables"} & set(rec["inputs"])


def test_published_refusals(published, tmp_path, run_json):
    out = str(tmp_path / "work" / "x")
    code, res = run_json("plot", "dotplot", "--published", "t12-f3", "-o", out)
    assert code == 4 and "-d" in res["message"]
    code, res = run_json("plot", "dotplot", "-d", str(published), "--published", "t12-f3", "--tidy", "t.tsv",
                         "-o", out)
    assert code == 4 and "drop --tidy" in res["message"]
    code, res = run_json("plot", "dotplot", "-d", str(published), "--published", "t12-f3", "--published", "B=seg",
                         "-o", out)
    assert code == 4 and "need the genes given" in res["message"]
    code, res = run_json("plot", "dotplot", "-d", str(published), "--published", "seg", "-o", out)
    assert code == 4 and "publishes no marker table" in res["message"]
    code, res = run_json("plot", "dotplot", "-d", str(published), "--published", "seg", "--genes", "NPHS1,UMOD",
                         "-o", out)
    assert code == 0, res


# ---------------------------------------------------------------- the Record says which lite code drew it

def test_record_names_the_lite_commit(monkeypatch):
    f = lite.folder()
    if f is None or not (Path(f) / ".git").exists():
        pytest.skip("lite/ is not a git checkout here")
    monkeypatch.setattr(tools, "_VERSIONS", {})
    head = subprocess.run(["git", "-C", str(f), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    v = tools.code_version()
    if not v:
        pytest.skip("cartoagent is not run from a git checkout here")
    assert v["lite"]["commit"] == head and isinstance(v["lite"]["uncommitted_edits"], bool)
