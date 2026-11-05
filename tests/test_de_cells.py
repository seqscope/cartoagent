"""`cartoagent de cells` on the synthetic MEX fixture (tests/fixtures/mex/, see its make_fixture.py), plus the
single-cell tests of cartoagent.stats that the command relies on. Offline: the R methods run only when an Rscript
with the needed packages is found, and skip otherwise.

Fixture: groups A (a1, a2) and B (b1, b2, b3; b3 has 5 cells of label 0); labels 0 (tested), 1, 2.
  UPB higher in B within label 0; FLAT flat; RARE never in label 0 (not eligible); NEIGH high in label 1
  (eligible in label 0, flagged low_spec); FILL a high constant rate.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import sparse, stats

from cartoagent import singlecell as SC, stats as ST
from cartoagent.commands._de import cells as D
from cartoagent.errors import UserFixableError

MEX = Path(__file__).resolve().parent / "fixtures" / "mex"
GENES = ["UPB", "FLAT", "RARE", "NEIGH", "FILL"]
GROUPS = "A:a1,a2;B:b1,b2,b3"


def _r_with(pkgs, env=("CARTOAGENT_RSCRIPT",)):
    """An Rscript (from env or PATH) whose R has `pkgs`, else None."""
    for r in [os.environ.get(e) for e in env] + [shutil.which("Rscript")]:
        if r and os.path.isfile(r):
            expr = " && ".join(f"requireNamespace('{p}', quietly = TRUE)" for p in pkgs) or "TRUE"
            if subprocess.run([r, "-e", f"quit(status = if ({expr}) 0 else 3)"], capture_output=True).returncode == 0:
                return r
    return None


R_BASE = _r_with(())
R_EDGER = _r_with(("edgeR", "limma"))
R_SEURAT = _r_with(("Seurat",), env=("CARTOAGENT_SEURAT_RSCRIPT", "CARTOAGENT_RSCRIPT"))
need_r = pytest.mark.skipif(R_BASE is None, reason="no Rscript")
need_edger = pytest.mark.skipif(R_EDGER is None, reason="no Rscript with edgeR and limma")
need_seurat = pytest.mark.skipif(R_SEURAT is None, reason="no Rscript with Seurat")


@pytest.fixture
def no_r_env(monkeypatch):
    monkeypatch.delenv("CARTOAGENT_RSCRIPT", raising=False)
    monkeypatch.delenv("CARTOAGENT_SEURAT_RSCRIPT", raising=False)


def _copy_mex(tmp_path):
    d = tmp_path / "mex"
    shutil.copytree(MEX, d, ignore=shutil.ignore_patterns("*.py", "__pycache__"))
    return d


def _fake_rscript(tmp_path, status):
    f = tmp_path / f"Rscript{status}"
    f.write_text(f"#!/bin/sh\nexit {status}\n")
    f.chmod(0o755)
    return f


# ---------------------------------------------------------------- the stats the command uses

def test_wilcox_matches_scipy_and_ties():
    rng = np.random.default_rng(3)
    A = rng.poisson(0.6, size=(80, 6)).astype(float)
    B = rng.poisson(1.0, size=(50, 6)).astype(float)
    A[:, 5] = 0
    B[:, 5] = 0                                                   # all tied: NaN
    w = ST.wilcox_sparse(sparse.csc_matrix(A), sparse.csc_matrix(B))
    for j in range(5):
        r = stats.mannwhitneyu(B[:, j], A[:, j], alternative="two-sided", method="asymptotic", use_continuity=True)
        assert np.isclose(w["p"][j], r.pvalue, rtol=1e-8)
        assert np.isclose(w["auc"][j], r.statistic / (len(A) * len(B)))
        assert np.isclose(w["log10p"][j], -np.log10(r.pvalue), rtol=1e-6)
    assert np.isnan(w["p"][5])


def test_wilcox_extreme_log10p_finite():
    A = sparse.csc_matrix(np.zeros((3000, 1)))
    B = sparse.csc_matrix(np.ones((3000, 1)) * 2.0)
    w = ST.wilcox_sparse(A, B)
    assert np.isfinite(w["log10p"][0]) and w["log10p"][0] > 300


@need_r
def test_wilcox_matches_r_wilcox_test(tmp_path):
    rng = np.random.default_rng(11)
    A = rng.poisson(0.8, 40).astype(float)
    B = rng.poisson(1.5, 30).astype(float)
    f = tmp_path / "v.tsv"
    pd.DataFrame({"v": np.r_[A, B], "g": ["A"] * 40 + ["B"] * 30}).to_csv(f, sep="\t", index=False)
    code = (f"d <- read.delim('{f}'); cat(suppressWarnings(wilcox.test(d$v[d$g=='B'], d$v[d$g=='A'], "
            "exact=FALSE, correct=TRUE))$p.value)")
    p_r = float(subprocess.run([R_BASE, "-e", code], capture_output=True, text=True, check=True).stdout)
    w = ST.wilcox_sparse(sparse.csc_matrix(A[:, None]), sparse.csc_matrix(B[:, None]))
    assert np.isclose(w["p"][0], p_r, rtol=1e-6)


# ---------------------------------------------------------------- fixture

def test_fixture_is_an_sc_mex_layout():
    for s in ("a1", "a2", "b1", "b2", "b3"):
        assert SC.mex_complete(MEX / s)
        assert SC.require_full_resolution(MEX / s)["cell_model"] == "seg"
    smp = SC.Sample(MEX / "a2")
    assert smp.genes == GENES[::-1]
    assert (smp.align(GENES).toarray()[:, 0] == smp.X.toarray()[:, 4]).all()
    assert np.isnan(smp.labels[-1]) and (smp.labels[:60] >= 0).all()


# ---------------------------------------------------------------- command

def test_de_cells_wilcox(tmp_path, run_json, no_r_env):
    out = tmp_path / "w"
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0", "--methods", "wilcox",
                       "--min-count", "30", "--min-cells-per-sample", "20", "-o", str(out))
    assert code == 0, p
    r = p["result"]
    assert r["contrast"] == "A_vs_B" and "higher in B" in r["direction"]
    t = pd.read_csv(f"{out}.wilcox.tsv", sep="\t")
    assert "log2fc_B_vs_A" in t.columns and set(t["contrast"]) == {"A_vs_B"}
    assert list(t.columns[:21]) == ["test", "contrast", "K", "name", "gene", "log2fc_B_vs_A", "effect_raw", "se",
                                    "log10p", "p_perm", "fdr", "count_A", "count_B", "n_units_A", "n_units_B",
                                    "pct_A", "pct_B", "rank_p", "rank_up", "flags", "direction"]
    g = t.set_index("gene")
    assert g.loc["UPB", "log2fc_B_vs_A"] > 1 and g.loc["UPB", "direction"] == "B"
    assert g.loc["UPB", "rank_p"] == 1 and g.loc["UPB", "fdr"] < 1e-6
    assert g.loc["UPB", "name"] == "T0"                             # names from the MEX cells tables
    assert "RARE" not in g.index                                    # not eligible -> not tested
    assert "low_spec_A" in g.loc["NEIGH", "flags"]
    assert g.loc["UPB", "n_units_A"] == 110 and g.loc["UPB", "n_units_B"] == 100   # b3 (5 cells) dropped
    # BH within K on the tested genes, from cartoagent.stats
    assert np.allclose(t["fdr"], ST.bh_from_log10p(t["log10p"].to_numpy()), rtol=1e-5)
    # Seurat p_val_adj: Bonferroni over ALL panel features (5 genes), not the tested ones
    assert np.allclose(t["p_bonf"], np.minimum(1.0, t["p"] * len(GENES)))
    e = pd.read_csv(f"{out}.eligibility.tsv", sep="\t").set_index("gene")
    assert not e.loc["RARE", "pass_primary"] and e.loc["UPB", "pass_primary"]
    assert e.loc["UPB", "n_cells_B"] == 100 and e.loc["UPB", "n_samples_B"] == 2
    s = pd.read_csv(f"{out}.samples.tsv", sep="\t").set_index("sample")
    assert not s.loc["b3", "included"] and s.loc["a1", "n_cells"] == 60
    prov = json.loads((tmp_path / "w.de.provenance.json").read_text())
    assert prov["params"]["min_count"] == 30 and prov["params"]["methods"] == ["wilcox"]
    assert "inflated" in prov["notes"]["independence"]
    gates = {x["key"]: x for x in r["gates"]}
    assert gates["min_count"]["origin"] == "flag" and gates["min_pct"]["origin"] == "default"
    assert gates["min_pct"]["class"] == "CONVENTION"
    assert r["summary"]["wilcox"]["0"]["top_up"][0] == "UPB"
    assert not r["label_warnings"]


def test_de_cells_matches_direct_stats():
    """The command's wilcox numbers are the cartoagent.stats functions on the label's cells of the kept Samples."""
    loaded, genes, _ = D.load_mex(MEX, ["a1", "a2", "b1", "b2"])
    j = genes.index("UPB")
    mats = {}
    for grp, ss in (("A", ["a1", "a2"]), ("B", ["b1", "b2"])):
        parts = []
        for s in ss:
            smp = loaded[s]
            idx = np.flatnonzero(smp.labels == 0)
            parts.append(ST.lognorm(smp.Xa[idx], smp.n_counts[idx])[:, [j]])
        mats[grp] = sparse.vstack(parts).tocsc()
    w = ST.wilcox_sparse(mats["A"], mats["B"])
    fc = ST.seurat_log2fc(mats["A"], mats["B"])
    order, groups = SC.parse_groups(GROUPS)
    by = {g: [s for s in groups if groups[s] == g] for g in order}
    inc = {"a1", "a2", "b1", "b2"}
    el = pd.DataFrame({"gene": ["UPB"], "count_A": 1, "count_B": 1, "pct_A": 1, "pct_B": 1, "spec_A": 1,
                       "spec_B": 1, "spec_flags": "."})
    loaded_all, genes_all, _ = D.load_mex(MEX, list(groups))
    t = D.run_wilcox(loaded_all, by, inc, 0, ["UPB"], np.array([genes_all.index("UPB")]), "A", "B", el, "T0",
                     "A_vs_B", "log2fc_B_vs_A", len(genes_all))
    assert np.isclose(t["log10p"].iat[0], w["log10p"][0]) and np.isclose(t["log2fc_B_vs_A"].iat[0], fc[0])


def test_de_cells_v4_fold_change_differs(tmp_path, no_r_env):
    from cartoagent import cli
    outs = {}
    for v in ("5", "4"):
        out = tmp_path / f"v{v}"
        with pytest.raises(SystemExit) as e:
            cli.main(["de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0", "--methods", "wilcox",
                      "--min-count", "30", "--fc-version", v, "-o", str(out)])
        assert e.value.code == 0
        outs[v] = pd.read_csv(f"{out}.wilcox.tsv", sep="\t").set_index("gene")
    assert np.allclose(outs["5"]["log10p"], outs["4"]["log10p"].loc[outs["5"].index])
    assert not np.allclose(outs["5"]["log2fc_B_vs_A"], outs["4"]["log2fc_B_vs_A"].loc[outs["5"].index])


def test_de_cells_groups_tsv_and_compare(tmp_path, run_json, no_r_env):
    f = tmp_path / "groups.tsv"
    f.write_text("sample\tgroup\na1\tctrl\na2\tctrl\nb1\tcase\nb2\tcase\nb3\tother\n")
    out = tmp_path / "g"
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups-tsv", str(f), "--compare", "case,ctrl",
                       "-k", "0", "--methods", "wilcox", "--min-count", "30", "-o", str(out))
    assert code == 0, p
    t = pd.read_csv(f"{out}.wilcox.tsv", sep="\t").set_index("gene")
    assert "log2fc_ctrl_vs_case" in t.columns and t.loc["UPB", "log2fc_ctrl_vs_case"] < -1
    assert t.loc["UPB", "direction"] == "case"


def test_de_cells_params_file(tmp_path, run_json, no_r_env):
    pf = tmp_path / "params.yaml"
    pf.write_text("de_cells:\n  min_count:\n    value: 30\n    class: DRAFT\n    source: test\n"
                  "  min_cells_per_sample: 1\n")
    out = tmp_path / "pf"
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0", "--methods", "wilcox",
                       "--params", str(pf), "-o", str(out))
    assert code == 0, p
    gates = {x["key"]: x for x in p["result"]["gates"]}
    assert gates["min_count"]["origin"] == "params-file" and gates["min_count"]["value"] == 30
    t = pd.read_csv(f"{out}.wilcox.tsv", sep="\t").set_index("gene")
    assert t.loc["UPB", "n_units_B"] == 105                         # b3 kept with min_cells_per_sample 1


def test_de_cells_errors(tmp_path, run_json, no_r_env):
    x = str(tmp_path / "x")
    base = ("de", "cells", "--mex", str(MEX), "--methods", "wilcox", "-o", x)
    assert run_json(*base, "--groups", "A:a1", "-k", "0")[0] == 4                 # one group
    code, p = run_json(*base, "--groups", "A:a1;B:zz", "-k", "0")                 # no such Sample
    assert code == 4 and "a1, a2, b1, b2, b3" in p["message"]
    assert run_json(*base, "--groups", "A:a1;B:b1", "-k", "9")[0] == 4            # no such label
    assert run_json(*base, "--groups", "A:a1;B:b1", "-k", "x")[0] == 4
    assert run_json("de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0", "--methods", "ttest",
                    "-o", x)[0] == 4
    assert run_json(*base, "--groups", GROUPS, "-k", "0", "--min-pct", "2")[0] == 4
    assert run_json("de", "cells", "--mex", str(tmp_path / "none"), "--groups", GROUPS, "-k", "0", "--methods",
                    "wilcox", "-o", x)[0] == 4


def test_de_cells_refuses_subsampled_mex(tmp_path, run_json, no_r_env):
    d = _copy_mex(tmp_path)
    f = d / "b1" / SC.PROVENANCE
    prov = json.loads(f.read_text())
    prov["params"].update(subsampled=True, for_per_cell_de=False, export_zoom=10, max_zoom=12)
    f.write_text(json.dumps(prov))
    code, p = run_json("de", "cells", "--mex", str(d), "--groups", GROUPS, "-k", "0", "--methods", "wilcox",
                       "-o", str(tmp_path / "x"))
    assert code == 4 and "subsampled" in p["message"]


def test_de_cells_warns_on_label_names_that_differ(tmp_path, run_json, no_r_env):
    d = _copy_mex(tmp_path)
    c = pd.read_csv(d / "b1" / SC.CELLS_FILE, sep="\t", dtype={"barcode": str})
    c.loc[c["label"] == 0, "label_name"] = "Other"
    c.to_csv(d / "b1" / SC.CELLS_FILE, sep="\t", index=False, na_rep="NA")
    code, p = run_json("de", "cells", "--mex", str(d), "--groups", GROUPS, "-k", "0", "--methods", "wilcox",
                       "--min-count", "30", "-o", str(tmp_path / "x"))
    assert code == 0
    assert any("different names" in w for w in p["result"]["label_warnings"])
    assert any("different names" in w for w in p["warnings"])


def test_de_cells_warns_on_per_sample_cell_model(tmp_path, run_json, no_r_env):
    """With -d, a cell model of a Multi-sample dataset fitted per Sample is warned about."""
    from helpers.catalogs import _register, make_multi, write_table
    cat = make_multi(tmp_path / "cat", samples=("a1", "a2", "b1", "b2", "b3"))
    for s in ("a1", "a2", "b1", "b2", "b3"):
        sd = cat / f"toy-multi-{s}"
        write_table(sd / "seg-alias.tsv", ["Name", "Alias"], [[0, f"Cluster0-{s}"]])
        write_table(sd / "seg-rgb.tsv", ["Name", "Color_index", "R", "G", "B"],
                    [[k, k, 0.5, 0.5, 0.5] for k in range(3)])
        _register(sd, "seg", {"cells_id": "seg", "alias": "seg-alias.tsv", "rgb": "seg-rgb.tsv"})
    code, p = run_json("de", "cells", "-d", str(cat), "--mex", str(MEX), "--groups", GROUPS, "-k", "0",
                       "--methods", "wilcox", "--min-count", "30", "-o", str(tmp_path / "x"))
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["dataset"]["per_sample_model"] is True and r["dataset"]["cell_model"] == "seg"
    assert any("fitted per Sample" in w for w in r["label_warnings"])
    t = pd.read_csv(tmp_path / "x.wilcox.tsv", sep="\t")
    assert set(t["name"]) == {"Cluster0-a1"}                        # names of the first Sample, from the Catalog


def test_de_cells_dry_run(tmp_path, run_json, no_r_env):
    code, p = run_json("--dry-run", "de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0,1",
                       "-o", str(tmp_path / "x"))
    assert code == 0 and p["result"]["dry_run"] and p["result"]["labels"] == [0, 1]
    assert not list(tmp_path.glob("x.*"))


# ---------------------------------------------------------------- Rscript choice

def test_rscript_flag_and_env(tmp_path, monkeypatch, run_json, no_r_env):
    fake = _fake_rscript(tmp_path, 0)
    assert D.rscript(type("A", (), {"rscript": str(fake)})()) == str(fake)
    monkeypatch.setenv("CARTOAGENT_RSCRIPT", str(fake))
    assert D.rscript(None) == str(fake)
    assert D.seurat_rscript(None, check=False) == str(fake)          # falls back to the pseudobulk Rscript
    monkeypatch.delenv("CARTOAGENT_RSCRIPT")
    # a missing --rscript is a user-fixable error (exit 4) that says wilcox needs no R
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", "A:a1,a2;B:b1,b2", "-k", "0",
                       "--min-count", "30", "--methods", "pseudobulk-edger", "--rscript",
                       str(tmp_path / "nope" / "Rscript"), "-o", str(tmp_path / "x"))
    assert code == 4 and "--methods wilcox" in p["message"]
    # an R without edgeR / limma is exit 4 too, before any work
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", "A:a1,a2;B:b1,b2", "-k", "0",
                       "--methods", "wilcox,pseudobulk-limma", "--rscript", str(_fake_rscript(tmp_path, 3)),
                       "-o", str(tmp_path / "y"))
    assert code == 4 and "edgeR and limma" in p["message"]
    assert not list(tmp_path.glob("y.*"))


def test_seurat_wilcox_missing_seurat(tmp_path, run_json, no_r_env):
    no_seurat = _fake_rscript(tmp_path, 3)                       # an R whose requireNamespace('Seurat') fails
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", "A:a1,a2;B:b1,b2", "-k", "0", "--methods",
                       "seurat-wilcox", "--seurat-rscript", str(no_seurat), "-o", str(tmp_path / "x"))
    assert code == 4 and "Seurat is not installed" in p["message"]
    with pytest.raises(UserFixableError, match="Seurat is not installed"):
        D.seurat_rscript(type("A", (), {"seurat_rscript": str(no_seurat), "rscript": None})())
    with pytest.raises(UserFixableError, match="not found"):
        D.seurat_rscript(type("A", (), {"seurat_rscript": str(tmp_path / "nope"), "rscript": None})())


def test_r_scripts_are_package_files():
    assert D.R_SCRIPT.is_file() and D.SEURAT_R_SCRIPT.is_file()
    assert D.R_SCRIPT.parent.name == "R" and D.R_SCRIPT.parent.parent.name == "cartoagent"


# ---------------------------------------------------------------- tidy

def test_finish_tidy_breaks_log10p_ties_by_abs_fc():
    """Equal log10p (e.g. Seurat p = 0 -> inf) is ranked by |log2FC|, not by the panel order."""
    t = pd.DataFrame({"test": "x", "contrast": "a_vs_b", "K": 1, "name": "n",
                      "gene": ["G1", "G2", "G3", "G4"], "fc": [0.3, 2.5, -4.0, 1.0],
                      "effect_raw": np.nan, "se": np.nan, "log10p": [np.inf, np.inf, np.inf, 5.0],
                      "p_perm": np.nan, "count_a": 1, "count_b": 1, "n_units_a": 1, "n_units_b": 1,
                      "pct_a": 0.1, "pct_b": 0.1, "flags": "."})
    r = D.finish_tidy(t, "a", "b", "fc").set_index("gene")
    assert list(r.index) == ["G3", "G2", "G1", "G4"]
    assert r.loc["G2", "rank_up"] == 1 and r.loc["G1", "rank_up"] == 2 and r.loc["G4", "rank_up"] == 3
    assert r.loc["G3", "rank_p"] == 1 and r.loc["G3", "direction"] == "a"
    assert (r.loc[["G1", "G2", "G3"], "fdr"] == 0).all()


def test_finish_tidy_fdr_within_each_label():
    t = pd.DataFrame({"test": "x", "contrast": "a_vs_b", "K": [0, 0, 1, 1], "name": "n",
                      "gene": ["G1", "G2", "G1", "G2"], "fc": [1.0, -1.0, 0.5, 0.0], "effect_raw": np.nan,
                      "se": np.nan, "log10p": [3.0, 1.0, 3.0, np.nan], "p_perm": np.nan, "count_a": 1,
                      "count_b": 1, "n_units_a": 1, "n_units_b": 1, "pct_a": 0.1, "pct_b": 0.1, "flags": "."})
    r = D.finish_tidy(t, "a", "b", "fc")
    k0 = r[r["K"] == 0].set_index("gene")
    assert np.isclose(k0.loc["G1", "fdr"], 2e-3) and np.isclose(k0.loc["G2", "fdr"], 0.1)
    k1 = r[r["K"] == 1].set_index("gene")
    assert np.isclose(k1.loc["G1", "fdr"], 1e-3) and np.isnan(k1.loc["G2", "fdr"])
    assert k1.loc["G2", "direction"] == "none"


# ---------------------------------------------------------------- R plumbing with a stand-in Rscript (offline)

FAKE_R = '''#!{python}
"""Stand-in Rscript: `-e EXPR` (package checks) succeeds; de_cells.R writes edgeR / limma raw tables and
seurat_findmarkers.R a FindMarkers table, in the files and columns the real scripts write."""
import sys
import numpy as np
import pandas as pd
from scipy import sparse
from cartoagent import singlecell as SC, stats as ST

a = sys.argv[1:]
if a[0] == "-e":
    sys.exit(0)
script, rest = a[0], a[1:]
if script.endswith("de_cells.R"):
    cf, sf, gf, pre, methods, norm = rest
    cnt = pd.read_csv(cf, sep="\\t").set_index("gene")
    smp = pd.read_csv(sf, sep="\\t", dtype={{"sample": str}})
    genes = open(gf).read().split()
    lv = list(dict.fromkeys(smp["group"]))
    cpm = cnt[smp["sample"]] / smp["lib_size"].to_numpy() * 1e6
    m = {{g: cpm[smp.loc[smp["group"] == g, "sample"]].mean(axis=1) for g in lv}}
    lfc = np.log2((m[lv[1]] + 1) / (m[lv[0]] + 1)).loc[genes]
    p = np.exp(-np.abs(lfc.to_numpy()) * 5)
    if "edger" in methods:
        pd.DataFrame({{"gene": genes, "logFC": lfc.to_numpy(), "logCPM": 5.0, "F": 4.0, "PValue": p,
                       "common_dispersion": 0.1, "df_prior": 3.0}}).to_csv(pre + ".edger.raw.tsv", sep="\\t",
                                                                         index=False)
    if "limma" in methods:
        pd.DataFrame({{"gene": genes, "logFC": lfc.to_numpy(), "AveExpr": 5.0, "t": 2.0, "PValue": p,
                       "se": 0.5}}).to_csv(pre + ".limma.raw.tsv", sep="\\t", index=False)
elif script.endswith("seurat_findmarkers.R"):
    mtx, feat, cells, test, out, id1, id2 = rest
    X = SC.read_mtx(mtx).T.tocsr()
    feats = open(feat).read().split()
    c = pd.read_csv(cells, sep="\\t", dtype=str)
    tg = open(test).read().split()
    cols = [feats.index(g) for g in tg]
    L = ST.lognorm(X, np.asarray(X.sum(axis=1)).ravel())[:, cols]
    A, B = L[np.flatnonzero(c["group"] == id2)], L[np.flatnonzero(c["group"] == id1)]
    w = ST.wilcox_sparse(A, B)
    p = w["p"].copy()
    p[tg.index("UPB")] = 0.0                       # Seurat underflow
    nzA = np.asarray((A > 0).sum(axis=0)).ravel() / A.shape[0]
    nzB = np.asarray((B > 0).sum(axis=0)).ravel() / B.shape[0]
    pd.DataFrame({{"gene": tg, "p_val": p, "avg_log2FC": ST.seurat_log2fc(A, B), "pct.1": np.round(nzB, 3),
                   "pct.2": np.round(nzA, 3), "p_val_adj": np.minimum(1, p * len(feats)),
                   "seurat_version": "0.0-fake"}}).to_csv(out, sep="\\t", index=False)
else:
    sys.exit(2)
'''


@pytest.fixture
def fake_r(tmp_path, monkeypatch):
    import sys
    f = tmp_path / "bin" / "Rscript"
    f.parent.mkdir()
    f.write_text(FAKE_R.format(python=sys.executable))
    f.chmod(0o755)
    monkeypatch.setenv("CARTOAGENT_RSCRIPT", str(f))
    monkeypatch.setenv("PYTHONPATH", str(Path(D.__file__).resolve().parents[3]))
    monkeypatch.delenv("CARTOAGENT_SEURAT_RSCRIPT", raising=False)
    return f


def test_pseudobulk_and_seurat_plumbing_with_stand_in_rscript(tmp_path, run_json, fake_r):
    out = tmp_path / "all"
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0", "--min-count", "30",
                       "--methods", "wilcox,pseudobulk-edger,pseudobulk-limma,seurat-wilcox", "-o", str(out))
    assert code == 0, p.get("message")
    assert p["result"]["methods"] == ["wilcox", "pseudobulk-edger", "pseudobulk-limma", "seurat-wilcox"]
    w = pd.read_csv(f"{out}.wilcox.tsv", sep="\t").set_index("gene")
    for m in ("pseudobulk-edger", "pseudobulk-limma"):
        t = pd.read_csv(f"{out}.{m}.tsv", sep="\t").set_index("gene")
        assert set(t.index) == set(w.index) and set(t["unit"]) == {"sample"}
        assert t.loc["UPB", "log2fc_B_vs_A"] > 1 and t.loc["UPB", "direction"] == "B"
        assert t.loc["UPB", "n_units_A"] == 2 and t.loc["UPB", "n_units_B"] == 2
        assert "few_samples" in t.loc["UPB", "flags"] and t.loc["UPB", "n_cells_B"] == 100
        assert t.loc["UPB", "rank_p"] == 1
    e = pd.read_csv(f"{out}.pseudobulk-edger.tsv", sep="\t").set_index("gene")
    assert np.isclose(e.loc["UPB", "se"], abs(e.loc["UPB", "log2fc_B_vs_A"]) / 2.0, rtol=1e-4)   # |lfc| / sqrt(F)
    pb = pd.read_csv(f"{out}.pseudobulk.K0.tsv", sep="\t")
    assert list(pb.columns) == ["gene", "a1", "a2", "b1", "b2"]
    assert pb.set_index("gene").loc["UPB", "a1"] == SC.Sample(MEX / "a1").X[:60, 0].sum()
    s = pd.read_csv(f"{out}.seurat-wilcox.tsv", sep="\t").set_index("gene")
    assert s.loc["UPB", "log10p"] == np.inf and "p_underflow" in s.loc["UPB", "flags"]
    assert s.loc["UPB", "rank_p"] == 1 and s.loc["UPB", "fdr"] == 0
    rest = [g for g in w.index if g != "UPB"]
    assert np.allclose(s.loc[rest, "log10p"], w.loc[rest, "log10p"], rtol=1e-5)
    assert np.allclose(s["log2fc_B_vs_A"], w.loc[s.index, "log2fc_B_vs_A"], atol=1e-5)
    assert np.allclose(s["seurat_pct_B"], w.loc[s.index, "pct_B"], atol=5e-4)
    assert set(s["seurat_version"]) == {"0.0-fake"}
    assert not list(tmp_path.glob("all.seurat.K0.counts*"))         # Seurat inputs removed
    prov = json.loads((tmp_path / "all.de.provenance.json").read_text())
    assert prov["params"]["rscript"] == str(fake_r)
    assert any("de_cells.R" in c for c in prov["external_commands"])
    assert any("seurat_findmarkers.R" in c for c in prov["external_commands"])


def test_pseudobulk_skipped_with_too_few_samples(tmp_path, run_json, fake_r):
    out = tmp_path / "few"
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", "A:a1;B:b1,b2", "-k", "0", "--min-count", "30",
                       "--methods", "wilcox,pseudobulk-edger", "-o", str(out))
    assert code == 0
    assert (tmp_path / "few.wilcox.tsv").exists() and not (tmp_path / "few.pseudobulk-edger.tsv").exists()
    assert any("pseudobulk needs" in w for w in p["warnings"])


# ---------------------------------------------------------------- R methods (optional)

@need_edger
def test_de_cells_pseudobulk(tmp_path, run_json, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_RSCRIPT", R_EDGER)
    out = tmp_path / "pb"
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0", "--min-count", "30",
                       "--methods", "pseudobulk-edger,pseudobulk-limma", "-o", str(out))
    assert code == 0, p
    for m in ("pseudobulk-edger", "pseudobulk-limma"):
        t = pd.read_csv(f"{out}.{m}.tsv", sep="\t").set_index("gene")
        assert t.loc["UPB", "log2fc_B_vs_A"] > 1 and t.loc["UPB", "direction"] == "B"
        assert abs(t.loc["FLAT", "log2fc_B_vs_A"]) < 0.5
        assert t.loc["UPB", "n_units_A"] == 2 and t.loc["UPB", "n_units_B"] == 2
        assert "few_samples" in t.loc["UPB", "flags"]
    pb = pd.read_csv(f"{out}.pseudobulk.K0.tsv", sep="\t")
    assert list(pb.columns) == ["gene", "a1", "a2", "b1", "b2"]


@need_seurat
def test_seurat_wilcox_matches_wilcox(tmp_path, run_json):
    out = tmp_path / "s"
    code, p = run_json("de", "cells", "--mex", str(MEX), "--groups", GROUPS, "-k", "0", "--min-count", "30",
                       "--methods", "wilcox,seurat-wilcox", "--seurat-rscript", R_SEURAT, "-o", str(out))
    assert code == 0, p
    w = pd.read_csv(f"{out}.wilcox.tsv", sep="\t").set_index("gene")
    s = pd.read_csv(f"{out}.seurat-wilcox.tsv", sep="\t").set_index("gene").loc[w.index]
    assert set(s["test"]) == {"seurat-wilcox"} and "RARE" not in s.index
    assert np.allclose(s["log2fc_B_vs_A"], w["log2fc_B_vs_A"], atol=1e-5)        # Seurat v5 avg_log2FC
    assert np.allclose(s["log10p"], w["log10p"], rtol=1e-5)
    assert np.allclose(s["p_bonf"], w["p_bonf"], rtol=1e-5)                        # x panel size
    assert np.allclose(s["seurat_pct_B"], w["pct_B"], atol=5e-4)                   # Seurat rounds pct
    assert (s["n_units_B"] == 100).all() and s.loc["UPB", "direction"] == "B"
