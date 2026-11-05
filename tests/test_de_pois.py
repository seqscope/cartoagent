"""`cartoagent de samples --method pois|nb` (punkst multi-conditional-de-pois / -nb) and the BH switch, offline.

- bh_fdr: de.py now uses stats.bh_from_log10p; the old de.py function is copied here and compared value for value.
- tidy_pois on a punkst-shaped raw output (columns as punkst 0294f8d writes them).
- the command chain under --dry-run: genes_all export, pts2tiles, tiles2hex for each Sample (fitprep.hex_units,
  no hexagon PMTiles at the pitch), then multi-conditional-de-pois with the model TSV.
- the command end to end with a fake punkst (tools.run replaced) writing hexagon units and the raw DE output.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import fitprep, hexgrid, molecules as M, stats as ST, tools
from cartoagent.commands import de as DE
from cartoagent.errors import UserFixableError
from helpers.catalogs import write_model_tables

K = 3


# ================================================================ BH switch

def _old_bh_fdr(log10p):
    """commands/de.py bh_fdr before the switch to stats.bh_from_log10p (copied unchanged)."""
    lp = np.asarray(log10p, dtype=float)
    out = np.full(len(lp), np.nan)
    ok = ~np.isnan(lp) & (lp != -np.inf)
    m = int(ok.sum())
    if m == 0:
        return out
    v = lp[ok]
    order = np.argsort(-v, kind="mergesort")            # ascending p
    with np.errstate(invalid="ignore"):
        lq = -v[order] + np.log10(m / np.arange(1, m + 1))      # -inf for log10p = inf
    lq = np.minimum.accumulate(lq[::-1])[::-1]
    q = np.empty(m)
    q[order] = 10.0 ** np.minimum(lq, 0.0)
    out[ok] = q
    return out


@pytest.mark.parametrize("seed", range(6))
def test_bh_switch_is_identical(seed):
    rng = np.random.default_rng(seed)
    lp = rng.exponential(2.0, 400)
    lp[rng.choice(400, 30, replace=False)] = np.inf          # underflowed p
    lp[rng.choice(400, 20, replace=False)] = np.nan          # missing
    lp[rng.choice(400, 5, replace=False)] = -np.inf          # missing
    lp[rng.choice(400, 40, replace=False)] = 1.5             # ties
    lp[rng.choice(400, 10, replace=False)] = 0.0             # p = 1
    want = _old_bh_fdr(lp)
    for got in (DE.bh_fdr(lp), ST.bh_from_log10p(lp), ST.bh_from_log10p(pd.Series(lp))):
        assert np.array_equal(got, want, equal_nan=True)
    assert DE.bh_fdr is ST.bh_from_log10p
    assert np.array_equal(DE.bh_fdr([]), _old_bh_fdr([])) and np.isnan(DE.bh_fdr([np.nan])).all()


def test_tidy_pixel_fdr_unchanged(tmp_path):
    pre = tmp_path / "x"
    pd.DataFrame({"Slice": [0, 0, 1, 1], "Feature": ["A", "B", "C", "D"], "Beta": [1.0, -2.0, 0.1, 0.5],
                  "log10p": [12.0, np.inf, 0.3, 2.0], "Pi0": 0.1, "Pi1": 0.2, "TotalCount": 100}).to_csv(
        f"{pre}.a_vs_b.tsv", sep="\t", index=False)
    t = DE.tidy_pixel(str(pre), "a", "b", {})
    assert np.array_equal(t.set_index("gene").loc[["A", "B", "C", "D"], "fdr"].to_numpy(),
                          _old_bh_fdr([12.0, np.inf, 0.3, 2.0]), equal_nan=True)


# ================================================================ tidy_pois

RAW_HDR = ["Feature", "Factor", "Beta", "SE", "log10p", "Dist2bd", "n", "Count1", "Count2"]


def _raw(path, rows, se0=False):
    hdr = RAW_HDR[:4] + (["SE0"] if se0 else []) + RAW_HDR[4:]
    with open(path, "w") as fh:
        fh.write("\t".join(hdr) + "\n")
        for r in rows:
            fh.write("\t".join(str(v) for v in r) + "\n")
    return Path(path)


ROWS = [  # Feature Factor Beta SE log10p Dist2bd n Count1 Count2
    ("NPHS1", 0, "0.800000", "0.100000", "15.200000", "3.100000", 120, 40, 260),
    ("UMOD", 0, "-1.200000", "0.300000", "4.100000", "2.000000", 8, 30, 2),
    ("LRP2", 1, "0.000000", "0.200000", "0.000000", "0.000000", 60, 50, 50),     # untestable
    ("PODXL", 1, "-0.050000", "0.200000", "0.090000", "4.000000", 90, 70, 66),
    ("NPHS2", 2, "2.000000", "-1.000000", "0.000000", "0.000000", 30, 0, 40),    # untestable (invalid SE)
]


def test_tidy_pois_columns_direction_and_fdr(tmp_path):
    raw = _raw(tmp_path / "x.avb.tsv", ROWS)
    t = DE.tidy_pois(raw, "a", "b", {0: "Podocyte"}, min_units=10)
    assert list(t.columns) == DE.POIS_COLS
    assert t["gene"].tolist() == ["NPHS1", "UMOD", "PODXL"]          # untestable rows dropped, K then log10p
    r = t.set_index("gene")
    assert r.loc["NPHS1", "direction"] == "b" and r.loc["UMOD", "direction"] == "a"
    assert (r.loc["NPHS1", "count_a"], r.loc["NPHS1", "count_b"]) == (40, 260)   # Count1 = A (-1), Count2 = B (+1)
    assert r.loc["NPHS1", "name"] == "Podocyte" and r.loc["PODXL", "name"] == "1"
    assert bool(r.loc["UMOD", "low_n"]) and not bool(r.loc["NPHS1", "low_n"])
    assert r.loc["NPHS1", "dist2bd"] == pytest.approx(3.1) and r.loc["NPHS1", "se"] == pytest.approx(0.1)
    assert (t["contrast"] == "a_vs_b").all() and t.attrs["rows_untestable"] == 2
    # fdr over all five rows punkst wrote, before the untestable ones are dropped
    all_q = _old_bh_fdr([15.2, 4.1, 0.0, 0.09, 0.0])
    assert r.loc["NPHS1", "fdr"] == pytest.approx(all_q[0]) and r.loc["PODXL", "fdr"] == pytest.approx(all_q[3])
    keep = DE.tidy_pois(raw, "a", "b", {}, keep_untestable=True)
    assert len(keep) == 5 and set(keep["gene"]) >= {"LRP2", "NPHS2"}
    assert keep.set_index("gene").loc["LRP2", "direction"] == "none"


def test_tidy_pois_se_method_3_and_missing(tmp_path):
    rows = [r[:4] + ("0.050000",) + r[4:] for r in ROWS]
    t = DE.tidy_pois(_raw(tmp_path / "x.tsv", rows, se0=True), "a", "b", {})
    assert "se_fisher" in t.columns and t.set_index("gene").loc["NPHS1", "se_fisher"] == pytest.approx(0.05)
    with pytest.raises(UserFixableError, match="punkst wrote no"):
        DE.tidy_pois(tmp_path / "nope.tsv", "a", "b", {})


def test_pois_raw_name_prefers_existing(tmp_path):
    out = tmp_path / "o"
    assert DE.pois_raw_name(out, "a", "b")[0] == "avb"                 # punkst 0294f8d naming first
    Path(f"{out}.a_vs_b.tsv").write_text("x")
    assert DE.pois_raw_name(out, "a", "b") == ("a_vs_b", Path(f"{out}.a_vs_b.tsv"))


def test_check_pseudo_counts():
    mm = pd.DataFrame({0: [0.5, 0.5], 1: [0.25, 0.75]}, index=["A", "B"])
    with pytest.raises(UserFixableError, match="probabilities"):
        DE.check_pseudo_counts(mm, "t12-f2")
    assert DE.check_pseudo_counts(mm * 300, "t12-f2").tolist() == [300.0, 300.0]


# ================================================================ a Multi-sample Catalog

def _sample(d, id_):
    d.mkdir(parents=True, exist_ok=True)
    cat = {"id": id_, "assets": {"sge": {"all": "genes_all.pmtiles", "counts": "genes_bin_counts.json"},
                                  "factors": [{"id": "t12-f3", "model_id": "t12-f3", "decode_id": "t12-f3-pixel",
                                               "analysis_type": "multi-sample"},
                                              {"id": "seg", "decode_id": "seg", "cells_id": "seg",
                                               "pmtiles": {"cells": "seg-cells.pmtiles"}}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    write_model_tables(d, model_id="t12-f3", K=K, genes=["NPHS1", "UMOD", "PODXL", "LRP2", "NPHS2", "PTPRC"],
                       seed=0)
    (d / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": g, "count": 100, "bin": 1} for g in ("NPHS1", "UMOD", "PODXL", "LRP2", "NPHS2", "PTPRC")]))
    for x in ("genes_all.pmtiles", "seg-cells.pmtiles"):
        (d / x).write_bytes(b"")
    (d / "metainfo.yaml").write_text(yaml.safe_dump({"size": {"xmin": 0, "ymin": 0, "xmax": 100, "ymax": 50}}))
    return d


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_PUNKST", "punkst")
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    yield tmp_path
    tools.configure()


@pytest.fixture
def multi(env):
    root = env / "multi"
    root.mkdir()
    (root / "multi-catalog.yaml").write_text(yaml.safe_dump({
        "id": "toy-multi", "analysis_type": "multi-sample",
        "samples": {s: f"toy-multi-{s}/catalog.yaml" for s in ("a", "b", "c")}}))
    for s in ("a", "b", "c"):
        _sample(root / f"toy-multi-{s}", f"toy-multi-{s}")
    return root


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def _values(cmd, flag):
    i = cmd.index(flag) + 1
    out = []
    while i < len(cmd) and not cmd[i].startswith("--"):
        out.append(cmd[i])
        i += 1
    return out


# ================================================================ dry run: the command chain

def test_dry_run_command_chain(multi, monkeypatch, run_json):
    monkeypatch.setattr(M, "check_genes_all", lambda ds, **kw: {})   # no check-tile export in this test
    out = multi.parent / "out" / "pois"
    code, res = run_json("--dry-run", "de", "samples", str(multi), "-m", "t12-f3", "--samples", "a,b",
                         "--method", "pois", "--allow-remote-whole", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["dry_run"] and r["method"] == "pois" and r["hex_size"] == 12.0 and r["samples"] == ["a", "b"]
    cmds = [c.split() for c in r["commands"]]
    subs = [c[1] for c in cmds]
    assert subs == ["export-pmtiles", "pts2tiles", "tiles2hex"] * 2 + ["multi-conditional-de-pois"]
    t2h = cmds[2]
    assert _arg(t2h, "--hex-grid-dist") == "12" and "--randomize" in t2h
    pois = cmds[-1]
    txt, js = _values(pois, "--in-data"), _values(pois, "--in-meta")
    assert [Path(p).name for p in txt] == ["a.hex_12.txt", "b.hex_12.txt"]
    assert [Path(p).name for p in js] == ["a.hex_12.json", "b.hex_12.json"]
    assert _values(pois, "--labels") == ["a", "b"] and _arg(pois, "--model") == f"{out}.model.tsv"
    assert _arg(pois, "--link") == "log1p" and _arg(pois, "--min-count-per-feature") == "100"
    assert _arg(pois, "--seed") == "1" and _arg(pois, "--out") == str(out)
    assert "--max-pval" not in pois and "--min-count" not in pois and "--se-method" not in pois
    assert not Path(f"{out}.model.tsv").exists()                       # nothing written in a dry run


def test_dry_run_nb_and_options(multi, monkeypatch, run_json):
    monkeypatch.setattr(M, "check_genes_all", lambda ds, **kw: {})
    code, res = run_json("--dry-run", "de", "samples", str(multi), "-m", "t12-f3", "--samples", "c,a",
                         "--method", "nb", "--link", "log", "--se-method", "3", "--hex-size", "18",
                         "--min-count", "20", "--min-units-per-feature", "5", "--min-gene-total", "40",
                         "-o", str(multi.parent / "out" / "nb"))
    assert code == 0, res
    nb = res["result"]["commands"][-1].split()
    assert nb[1] == "multi-conditional-de-nb" and _values(nb, "--labels") == ["c", "a"]
    assert (_arg(nb, "--link"), _arg(nb, "--se-method"), _arg(nb, "--min-count")) == ("log", "3", "20")
    assert (_arg(nb, "--min-units-per-feature"), _arg(nb, "--min-count-per-feature")) == ("5", "40")
    assert Path(_values(nb, "--in-data")[0]).name == "c.hex_18.txt"


def test_grid_size_ignored_with_pois(multi, monkeypatch, run_json):
    """--grid-size is a pixel-method option: with --method pois it is not passed to punkst and a warning says so."""
    monkeypatch.setattr(M, "check_genes_all", lambda ds, **kw: {})
    code, res = run_json("--dry-run", "de", "samples", str(multi), "-m", "t12-f3", "--samples", "a,b",
                         "--method", "pois", "--grid-size", "30", "--allow-remote-whole",
                         "-o", str(multi.parent / "out" / "pg"))
    assert code == 0, res
    assert "--grid-size" not in res["result"]["commands"][-1].split()
    assert any("--grid-size is ignored with --method pois" in w for w in res["warnings"]), res["warnings"]


# ================================================================ end to end with a fake punkst

class FakePunkst:
    """tools.run stand-in: pts2tiles / tiles2hex write hexagon units; multi-conditional-de-pois / -nb write a
    raw output per pair of --labels, named as punkst 0294f8d names auto-pairwise contrasts (<A>v<B>)."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, stdout=None, **kw):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        sub = cmd[1]
        if sub == "pts2tiles":
            for ext in (".tsv", ".index", ".features.tsv"):
                Path(_arg(cmd, "--out-prefix") + ext).write_text("")
        elif sub == "tiles2hex":
            rng = np.random.default_rng(0)
            hexgrid.write_hex(_arg(cmd, "--out"), rng.uniform(0, 100, 20), rng.uniform(0, 50, 20),
                              rng.integers(1, 5, (20, 2)), ["NPHS1", "UMOD"], float(_arg(cmd, "--hex-grid-dist")))
        elif sub.startswith("multi-conditional-de-"):
            out, labs = _arg(cmd, "--out"), _values(cmd, "--labels")
            for i in range(len(labs)):
                for j in range(i + 1, len(labs)):
                    c = f"{labs[i]}v{labs[j]}"
                    _raw(f"{out}.{c}.tsv", ROWS)
                    Path(f"{out}.{c}.eta0.tsv").write_text("Feature\t0\t1\t2\nNPHS1\t1\t2\t3\n")
                    if sub.endswith("-nb"):
                        Path(f"{out}.{c}.dispersion.tsv").write_text("Feature\tbaseMean\n")
        return None


