"""Tests for `cartoagent markers` and `cartoagent de` (commands/markers.py, commands/de.py).

Offline: pure tidy/statistics helpers on synthetic punkst outputs; the CLI on synthetic local Catalogs, with
punkst de-chisq run for real when the binary is built and the conditional-DE tool calls replaced by a fake that
writes punkst-shaped outputs. Network tests (marked) run the commands on small boxes of the public bull2024
IgAN kidney Dataset and the IgAN / healthy Multi-sample dataset on CartoStore.
"""

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import tools
from cartoagent.commands import de as DE, markers as MK
from cartoagent.errors import UserFixableError
from test_dataset import _skip_network  # noqa: F401  (autouse fixture: skips network tests offline)

BULL = "xenium-human-kidney-igan-bull2024-20260516"
MULTI = "xenium-human-kidney-igan-healthy-multisample-20260717"
HAVE_PUNKST = tools.find_binary("punkst") is not None


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


def _tsv(path, header, rows):
    path.write_text("\t".join(header) + "\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))
    return path


def _roi(path, x0, y0, x1, y1, name):
    path.write_text(json.dumps({"type": "Feature", "properties": {"title": name}, "geometry": {
        "type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}))
    return path


GENES = [{"gene": g, "count": 100, "bin": 1} for g in ("NPHS1", "UMOD", "PODXL", "LRP2")]


def _sample_catalog(d, id_, with_de=True):
    """A single-Sample Catalog folder: LDA model t12-f3 (decode t12-f3-pixel), a cell model seg, genes_all."""
    d.mkdir(parents=True, exist_ok=True)
    f = {"id": "t12-f3", "model_id": "t12-f3", "decode_id": "t12-f3-pixel"}
    if with_de:
        f["de"] = "t12-f3-bulk-de.tsv"
        _tsv(d / "t12-f3-bulk-de.tsv", ["gene", "factor", "Chi2", "pval", "FoldChange", "gene_total", "log10pval"],
             [["NPHS1", 0, 900, 0, 30, 500, 200], ["PODXL", 0, 400, 0, 12, 300, 90], ["LRP2", 0, 50, 0, 1.2, 80, 12],
              ["UMOD", 1, 800, 0, 25, 900, 180], ["NPHS1", 1, 30, 0, 2.0, 500, 2]])
    _tsv(d / "t12-f3-alias-ai.tsv", ["index", "alias"], [[0, "Podocyte"], [1, "ThickAscendingLimb"]])
    f["alias_ai"] = "t12-f3-alias-ai.tsv"
    seg = {"id": "seg", "decode_id": "seg", "cells_id": "seg", "pmtiles": {"cells": "seg-cells.pmtiles"}}
    f5 = {"id": "t12-f5", "model_id": "t12-f5", "decode_id": "t12-f5-pixel"}   # a second LDA model: no default
    cat = {"id": id_, "assets": {"sge": {"all": "genes_all.pmtiles", "counts": "genes_bin_counts.json"},
                                  "factors": [f, f5, seg]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    (d / "genes_bin_counts.json").write_text(json.dumps(GENES))
    for x in ("genes_all.pmtiles", "seg-cells.pmtiles"):
        (d / x).write_bytes(b"")
    (d / "metainfo.yaml").write_text(yaml.safe_dump({"size": {"xmin": 0, "ymin": 0, "xmax": 100, "ymax": 50}}))
    return d


@pytest.fixture
def single(env):
    return _sample_catalog(env / "single", "toy-single")


@pytest.fixture
def multi(env):
    root = env / "multi"
    root.mkdir()
    (root / "multi-catalog.yaml").write_text(yaml.safe_dump({
        "id": "toy-multi", "analysis_type": "multi-sample",
        "samples": {s: f"toy-multi-{s}/catalog.yaml" for s in ("a", "b")}}))
    for s in ("a", "b"):
        _sample_catalog(root / f"toy-multi-{s}", f"toy-multi-{s}")
    return root


# ---------------------------------------------------------------- markers: pure helpers

def test_read_write_pseudobulk(tmp_path):
    p = tmp_path / "pb.tsv.gz"
    with gzip.open(p, "wt") as fh:
        fh.write("Feature\t-1\t0\t2\nA\t5\t1\t2\nB\t0\t3\t0\n")
    pb = MK.read_pseudobulk(p)
    assert list(pb.columns) == [0, 1, 2] and pb.index.tolist() == ["A", "B"]
    assert pb.loc["A"].tolist() == [1.0, 0.0, 2.0]          # -1 (missing) dropped, gap column 1 filled
    MK.write_pseudobulk(pb, tmp_path / "out.tsv")
    assert (tmp_path / "out.tsv").read_text().splitlines()[0] == "gene\t0\t1\t2"
    _tsv(tmp_path / "bad.tsv", ["gene", "x"], [["A", 1]])
    with pytest.raises(UserFixableError):
        MK.read_pseudobulk(tmp_path / "bad.tsv")


def test_rest_pseudobulk_clamps():
    whole = pd.DataFrame({0: [10.0, 5.0], 1: [2.0, 0.0]}, index=["A", "B"])
    roi = pd.DataFrame({0: [4.0, 6.0], 1: [2.0, 0.0]}, index=["A", "B"])
    rest = MK.rest_pseudobulk(whole, roi)
    assert rest.loc["A", 0] == 6.0 and rest.loc["B", 0] == 0.0   # negative clamped at 0


def test_stems_and_factors():
    assert MK._stems(["g.glom.pseudobulk.tsv", "g.tubule.pseudobulk.tsv.gz"]) == ["glom", "tubule"]
    assert MK._factors("1, 3") == [1, 3] and MK._factors(None) is None
    with pytest.raises(UserFixableError):
        MK._factors("a,b")


def _dechisq(path, rows, pairwise=False):
    hdr = ["gene", "factor", "Chi2", "pval", "FoldChange", "gene_total", "log10pval"]
    return _tsv(path, hdr + (["Count1", "Count2"] if pairwise else []), rows)


def test_tidy_markers_and_rank(tmp_path):
    raw = _dechisq(tmp_path / "d.tsv", [["A", 0, 100, "", 2.0, 50, 20], ["B", 0, 300, "", 8.0, 40, 60],
                                        ["C", 1, 50, "", 3.0, 30, 9]])
    pb = pd.DataFrame({0: [20.0, 30.0, 1.0], 1: [30.0, 10.0, 29.0]}, index=["A", "B", "C"])
    t = MK.tidy_markers(raw, pb, "t12-f3", {0: "Podo"}, top=1)
    assert t["gene"].tolist() == ["B", "C"] and t["name"].tolist() == ["Podo", "1"]
    assert t.loc[0, "count"] == 30.0 and t.loc[0, "frac_in_K"] == pytest.approx(30 / 40)
    fc = MK.tidy_markers(raw, pb, "t12-f3", {}, rank_by="fc", top=0)
    assert fc[fc["K"] == 0]["gene"].tolist() == ["B", "A"]


def test_tidy_compare_direction_absent_low_n(tmp_path):
    raw = _dechisq(tmp_path / "d.tsv", [["A", 0, 90, "", 4.0, 60, 15, 50, 10], ["B", 0, 40, "", 0.2, 50, 8, 5, 45],
                                        ["C", 1, 20, "", 5.0, 12, 4, 12, 0]], pairwise=True)
    pa = pd.DataFrame({0: [50.0, 5.0, 0.0], 1: [0.0, 0.0, 12.0]}, index=["A", "B", "C"])
    pb = pd.DataFrame({0: [10.0, 45.0, 0.0], 1: [0.0, 0.0, 0.0]}, index=["A", "B", "C"])
    t = MK.tidy_compare(raw, pa, pb, "glom", "rest", "t12-f3", {}, top=0, min_factor_total=50)
    d = dict(zip(t["gene"], t["direction"]))
    assert d == {"A": "glom", "B": "rest", "C": "absent:rest"}
    assert dict(zip(t["gene"], t["low_n"])) == {"A": False, "B": False, "C": True}
    assert list(t.columns) == MK.MARKER_COLS + ["frac_in_K"] + MK.COMPARE_COLS


def test_tidy_published_filters():
    de = pd.DataFrame({"gene": ["A", "B", "C"], "factor": [0, 0, 1], "Chi2": [9, 5, 4], "pval": 0,
                       "FoldChange": [3.0, 1.1, 2.0], "gene_total": [10, 10, 10], "log10pval": [10, 9, 2]})
    t = MK.tidy_published(de, "m", {}, min_fc=1.5, max_pval=1e-3)
    assert t["gene"].tolist() == ["A"]                      # B fails FoldChange, C fails p


def test_empty_dechisq_output(tmp_path):
    (tmp_path / "e.tsv").write_text("")
    t = MK.tidy_markers(tmp_path / "e.tsv", None, "m", {})
    assert len(t) == 0 and list(t.columns) == MK.MARKER_COLS + ["frac_in_K"]


# ---------------------------------------------------------------- markers: CLI (offline)

def test_markers_published_default(single, run_json):
    code, res = run_json("markers", str(single), "-m", "t12-f3", "-o", str(single.parent / "out" / "mk"))
    assert code == 0, res
    r = res["result"]
    assert r["mode"] == "published" and r["published_level"] == "model"
    assert [f["K"] for f in r["factors"]] == [0, 1]
    assert r["factors"][0]["name"] == "Podocyte" and r["factors"][0]["genes"] == ["NPHS1", "PODXL"]
    t = pd.read_csv(single.parent / "out" / "mk.markers.tsv", sep="\t")
    assert set(t["gene"]) == {"NPHS1", "PODXL", "UMOD"}       # FoldChange >= 1.5 and p <= 1e-3
    prov = json.loads((single.parent / "out" / "mk.markers.provenance.json").read_text())
    assert prov["params"]["published_level"] == "model" and prov["inputs"]["published_de"].endswith("bulk-de.tsv")


def test_markers_errors(single, run_json):
    out = str(single.parent / "out" / "mk")
    code, res = run_json("markers", str(single), "-o", out)            # two models, no --model
    assert code == 3 and "t12-f3" in res["choices"]
    code, res = run_json("markers", str(single), "-m", "t12-f3", "--published", "sample", "-o", out)
    assert code == 4 and "Multi-sample" in res["message"]
    code, res = run_json("markers", "--compare", str(single / "x.tsv"), "-o", out)
    assert code == 4
    code, res = run_json("markers", "-o", out)
    assert code == 4 and "Dataset is required" in res["message"]


@pytest.mark.skipif(not HAVE_PUNKST, reason="punkst is not built")
def test_markers_pseudobulk_files_with_punkst(tmp_path, env, run_json):
    rng = np.random.default_rng(1)
    genes = [f"G{i}" for i in range(30)]
    a = rng.poisson(50, size=(30, 3)).astype(float)
    a[0, 0] = 2000                                   # G0 marks label 0
    a[1, 2] = 1500                                   # G1 marks label 2
    b = rng.poisson(50, size=(30, 3)).astype(float)
    b[1, 2] = 50                                     # G1 drops in label 2 of B
    for name, m in (("s.A.pseudobulk.tsv", a), ("s.B.pseudobulk.tsv", b)):
        pd.DataFrame(m, index=pd.Index(genes, name="gene"), columns=["0", "1", "2"]).reset_index().to_csv(
            tmp_path / name, sep="\t", index=False)
    code, res = run_json("markers", "--pseudobulk", str(tmp_path / "s.A.pseudobulk.tsv"), "-o", str(tmp_path / "one"))
    assert code == 0, res
    t = pd.read_csv(tmp_path / "one.markers.tsv", sep="\t")
    top = t[t["rank"] == 1].set_index("K")["gene"].to_dict()
    assert top[0] == "G0" and top[2] == "G1"
    code, res = run_json("markers", "--compare", str(tmp_path / "s.A.pseudobulk.tsv"),
                         str(tmp_path / "s.B.pseudobulk.tsv"), "-o", str(tmp_path / "two"))
    assert code == 0, res
    r = res["result"]
    assert (r["label_a"], r["label_b"]) == ("A", "B")
    t = pd.read_csv(tmp_path / "two.markers.tsv", sep="\t")
    g1 = t[(t["gene"] == "G1") & (t["K"] == 2)].iloc[0]
    assert g1["direction"] == "A" and g1["fold_change"] > 1 and g1["count_a"] == 1500


# ---------------------------------------------------------------- de: pure helpers

def test_bh_fdr_matches_reference():
    lp = np.array([5.0, 0.5, np.inf, np.nan, 2.0, 1.0])
    q = DE.bh_fdr(lp)
    p = 10 ** -lp[[0, 1, 2, 4, 5]]
    order = np.argsort(p)
    m = len(p)
    ref = np.empty(m)
    ref[order] = np.minimum.accumulate((p[order] * m / np.arange(1, m + 1))[::-1])[::-1]
    assert np.isnan(q[3]) and q[2] == 0.0
    assert np.allclose(q[[0, 1, 2, 4, 5]], np.minimum(ref, 1.0))


def _fake_pixel_outputs(prefix, a, b):
    """punkst-shaped conditional DE outputs for one contrast a_vs_b (K 0..1, genes NPHS1/UMOD/PODXL)."""
    c = f"{prefix}.{a}_vs_{b}"
    _tsv(Path(f"{c}.tsv"), ["Slice", "Feature", "Beta", "log10p", "Pi0", "Pi1", "TotalCount", "Beta_deconv",
                            "FC_deconv", "log10p_deconv"],
         [[0, "NPHS1", 1.5, 12.0, 0.01, 0.05, 300, 0, 0, -1], [0, "UMOD", -3.0, 6.0, 0.02, 0.001, 40, 0, 0, -1],
          [1, "PODXL", 0.2, 0.3, 0.1, 0.12, 200, 0, 0, -1]])
    _tsv(Path(f"{c}.da.tsv"), ["Slice", "Count0", "Count1", "FC", "Chi2", "log10p"],
         [[0, 500, 900, 1.8, 30, 7], [1, 400, 100, 0.25, 50, 11]])
    _tsv(Path(f"{prefix}.nobs.tsv"), ["Slice", "Data", "nUnits", "TotalCount"],
         [[0, a, 40, 500], [0, b, 30, 900], [1, a, 12, 400], [1, b, 3, 100]])
    _tsv(Path(f"{prefix}.sums.tsv"), ["Slice", "Data", "Feature", "TotalCount"],
         [[0, a, "NPHS1", 50], [0, b, "NPHS1", 250], [0, a, "UMOD", 40], [1, a, "PODXL", 90], [1, b, "PODXL", 110]])


def test_tidy_pixel_and_da(tmp_path):
    pre = str(tmp_path / "x")
    _fake_pixel_outputs(pre, "glom", "tub")
    t = DE.tidy_pixel(pre, "glom", "tub", {0: "Podocyte"}, min_units=10)
    assert list(t.columns[:len(DE.TIDY_COLS)]) == DE.TIDY_COLS
    r = t.set_index("gene")
    assert r.loc["NPHS1", "direction"] == "tub" and r.loc["UMOD", "direction"] == "glom"
    assert r.loc["UMOD", "absent_in"] == "tub" and r.loc["NPHS1", "absent_in"] == ""
    assert r.loc["NPHS1", "count_b"] == 250 and r.loc["NPHS1", "n_units_a"] == 40
    assert bool(r.loc["PODXL", "low_n"]) and not bool(r.loc["NPHS1", "low_n"])
    assert r["beta_deconv"].isna().all()                      # log10p_deconv = -1: not run
    kept, dropped = DE.filter_max_pval(t, 1e-3)
    assert dropped == 1 and "PODXL" not in set(kept["gene"])
    da = DE.tidy_da(pre, "glom", "tub", {0: "Podocyte"}, min_units=10)
    assert da["direction"].tolist() == ["tub", "glom"] and da["low_n"].tolist() == [False, True]
    with pytest.raises(UserFixableError, match="punkst wrote no"):
        DE.tidy_pixel(pre, "a", "b", {})


def test_parse_sample_rois(tmp_path):
    r = _roi(tmp_path / "box.geojson", 0, 0, 10, 10, "box")
    out = DE._parse_sample_rois([f"a={r}"], ["a", "b"])
    assert list(out) == ["a"]
    assert set(DE._parse_sample_rois([str(r)], ["a", "b"])) == {"a", "b"}
    with pytest.raises(UserFixableError):
        DE._parse_sample_rois([f"c={r}"], ["a", "b"])
    with pytest.raises(UserFixableError):
        DE._parse_sample_rois([str(r), f"a={r}"], ["a", "b"])


# ---------------------------------------------------------------- de: CLI with a fake punkst (offline)

@pytest.fixture
def fake_punkst(monkeypatch):
    """Replace tools.run: record the command and write punkst-shaped outputs for its contrasts."""
    seen = []

    def run(cmd, **kw):
        cmd = [str(c) for c in cmd]
        seen.append(cmd)
        out = cmd[cmd.index("--out") + 1]
        if "conditional-de-region-pixel" in cmd:
            pairs = [(cmd[cmd.index("--region-label-neg") + 1], cmd[cmd.index("--region-label-pos") + 1])]
        elif "--labels" in cmd:
            i = cmd.index("--labels")
            labs = []
            for x in cmd[i + 1:]:
                if x.startswith("--"):
                    break
                labs.append(x)
            pairs = [(labs[a], labs[b]) for a in range(len(labs)) for b in range(a + 1, len(labs))]
        else:
            hdr = Path(cmd[cmd.index("--contrast") + 1]).read_text().splitlines()[0].split("\t")
            pairs = [tuple(c.split("_vs_")) for c in hdr[3:]]
        for a, b in pairs:
            _fake_pixel_outputs(out, a, b)
        return None

    monkeypatch.setattr(tools, "run", run)
    return seen


def test_de_region_two_rois(single, fake_punkst, run_json):
    a = _roi(single.parent / "glom.geojson", 10, 10, 30, 30, "glom")
    b = _roi(single.parent / "tub.geojson", 50, 10, 70, 30, "tub")
    out = single.parent / "out" / "reg"
    code, res = run_json("de", "region", str(single), "-m", "t12-f3", "-r", str(a), "-r", str(b), "-o", str(out))
    assert code == 0, res
    (cmd,) = fake_punkst
    assert cmd[1] == "conditional-de-region-pixel" and cmd[cmd.index("--pmtiles") + 1].endswith("genes_all.pmtiles")
    assert cmd[cmd.index("--pmtiles-factor-prefix") + 1] == "t12-f3-pixel" and cmd[cmd.index("--K") + 1] == "3"
    assert cmd[cmd.index("--min-count-per-feature") + 1] == "30" and "--max-pval" not in cmd
    assert Path(cmd[cmd.index("--features") + 1]).read_text().split() == ["LRP2", "NPHS1", "PODXL", "UMOD"]
    r = res["result"]
    c = r["contrasts"]["glom_vs_tub"]
    assert c["rows"] == 3 and c["rows_low_n"] == 1 and c["rows_fdr05_not_low_n"] == 2
    assert c["top"][0]["gene"] == "NPHS1" and c["top"][0]["direction"] == "tub"
    assert c["top"][1]["absent_in"] == "tub"
    assert Path(f"{out}.glom_vs_tub.tidy.tsv").exists() and Path(f"{out}.glom_vs_tub.da.tidy.tsv").exists()
    prov = json.loads(Path(f"{out}.de.provenance.json").read_text())
    assert prov["params"]["direction"] == "beta > 0 means higher in tub"


def test_de_region_whole_sample_reference(single, fake_punkst, run_json):
    a = _roi(single.parent / "glom.geojson", 10, 10, 30, 30, "glom")
    code, res = run_json("de", "region", str(single), "-m", "t12-f3", "-r", str(a), "-o",
                         str(single.parent / "out" / "one"))
    assert code == 0, res                       # a local Catalog needs no --allow-remote-whole
    cmd = fake_punkst[0]
    assert cmd[cmd.index("--region-label-neg") + 1] == "sample"
    from cartoagent import roi as R
    ref = R.load_roi(cmd[cmd.index("--region-neg") + 1])
    assert ref.bounds == pytest.approx((-1.0, -1.0, 101.0, 51.0))   # the Sample bbox, padded 1 µm


def test_de_region_errors(single, fake_punkst, run_json):
    a = _roi(single.parent / "glom.geojson", 10, 10, 30, 30, "glom")
    out = str(single.parent / "out" / "e")
    code, res = run_json("de", "region", str(single), "-m", "t12-f3", "-l", "seg-cell", "-r", str(a), "-o", out)
    assert code == 4 and "pixel-level decode" in res["message"]
    code, res = run_json("de", "region", str(single), "-m", "t12-f3", "-o", out)
    assert code == 4 and "one --roi" in res["message"]
    code, res = run_json("de", "samples", str(single), "-m", "t12-f3", "-o", out)
    assert code == 4 and "single Sample" in res["message"]
    assert not fake_punkst


def test_de_samples_with_rois(multi, fake_punkst, run_json):
    a = _roi(multi.parent / "ra.geojson", 10, 10, 30, 30, "ra")
    b = _roi(multi.parent / "rb.geojson", 50, 10, 70, 30, "rb")
    out = multi.parent / "out" / "ms"
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "-r", f"a={a}", "-r", f"b={b}", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["samples"] == ["a", "b"] and list(r["contrasts"]) == ["a_vs_b"]
    rows = Path(f"{out}.contrast.tsv").read_text().splitlines()
    assert rows[0] == "pmtiles\tregion\tlabel\ta_vs_b"
    assert rows[1].endswith("\ta\t-1") and rows[2].endswith("\tb\t1") and "toy-multi-b" in rows[2]
    cmd = fake_punkst[0]
    assert cmd[1] == "multi-conditional-de-pixel" and "--contrast" in cmd and "--pmtiles-factor-prefix" in cmd


def test_de_samples_whole_and_ambiguity(multi, fake_punkst, run_json):
    out = str(multi.parent / "out" / "w")
    code, res = run_json("de", "samples", str(multi), "-o", out)
    assert code == 3 and "t12-f3" in res["choices"]
    code, res = run_json("de", "datasets", str(multi), "-m", "t12-f3", "--samples", "b,a", "-o", out)
    assert code == 0, res
    cmd = fake_punkst[-1]
    labs = cmd[cmd.index("--labels") + 1:cmd.index("--labels") + 3]
    assert labs == ["b", "a"] and cmd.count("--pmtiles") == 1
    assert res["result"]["contrasts"]["b_vs_a"]["label_b"] == "a"
    assert cmd[cmd.index("--min-count-per-feature") + 1] == "100"
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "-s", "a", "-o", out)
    assert code == 4 and "--samples" in res["message"]


def test_de_dry_run(single, run_json):
    a = _roi(single.parent / "glom.geojson", 10, 10, 30, 30, "glom")
    b = _roi(single.parent / "tub.geojson", 50, 10, 70, 30, "tub")
    code, res = run_json("--dry-run", "de", "region", str(single), "-m", "t12-f3", "-r", str(a), "-r", str(b),
                         "-o", str(single.parent / "out" / "dry"))
    assert code == 0 and res["result"]["dry_run"]
    assert "conditional-de-region-pixel" in res["result"]["commands"][0]
    assert not (single.parent / "out" / "dry.features.txt").exists()


# ---------------------------------------------------------------- real data (network)

@pytest.fixture
def boxes(tmp_path):
    return {"a": _roi(tmp_path / "boxA.geojson", 900, 4000, 1100, 4200, "boxA"),
            "b": _roi(tmp_path / "boxB.geojson", 1100, 4000, 1300, 4200, "boxB"),
            "nd": _roi(tmp_path / "ndbox.geojson", 4000, 1300, 4200, 1500, "ndbox")}


@pytest.mark.network
@pytest.mark.skipif(not HAVE_PUNKST, reason="punkst is not built")
def test_markers_and_de_region_bull2024(env, boxes, run_json):
    out = env / "out"
    code, res = run_json("markers", BULL, "-m", "t12-f48", "-o", str(out / "pub"), "--top", "3")
    assert code == 0, res
    pub = {f["K"]: f["genes"] for f in res["result"]["factors"]}
    code, res = run_json("markers", BULL, "-m", "t12-f48", "-r", str(boxes["a"]), "-o", str(out / "roi"))
    assert code == 0, res
    assert res["result"]["coverage"] > 0.9 and res["result"]["n_rows"] > 50
    roi = {f["K"]: f["genes"] for f in res["result"]["factors"]}
    assert set(pub[2]) & set(roi[2])            # a tubule factor keeps a published marker within the box
    code, res = run_json("de", "region", BULL, "-m", "t12-f48", "-r", str(boxes["a"]), "-r", str(boxes["b"]),
                         "-o", str(out / "de"))
    assert code == 0, res
    c = res["result"]["contrasts"]["boxA_vs_boxB"]
    assert c["rows"] > 50 and c["rows_low_n"] < c["rows"]
    t = pd.read_csv(out / "de.boxA_vs_boxB.tidy.tsv", sep="\t")
    assert ((t["direction"] == "boxB") == (t["beta"] > 0)).all()


@pytest.mark.network
@pytest.mark.skipif(not HAVE_PUNKST, reason="punkst is not built")
def test_de_samples_multisample(env, boxes, run_json):
    out = env / "out" / "ms"
    code, res = run_json("de", "samples", MULTI, "-m", "t12-f48", "--samples", "igan,nondiseased",
                         "-r", f"igan={boxes['a']}", "-r", f"nondiseased={boxes['nd']}", "-o", str(out))
    assert code == 0, res
    c = res["result"]["contrasts"]["igan_vs_nondiseased"]
    assert c["rows"] > 20 and c["label_b"] == "nondiseased"
    nobs = pd.read_csv(f"{out}.nobs.tsv", sep="\t")
    assert set(nobs["Data"]) == {"igan", "nondiseased"}
