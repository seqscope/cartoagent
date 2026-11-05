"""Regression tests for the stats polish: `de samples --contrast` (min-gene-total default, tidy outputs) and
`markers --dry-run` with ROIs (prints the punkst de-chisq command)."""

import json
from pathlib import Path

import pytest

from cartoagent import tools
from cartoagent.commands import de as DE
from cartoagent.errors import UserFixableError
from test_cmd_stats import _roi, _tsv, env, multi, single  # noqa: F401  (fixtures)


def _contrast(path, header, rows):
    path.write_text("\t".join(header) + "\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))
    return path


# ---------------------------------------------------------------- contrast-file parsing

def test_read_contrast_file_region_labels(tmp_path):
    p = _contrast(tmp_path / "c.tsv", ["pmtiles", "region", "label", "x_vs_y", "pooled"],
                  [["a.pmtiles", "r1.geojson", "g1", -1, -1], ["b.pmtiles", "r2.geojson", "g2", 1, -1],
                   ["c.pmtiles", "r3.geojson", "", 0, 1]])
    d = DE.read_contrast_file(p)
    assert d["has_region"] and d["labels"] == ["g1", "g2", "2"]          # empty label -> row index, as punkst
    assert d["contrasts"] == {"x_vs_y": (["g1"], ["g2"]), "pooled": (["g1", "g2"], ["2"])}
    assert d["excluded"] == {"x_vs_y": ["2"], "pooled": []}             # 0 rows, for the shared-label warning


def test_read_contrast_file_whitespace_no_region(tmp_path):
    p = tmp_path / "c.tsv"
    p.write_text("pmtiles  B_vs_A\n# a comment\na.pmtiles -1\n\nb.pmtiles\t1\n")
    d = DE.read_contrast_file(p)
    assert not d["has_region"] and d["labels"] == ["0", "1"]
    assert d["contrasts"] == {"B_vs_A": (["0"], ["1"])}


def test_read_contrast_file_errors(tmp_path):
    with pytest.raises(UserFixableError, match="no such file"):
        DE.read_contrast_file(tmp_path / "missing.tsv")
    p = _contrast(tmp_path / "one.tsv", ["pmtiles", "c"], [["a", -1], ["b", 0]])
    with pytest.raises(UserFixableError, match="one \\+1 row"):
        DE.read_contrast_file(p)
    p = _contrast(tmp_path / "bad.tsv", ["pmtiles", "c"], [["a", "x"]])
    with pytest.raises(UserFixableError, match="-1, 0 or 1"):
        DE.read_contrast_file(p)


# ---------------------------------------------------------------- tidy over multi-row groups

def _fake_outputs(prefix, contrast, data):
    """punkst-shaped outputs for one contrast; nobs/sums rows for each Data label in `data`."""
    _tsv(Path(f"{prefix}.{contrast}.tsv"), ["Slice", "Feature", "Beta", "log10p", "Pi0", "Pi1", "TotalCount"],
         [[0, "NPHS1", 1.5, 12.0, 0.01, 0.05, 300], [0, "UMOD", -3.0, 6.0, 0.02, 0.001, 40],
          [1, "PODXL", 0.2, 0.3, 0.1, 0.12, 200]])
    _tsv(Path(f"{prefix}.{contrast}.da.tsv"), ["Slice", "Count0", "Count1", "FC", "Chi2", "log10p"],
         [[0, 500, 900, 1.8, 30, 7], [1, 400, 100, 0.25, 50, 11]])
    _tsv(Path(f"{prefix}.nobs.tsv"), ["Slice", "Data", "nUnits", "TotalCount"],
         [r for d in data for r in ([0, d, 6, 100], [1, d, 4, 50])])
    _tsv(Path(f"{prefix}.sums.tsv"), ["Slice", "Data", "Feature", "TotalCount"],
         [r for d in data for r in ([0, d, "NPHS1", 10], [0, d, "UMOD", 5], [1, d, "PODXL", 7])])


def test_tidy_pixel_sums_group_rows(tmp_path):
    pre = str(tmp_path / "x")
    _fake_outputs(pre, "pooled", ["g1", "g2", "g3"])
    t = DE.tidy_pixel(pre, "g1+g2", "g3", {0: "Podocyte"}, min_units=10, contrast="pooled",
                      data_a=["g1", "g2"], data_b=["g3"])
    r = t.set_index("gene")
    assert r.loc["NPHS1", "count_a"] == 20 and r.loc["NPHS1", "count_b"] == 10
    assert r.loc["NPHS1", "n_units_a"] == 12 and r.loc["NPHS1", "n_units_b"] == 6
    assert r.loc["NPHS1", "factor_count_a"] == 200
    assert r.loc["NPHS1", "direction"] == "g3" and r.loc["UMOD", "direction"] == "g1+g2"
    assert bool(r.loc["NPHS1", "low_n"]) and not bool(t["fdr"].isna().any())
    da = DE.tidy_da(pre, "g1+g2", "g3", {}, min_units=5, contrast="pooled", data_a=["g1", "g2"], data_b=["g3"])
    assert da["n_units_a"].tolist() == [12, 8] and da["low_n"].tolist() == [False, True]


# ---------------------------------------------------------------- de samples --contrast (fake punkst)

@pytest.fixture
def fake_contrast_punkst(monkeypatch):
    seen = []

    def run(cmd, **kw):
        cmd = [str(c) for c in cmd]
        seen.append(cmd)
        if tools.is_dry_run():
            return None
        out = cmd[cmd.index("--out") + 1]
        d = DE.read_contrast_file(cmd[cmd.index("--contrast") + 1])
        for c in d["contrasts"]:
            _fake_outputs(out, c, d["labels"])
        return None

    monkeypatch.setattr(tools, "run", run)
    return seen


def test_de_samples_contrast_file_region_is_tidied(multi, fake_contrast_punkst, run_json):
    cf = _contrast(multi.parent / "c.tsv", ["pmtiles", "region", "label", "B_vs_A"],
                   [["a.pmtiles", "ra.geojson", "ra", -1], ["b.pmtiles", "rb.geojson", "rb", 1]])
    out = multi.parent / "out" / "cf"
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--contrast", str(cf), "-o", str(out),
                         "--min-units", "5")
    assert code == 0, res
    (cmd,) = fake_contrast_punkst
    assert cmd[cmd.index("--min-count-per-feature") + 1] == "30"     # region rows: the ROI default
    r = res["result"]
    assert r["contrast_names"] == ["B_vs_A"]
    c = r["contrasts"]["B_vs_A"]
    assert (c["label_a"], c["label_b"]) == ("ra", "rb") and c["top"][0]["direction"] == "rb"
    tidy = Path(f"{out}.B_vs_A.tidy.tsv")
    assert tidy.exists() and Path(f"{out}.B_vs_A.da.tidy.tsv").exists()
    hdr = tidy.read_text().splitlines()[0].split("\t")
    for col in ("name", "fdr", "low_n", "absent_in", "direction"):
        assert col in hdr
    assert "Podocyte" in tidy.read_text()
    prov = json.loads(Path(f"{out}.de.provenance.json").read_text())
    assert prov["params"]["min_gene_total"] == 30 and prov["inputs"]["groups"]["B_vs_A"] == {"a": ["ra"],
                                                                                            "b": ["rb"]}