@pytest.fixture
def fake(multi, monkeypatch, tmp_path):
    export = tmp_path / "export" / "genes_all.tsv"
    export.parent.mkdir(parents=True)
    export.write_text("#X\tY\tfeature\tcount\n1.0\t1.0\tNPHS1\t1\n")
    monkeypatch.setattr(M, "export_genes_all", lambda ds, region=None, bbox=None, refresh=False,
                        decode_ids=None: str(export)[:-4])
    f = FakePunkst()
    monkeypatch.setattr(tools, "run", f)
    return f


def test_pois_end_to_end(multi, fake, run_json):
    out = multi.parent / "out" / "e2e"
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--method", "pois", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["samples"] == ["a", "b", "c"] and list(r["contrasts"]) == ["a_vs_b", "a_vs_c", "b_vs_c"]
    assert [c[1] for c in fake.calls] == ["pts2tiles", "tiles2hex"] * 3 + ["multi-conditional-de-pois"]
    c = r["contrasts"]["a_vs_b"]
    assert c["rows"] == 3 and c["rows_untestable"] == 2 and c["rows_low_n"] == 1
    assert c["top"][0]["gene"] == "NPHS1" and c["top"][0]["direction"] == "b"
    t = pd.read_csv(f"{out}.a_vs_b.tidy.tsv", sep="\t")
    assert list(t.columns) == DE.POIS_COLS and t["name"].iloc[0] == "Manual0"    # Catalog manual alias of factor 0
    model = Path(f"{out}.model.tsv").read_text().splitlines()
    assert model[0] == "Feature\t0\t1\t2" and len(model) == 7
    prov = json.loads(Path(f"{out}.de.provenance.json").read_text())
    assert prov["params"]["method"] == "pois" and prov["params"]["hex_size"] == 12.0
    assert prov["inputs"]["model"] == "t12-f3" and set(prov["inputs"]["units"]) == {"a", "b", "c"}
    assert any(o.endswith(".avb.eta0.tsv") for o in r["outputs"])
    # the hexagon units are cached: a second run builds none
    fake.calls.clear()
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--method", "nb", "--samples", "a,b",
                         "--keep-untestable", "--max-pval", "0.5", "-o", str(out) + "nb")
    assert code == 0, res
    assert [c[1] for c in fake.calls] == ["multi-conditional-de-nb"]
    c = res["result"]["contrasts"]["a_vs_b"]
    assert c["rows_tested"] == 5 and c["rows_dropped_max_pval"] == 3 and c["rows"] == 2
    assert any(o.endswith(".avb.dispersion.tsv") for o in res["result"]["outputs"])


def test_pois_refusals(multi, fake, monkeypatch, tmp_path, run_json):
    out = str(multi.parent / "out" / "x")
    roi = tmp_path / "r.geojson"
    roi.write_text(json.dumps({"type": "Feature", "properties": {"title": "r"}, "geometry": {
        "type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]}}))
    for extra, msg in ((["-r", str(roi)], "whole Samples"), (["--contrast", str(roi)], "--contrast"),
                       (["--layer", "t12-f3"], "-m"), (["--perm", "10"], "--method pixel")):
        code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--method", "pois", *extra, "-o", out)
        assert code == 4 and msg in res["message"], res
    code, res = run_json("de", "samples", str(multi), "-m", "seg", "--method", "pois", "-o", out)
    assert code == 4 and "LDA model" in res["message"]
    code, res = run_json("de", "samples", str(multi), "--method", "pois", "--min-count", "2.5", "-o", out)
    assert code == 4 and "--min-count" in res["message"]          # punkst takes whole numbers here
    code, res = run_json("de", "samples", str(multi), "--method", "pois", "-o", out)
    assert code == 0 and res["result"]["model"] == "t12-f3"       # the Dataset's only LDA model

    def remote(*a, **kw):
        raise fitprep.FitPrepError("x: a whole-Sample prep ... Pass --allow-remote-whole to do it, or give ROIs (-r)")
    monkeypatch.setattr(fitprep, "hex_units", remote)
    fake.calls.clear()
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--method", "pois", "-o", out)
    assert code == 4 and "--allow-remote-whole" in res["message"] and "(-r)" not in res["message"]
    assert not [c for c in fake.calls if c[1].startswith("multi-conditional")]


def test_pois_refuses_probability_matrix(multi, fake, run_json):
    for s in ("a", "b", "c"):
        p = multi / f"toy-multi-{s}" / "t12-f3-model.tsv"
        mm = pd.read_csv(p, sep="\t", index_col=0)
        (mm / mm.sum(axis=0)).to_csv(p, sep="\t")
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--method", "pois", "-o",
                         str(multi.parent / "out" / "p"))
    assert code == 4 and "pseudo-counts" in res["message"]


def test_pixel_default_unchanged(multi, monkeypatch, run_json):
    """--method pixel (default) still runs multi-conditional-de-pixel with --min-count 10."""
    seen = []
    monkeypatch.setattr(M, "check_genes_all", lambda ds, **kw: {})
    monkeypatch.setattr(tools, "run", lambda cmd, **kw: seen.append([str(c) for c in cmd]))
    code, res = run_json("--dry-run", "de", "samples", str(multi), "-m", "t12-f3", "--samples", "a,b",
                         "-o", str(multi.parent / "out" / "px"))
    assert code == 0, res
    (cmd,) = seen
    assert cmd[1] == "multi-conditional-de-pixel" and _arg(cmd, "--min-count") == "10"
    assert _arg(cmd, "--grid-size") == "20"