def test_de_samples_contrast_file_whole_default_and_override(multi, fake_contrast_punkst, run_json):
    cf = _contrast(multi.parent / "w.tsv", ["pmtiles", "label", "a_vs_b"], [["a.pmtiles", "a", -1],
                                                                           ["b.pmtiles", "b", 1]])
    out = str(multi.parent / "out" / "w")
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--contrast", str(cf), "-o", out)
    assert code == 0, res
    cmd = fake_contrast_punkst[-1]
    assert cmd[cmd.index("--min-count-per-feature") + 1] == "100"     # whole rows: the whole-Sample default
    code, res = run_json("de", "samples", str(multi), "-m", "t12-f3", "--contrast", str(cf), "-o", out,
                         "--min-gene-total", "7")
    assert code == 0, res
    cmd = fake_contrast_punkst[-1]
    assert cmd[cmd.index("--min-count-per-feature") + 1] == "7.0"


def test_de_samples_contrast_dry_run_region_default(multi, fake_contrast_punkst, run_json):
    cf = _contrast(multi.parent / "c.tsv", ["pmtiles", "region", "label", "x"],
                   [["a.pmtiles", "ra.geojson", "ra", -1], ["b.pmtiles", "rb.geojson", "rb", 1]])
    code, res = run_json("--dry-run", "de", "samples", str(multi), "-m", "t12-f3", "--contrast", str(cf),
                         "-o", str(multi.parent / "out" / "dry"))
    assert code == 0 and res["result"]["dry_run"] and res["result"]["contrast_names"] == ["x"]
    cmd = fake_contrast_punkst[-1]
    assert cmd[cmd.index("--min-count-per-feature") + 1] == "30"


def test_de_samples_contrast_help_names_region_default():
    import argparse
    parser = argparse.ArgumentParser()
    DE.register(parser.add_subparsers())
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    samples = sub.choices["de"]._actions[-1].choices["samples"]
    mgt = next(a for a in samples._actions if "--min-gene-total" in a.option_strings)
    assert "--contrast file with a region column" in mgt.help
    ctr = next(a for a in samples._actions if "--contrast" in a.option_strings)
    assert "not tidied" not in ctr.help


# ---------------------------------------------------------------- markers --dry-run with ROIs

def test_markers_dry_run_roi_prints_dechisq(single, run_json, capsys):
    a = _roi(single.parent / "glom.geojson", 10, 10, 30, 30, "glom")
    out = single.parent / "out" / "mk"
    code, res = run_json("--dry-run", "markers", str(single), "-m", "t12-f3", "--roi", str(a), "-l", "t12-f3",
                         "-o", str(out))
    assert code == 0, res
    cmds = res["result"]["commands"]
    assert any("de-chisq" in c and f"{out}.pseudobulk.tsv" in c for c in cmds), cmds
    assert not Path(f"{out}.markers.tsv").exists()


def test_markers_dry_run_compare_and_rest_print_dechisq(single, run_json):
    a = _roi(single.parent / "glom.geojson", 10, 10, 30, 30, "glom")
    b = _roi(single.parent / "tub.geojson", 50, 10, 70, 30, "tub")
    out = single.parent / "out" / "cmp"
    code, res = run_json("--dry-run", "markers", str(single), "-m", "t12-f3", "--compare", "--roi", str(a),
                         "--roi", str(b), "-o", str(out))
    assert code == 0, res
    dc = [c for c in res["result"]["commands"] if "de-chisq" in c]
    assert len(dc) == 1 and f"{out}.glom.pseudobulk.tsv" in dc[0] and f"{out}.tub.pseudobulk.tsv" in dc[0]
    code, res = run_json("--dry-run", "markers", str(single), "-m", "t12-f3", "--rest", "--roi", str(a),
                         "-o", str(out))
    assert code == 0, res
    dc = [c for c in res["result"]["commands"] if "de-chisq" in c]
    assert dc and f"{out}.rest.pseudobulk.tsv" in dc[-1]
