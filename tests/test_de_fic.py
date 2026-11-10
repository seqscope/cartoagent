"""`de region|samples`, `fit prep` / hexagon units and `sc mex` on the fic route of a Run directory (docs/adr/0010),
offline: a private copy of the synthetic Run directory (tests/data/run, helpers/run.py) and fake punkst / spatula runs
that record each command and write tool-shaped outputs. A `localdata` test runs both Routes on a real Run directory
(CARTOAGENT_TEST_RUN_DIR) and checks that they agree."""

import gzip
import json
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import dataset as D, fitprep, hexgrid, molecules as M, singlecell as SC, tools
from cartoagent.commands import de as DE, sc as SCM
from cartoagent.errors import UserFixableError

from helpers import run as RUN

GENES = ["NPHS1", "UMOD"]
PITCH = 12.0


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A private copy of the synthetic Run directory: offline, its own cache, no Runbook, not in Lambda."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API",
              "CARTOAGENT_S3_REGION"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    D._read_metainfo.cache_clear()
    yield RUN.copy_run(tmp_path)
    D._read_metainfo.cache_clear()


def _sdir(root):
    return Path(root) / "fic" / "samples" / "rep1"


def _roi(path, x0, y0, x1, y1, name):
    path.write_text(json.dumps({"type": "Feature", "properties": {"title": name}, "geometry": {
        "type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}))
    return path


def _tsv(path, cols, rows):
    Path(path).write_text("\t".join(cols) + "\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))


def _pixel_outputs(prefix, a, b):
    """punkst-shaped conditional DE outputs of one contrast a_vs_b."""
    c = f"{prefix}.{a}_vs_{b}"
    _tsv(f"{c}.tsv", ["Slice", "Feature", "Beta", "log10p", "Pi0", "Pi1", "TotalCount"],
         [[0, "NPHS1", 1.5, 12.0, 0.01, 0.05, 300], [1, "UMOD", -2.0, 6.0, 0.02, 0.001, 40]])
    _tsv(f"{c}.da.tsv", ["Slice", "Count0", "Count1", "FC", "Chi2", "log10p"], [[0, 500, 900, 1.8, 30, 7]])
    _tsv(f"{prefix}.nobs.tsv", ["Slice", "Data", "nUnits", "TotalCount"],
         [[0, a, 40, 500], [0, b, 30, 900], [1, a, 12, 400], [1, b, 13, 100]])
    _tsv(f"{prefix}.sums.tsv", ["Slice", "Data", "Feature", "TotalCount"],
         [[0, a, "NPHS1", 50], [0, b, "NPHS1", 250], [1, a, "UMOD", 40], [1, b, "UMOD", 4]])


@pytest.fixture
def fake_punkst(monkeypatch):
    seen = []

    def fake(cmd, **kw):
        cmd = [str(c) for c in cmd]
        seen.append(cmd)
        out = cmd[cmd.index("--out") + 1]
        if "conditional-de-region-pixel" in cmd:
            _pixel_outputs(out, cmd[cmd.index("--region-label-neg") + 1], cmd[cmd.index("--region-label-pos") + 1])
        return None

    monkeypatch.setattr(tools, "run", fake)
    return seen


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


# ---------------------------------------------------------------- de: inputs

def test_pts_columns_from_header_or_layout(tmp_path):
    (tmp_path / "a.tsv").write_text("#X\tY\tgene\tcount\tcell_id\n1\t2\tA\t1\tc\n")
    assert DE.pts_columns(tmp_path / "a") == ["--icol-x", 0, "--icol-y", 1, "--icol-feature", 2, "--icol-val", 3]
    (tmp_path / "b.tsv").write_text("cell_id\tgene\tx\ty\tcounts\n")
    assert DE.pts_columns(tmp_path / "b") == ["--icol-x", 2, "--icol-y", 3, "--icol-feature", 1, "--icol-val", 4]
    (tmp_path / "c.tsv").write_text("1.0\t2.0\tNPHS1\t1\n")          # no header: FICTURE2's tiled layout
    assert DE.pts_columns(tmp_path / "c")[1::2] == [0, 1, 2, 3]
    (tmp_path / "d.tsv").write_text("x\ty\tname\n")
    with pytest.raises(UserFixableError, match="gene"):
        DE.pts_columns(tmp_path / "d")


def test_de_region_fic_single_molecule(run, fake_punkst, run_json):
    """auto takes the run's decode .bin: --anno <prefix> --binary, the Catalog's genes and K; no --pmtiles, no
    --pts for a single-molecule decode; provenance records the route and the run files read."""
    r = _roi(run.parent / "glom.geojson", 0, 0, 30, 30, "glom")
    out = run.parent / "out" / "reg"
    code, res = run_json("de", "region", str(run), "-m", "t12-f3", "-r", str(r), "-o", str(out))
    assert code == 0, res
    (cmd,) = fake_punkst
    assert cmd[1] == "conditional-de-region-pixel" and "--pmtiles" not in cmd and "--pts" not in cmd
    assert _arg(cmd, "--anno").endswith("fic/samples/rep1/rep1.t12_f3_pixel") and "--binary" in cmd
    assert _arg(cmd, "--K") == "3" and Path(_arg(cmd, "--features")).read_text().split() == GENES
    assert _arg(cmd, "--region-label-neg") == "sample"
    r0 = res["result"]
    assert r0["route"] == "fic" and r0["contrasts"]["sample_vs_glom"]["rows"] == 2
    prov = json.loads(Path(f"{out}.de.provenance.json").read_text())
    rec = prov["inputs"]["dataset"]
    assert rec["route"] == "fic" and rec["input_kind"] == "local-run" and prov["params"]["route"] == "fic"
    assert "fic/samples/rep1/rep1.t12_f3_pixel" in rec["fic_files"]
    assert "fic/samples/rep1/rep1.t12_f3_pixel.bin" in rec["fingerprint"]


def test_de_region_pixel_mode_decode_reads_tiled(run, fake_punkst, run_json):
    """A pixel-grid decode (a further decode Layer of the run) has no per-molecule records: --pts <s>.tiled with
    its columns. It exists only locally, so --source pmtiles exits 4."""
    a = _roi(run.parent / "a.geojson", 0, 0, 30, 30, "a")
    b = _roi(run.parent / "b.geojson", 40, 0, 70, 30, "b")
    out = run.parent / "out" / "px"
    code, res = run_json("de", "region", str(run), "-l", "t12-f3-res1", "-r", str(a), "-r", str(b), "-o", str(out))
    assert code == 0, res
    (cmd,) = fake_punkst
    assert _arg(cmd, "--anno").endswith("rep1.t12_f3_res1") and _arg(cmd, "--pts").endswith("rep1.tiled")
    assert [_arg(cmd, f"--icol-{k}") for k in ("x", "y", "feature", "val")] == ["0", "1", "2", "3"]
    assert "fic/samples/rep1/rep1.tiled" in json.loads(Path(f"{out}.de.provenance.json").read_text())[
        "inputs"]["dataset"]["fic_files"]
    code, res = run_json("de", "region", str(run), "-l", "t12-f3-res1", "-r", str(a), "-r", str(b), "--source",
                         "pmtiles", "-o", str(out))
    assert code == 4 and "only in the local FICTURE2 output" in res["message"]


def test_de_region_pmtiles_route_and_lambda(run, fake_punkst, run_json, monkeypatch):
    """--source pmtiles reproduces the Catalog route; in Lambda auto falls back to it and --source fic exits 4."""
    monkeypatch.setattr(M, "check_genes_all", lambda *a, **k: None)
    a = _roi(run.parent / "a.geojson", 0, 0, 30, 30, "a")
    b = _roi(run.parent / "b.geojson", 40, 0, 70, 30, "b")
    out = run.parent / "out" / "p"
    code, res = run_json("de", "region", str(run), "-m", "t12-f3", "-r", str(a), "-r", str(b), "--source",
                         "pmtiles", "-o", str(out))
    assert code == 0, res
    assert _arg(fake_punkst[-1], "--pmtiles").endswith("genes_all.pmtiles") and "--anno" not in fake_punkst[-1]
    prov = json.loads(Path(f"{out}.de.provenance.json").read_text())
    assert prov["inputs"]["dataset"]["route"] == "pmtiles" and prov["inputs"]["dataset"]["fic_files"] == []
    monkeypatch.setenv("CARTOAGENT_LAMBDA", "1")
    code, res = run_json("de", "region", str(run), "-m", "t12-f3", "-r", str(a), "-r", str(b), "-o", str(out))
    assert code == 0 and res["result"]["route"] == "pmtiles"
    code, res = run_json("de", "region", str(run), "-m", "t12-f3", "-r", str(a), "-r", str(b), "--source", "fic",
                         "-o", str(out))
    assert code == 4 and "Lambda" in res["message"]


def test_de_region_k_mismatch_exits_4(run, monkeypatch):
    ds = D.open_dataset(str(run))
    ly = DE.decode_layer(ds, "t12-f3")
    monkeypatch.setattr(type(ly), "n_labels", property(lambda self: 5))
    with pytest.raises(UserFixableError, match="K = 3"):
        DE.pixel_input(ds, ly, "fic", "f.txt")


def test_choose_route_never_mixes(run, monkeypatch):
    ds = D.open_dataset(str(run))
    ly = DE.decode_layer(ds, "t12-f3")
    assert DE.choose_route([ds, ds], [ly, ly], "auto") == "fic"
    calls = iter(["fic", "pmtiles", "pmtiles", "pmtiles"])
    monkeypatch.setattr(M, "choose_source", lambda d, lays, s: next(calls))
    assert DE.choose_route([ds, ds], [ly, ly], "auto") == "pmtiles"


def test_contrast_file_kinds(tmp_path, run, fake_punkst, run_json):
    """A ready contrast file sets the inputs: anno rows -> --binary with K and features; mixed rows and a --source
    that contradicts the file exit 4."""
    pre = _sdir(run) / "rep1.t12_f3_pixel"
    r = _roi(tmp_path / "r.geojson", 0, 0, 30, 30, "r")
    cf = tmp_path / "c.tsv"     # a region column: tab-separated, so an empty pts cell is kept (punkst's rule)
    _tsv(cf, ["anno", "pts", "region", "label", "a_vs_b"], [[pre, "", r, "a", -1], [pre, "", r, "b", 1]])
    d = DE.read_contrast_file(cf)
    assert d["inputs"] == ["anno", "anno"] and d["contrasts"]["a_vs_b"] == (["a"], ["b"])
    mixed = tmp_path / "m.tsv"
    _tsv(mixed, ["pmtiles", "anno", "pts", "region", "label", "a_vs_b"], [["x.pmtiles", "", "", r, "a", -1],
                                                                         ["", pre, "", r, "b", 1]])
    assert DE.read_contrast_file(mixed)["inputs"] == ["pmtiles", "anno"]
    out = tmp_path / "o"
    code, res = run_json("de", "samples", str(run), "--samples", "rep1", "--contrast", str(mixed), "-o", str(out))
    assert code == 4 and "mix" in res["message"]
    code, res = run_json("de", "samples", str(run), "--samples", "rep1", "--contrast", str(cf), "--source", "pmtiles",
                         "-o", str(out))
    assert code == 4 and "contrast file sets the inputs" in res["message"]


# ---------------------------------------------------------------- fit prep / hexagon units

def _lattice(n=4, pitch=PITCH):
    xs, ys = [], []
    for r in range(n):
        for c in range(n):
            xs.append(c * pitch + (r % 2) * pitch / 2 + 3.0)
            ys.append(r * pitch * math.sqrt(3) / 2 + 3.0)
    return np.array(xs), np.array(ys)


def write_fic_hex(root, K=3, stats=False, shift=0.0, seed=0):
    """A realistic <s>.hex_12.txt/.json (hexgrid.write_hex), <s>.t12_f3.results.tsv.gz (x y topK topP 0..K-1 in
    hex.txt order) in the run copy; returns (x, y, counts, theta, keys) in file order."""
    rng = np.random.default_rng(seed)
    x, y = _lattice()
    counts = rng.integers(0, 6, size=(len(x), len(GENES)))
    counts[:, 0] += 1
    keys = hexgrid.random_keys(len(x), 7)
    sd = _sdir(root)
    order = hexgrid.write_hex(sd / "rep1.hex_12.txt", x, y, counts, GENES, PITCH, keys=keys, sort_keys=True)
    if not stats:
        (sd / "rep1.hex_12.feature.stats.tsv").unlink()
    theta = rng.dirichlet(np.ones(K), size=len(x))
    x, y, counts, theta, keys = x[order], y[order], counts[order], theta[order], keys[order]
    with gzip.open(sd / "rep1.t12_f3.results.tsv.gz", "wt") as fh:
        fh.write("x\ty\ttopK\ttopP\t" + "\t".join(map(str, range(K))) + "\n")
        for a, b, t in zip(x + shift, y, theta):
            fh.write(f"{a:.4f}\t{b:.4f}\t{int(t.argmax())}\t{t.max():.5f}\t" + "\t".join(f"{v:.4f}" for v in t)
                     + "\n")
    return x, y, counts, theta, keys


def test_units_route_and_hex_units(run):
    write_fic_hex(run)
    ds = D.open_dataset(str(run))
    assert fitprep.units_route([ds], "t12-f3", 12, "auto") == "fic"
    assert fitprep.units_route([ds], "t12-f3", 12, "pmtiles") == "pmtiles"
    assert fitprep.units_route([ds], "t12-f3", 10, "auto") == "pmtiles"      # width differs: never the run's units
    with pytest.raises(UserFixableError, match="hex_10.*rep1.hex_12"):
        fitprep.units_route([ds], "t12-f3", 10, "fic")
    u = fitprep.hex_units(ds, None, 12, model="t12-f3")
    assert u["route"] == "fic" and u["source_route"] == "fic" and u["txt"] == str(_sdir(run) / "rep1.hex_12.txt")
    assert u["features"] is None and "fic/samples/rep1/rep1.hex_12.txt" in ds.provenance_record("fic")["fic_files"]
    mm, src = fitprep.fic_model_matrix(ds, "t12-f3")
    assert list(mm.columns) == [0, 1, 2] and mm.loc["UMOD", 1] == 9 and src.name == "t12_f3.model.tsv"


def test_write_prep_fic_whole_and_roi(run, tmp_path):
    """The run's units, theta and model make the prep: hex files copied, results in hex.txt order, model rewritten
    to `Feature 0..K-1`; ROIs keep the hexagons whose centre is inside."""
    x, y, counts, theta, keys = write_fic_hex(run)
    ds = D.open_dataset(str(run))
    out = tmp_path / "prep"
    res = fitprep.write_prep(ds, "t12-f3", out)
    assert res["route"] == "fic" and res["source_route"] == "fic" and res["n_hexagons"] == len(x)
    assert res["molecules"] == int(counts.sum()) and res["model_file"] == "rewritten"
    assert (out / "hex.txt").read_text() == (_sdir(run) / "rep1.hex_12.txt").read_text()
    h = hexgrid.read_hex(out / "hex.txt")
    assert h.features == GENES and (h.counts.toarray() == counts).all()
    stats = hexgrid.read_features(out / "hex.feature.stats.tsv")
    assert stats == GENES
    rr = hexgrid.read_results(out / "t12-f3.results.tsv")
    assert list(rr.keys) == list(keys) and np.allclose(rr.theta, theta, atol=1e-4)
    genes, beta = hexgrid.read_model(out / "t12-f3.model.tsv")
    assert genes == GENES and beta.tolist() == [[5, 1, 0], [0, 9, 1]]
    assert (out / "t12-f3.model.tsv").read_text().startswith("Feature\t0\t1\t2\n")
    rec = res["dataset_record"]
    assert rec["route"] == "fic" and "fic/t12_f3.model.tsv" in rec["fic_files"]
    assert "fic/samples/rep1/rep1.t12_f3.results.tsv.gz" in rec["fic_files"]
    # ROIs: the hexagons whose centre lies inside, in run order
    roi = _roi(tmp_path / "r.geojson", 0, 0, 25, 25, "r")
    res = fitprep.write_prep(ds, "t12-f3", tmp_path / "prep_roi", rois=[str(roi)])
    inside = (x >= 0) & (x <= 25) & (y >= 0) & (y <= 25)
    assert res["n_hexagons"] == int(inside.sum()) and res["outside_roi"] == int((~inside).sum())
    rr = hexgrid.read_results(tmp_path / "prep_roi" / "t12-f3.results.tsv")
    assert list(rr.keys) == list(keys[inside])


def test_write_prep_fic_refuses_misaligned_results(run, tmp_path):
    write_fic_hex(run, shift=3.0)
    ds = D.open_dataset(str(run))
    with pytest.raises(UserFixableError, match="same order"):
        fitprep.write_prep(ds, "t12-f3", tmp_path / "prep")


def test_write_prep_fic_copies_run_feature_stats(run, tmp_path):
    write_fic_hex(run, stats=True)
    ds = D.open_dataset(str(run))
    fitprep.write_prep(ds, "t12-f3", tmp_path / "prep", units_only=True)
    assert ((tmp_path / "prep" / "hex.feature.stats.tsv").read_text()
            == (_sdir(run) / "rep1.hex_12.feature.stats.tsv").read_text())
    assert not (tmp_path / "prep" / "t12-f3.results.tsv").exists()


def test_write_prep_pmtiles_reads_hexagon_pmtiles(run, tmp_path, monkeypatch):
    """--source pmtiles on a Run directory: the hexagon centres and theta come from the hexagon PMTiles, never from
    the run's results.tsv.gz (review finding: load_hexes defaulted to auto)."""
    write_fic_hex(run)
    ds = D.open_dataset(str(run))
    seen = []

    class Stop(Exception):
        pass

    def fake_load_hexes(*a, **kw):
        seen.append(kw.get("source"))
        raise Stop

    monkeypatch.setattr(M, "load_hexes", fake_load_hexes)
    with pytest.raises(Stop):
        fitprep.write_prep(ds, "t12-f3", tmp_path / "prep", source="pmtiles")
    assert seen == ["pmtiles"]


# ---------------------------------------------------------------- sc mex: the sptsv route

CELLS = {"c2": {"NPHS1": 6, "UMOD": 1}, "c1": {"NPHS1": 4, "UMOD": 3}, "c3": {"UMOD": 2}}


def _sptsv_sidecars(root, cells=CELLS, bad_cell=None):
    sd = _sdir(root)
    rows = [[c, 1.5 * i, 2.5 * i, len(g), sum(g.values()) + (1 if c == bad_cell else 0)]
            for i, (c, g) in enumerate(cells.items())]
    _tsv(sd / "rep1.seg.sptsv.cell.metadata.tsv", ["cell_id", "X", "Y", "genes", "counts"], rows)
    tot = {}
    for g in cells.values():
        for k, v in g.items():
            tot[k] = tot.get(k, 0) + v
    (sd / "rep1.seg.sptsv.feature.counts.tsv").write_text("".join(f"{k}\t{v}\n" for k, v in tot.items()))
    with gzip.open(sd / "rep1.seg.leiden.tsv.gz", "wt") as fh:
        fh.write("cell_id\ttopK\nc1\t0\nc2\t1\nc9\t1\n")


@pytest.fixture
def fake_spatula(monkeypatch):
    """tools.run for `spatula sptsv2mex`: writes CELLS (unsorted barcodes, genes UMOD, NPHS1) as a MEX."""
    seen = []

    def fake(cmd, **kw):
        cmd = [str(c) for c in cmd]
        seen.append(cmd)
        assert cmd[:2] == ["spatula", "sptsv2mex"]
        d = Path(_arg(cmd, "--out-dir"))
        genes = ["UMOD", "NPHS1"]
        bcs = list(CELLS)
        X = np.array([[CELLS[c].get(g, 0) for g in genes] for c in bcs])
        SC.write_mex(d, X, bcs, genes)
        return None

    monkeypatch.setattr(tools, "run", fake)
    return seen


def test_sc_mex_sptsv_route(run, fake_spatula, run_json, tmp_path):
    _sptsv_sidecars(run)
    out = tmp_path / "mex"
    code, res = run_json("sc", "mex", str(run), "--whole", "--min-tx", "3", "-o", str(out))
    assert code == 0, res
    (cmd,) = fake_spatula
    assert _arg(cmd, "--tsv").endswith("fic/samples/rep1/rep1.seg.sptsv.tsv")
    assert _arg(cmd, "--json").endswith("rep1.seg.sptsv.json")
    s = res["result"]["samples"][0]
    assert s["route"] == "fic" and s["n_cells"] == 2 and s["cells_below_min_tx"] == 1 and s["counts"] == 14
    d = Path(s["dir"])
    X, bc, genes = SC.read_mex(d)
    assert bc == ["c1", "c2"] and genes == ["NPHS1", "UMOD"] and X.toarray().tolist() == [[4, 3], [6, 1]]
    cells = SC.read_cells(d)
    assert cells["label"].tolist() == [0, 1] and cells["x"].tolist() == [1.5, 0.0]
    assert not (d / ".sptsv2mex").exists()
    prov = json.loads((d / SC.PROVENANCE).read_text())
    assert prov["params"]["route"] == "fic" and prov["params"]["settings"]["route"] == "fic"
    assert prov["inputs"]["dataset"]["route"] == "fic"
    assert "fic/samples/rep1/rep1.seg.sptsv" in prov["inputs"]["dataset"]["fic_files"]
    assert prov["notes"]["cluster_file"] == {"cells": 3, "not_in_matrix": 1}
    assert prov["notes"]["verify"]["gene_sums_max_abs_diff"] == 0
    # no pixel2sptsv command in the run's Makefiles: the filter is unknown, and the output says so
    f = prov["notes"]["sptsv_filter"]
    assert f["known"] is False and f["cells_in_table"] == 3 and "filter unknown" in f["note"]
    assert "--source pmtiles builds the table from every cell" in f["note"]
    assert list(res["result"]["per_cell_table_filter"].values()) == [f["note"]]
    # a second run with the same settings skips; --source pmtiles asks for another MEX
    code, res = run_json("sc", "mex", str(run), "--whole", "--min-tx", "3", "-o", str(out))
    assert code == 0 and res["result"]["samples"][0]["status"] == "skipped (exists)"
    code, res = run_json("sc", "mex", str(run), "--whole", "--min-tx", "3", "--source", "pmtiles", "-o", str(out))
    assert code == 4 and "other settings" in res["message"]


MK_LINE = ("\tspatula pixel2sptsv --min-cell-count 50 --pixel {pre}/samples/rep1/rep1.tiled.tsv --no-header "
           "--idx-col-id 5 --ignore-ids UNASSIGNED,NA,0,-1 --out {pre}/samples/rep1/rep1.seg.sptsv "
           "--min-feature-count 20  --exclude-feature-regex '^(Unassigned|Neg|BLANK).*'\n")


def test_sc_mex_sptsv_filter_from_the_makefile(run, fake_spatula, run_json, tmp_path):
    """The filter values come from the run's own Makefile (the pixel2sptsv command writing this Sample's sptsv),
    never from code defaults; a command for another Sample does not count; absent options are spatula's default."""
    _sptsv_sidecars(run)
    pre = "cartostore/2026_05/toy-collection/toy-run/fic"
    (run / "fic" / "run_ficture2_multi_cells.seg.mk").write_text(
        "all: x\n" + MK_LINE.format(pre=pre).replace("rep1.seg.sptsv ", "rep2.seg.sptsv ")
        + MK_LINE.format(pre=pre))
    fs = D.open_dataset(str(run)).fic
    flt = fs.sptsv_filter("seg")
    assert flt["min_cell_count"] == 50 and flt["min_feature_count"] == 20 and flt["defaulted"] == []
    assert flt["ignore_ids"] == "UNASSIGNED,NA,0,-1" and flt["exclude_feature_regex"] == "^(Unassigned|Neg|BLANK).*"
    code, res = run_json("sc", "mex", str(run), "--whole", "-o", str(tmp_path / "mex"))
    assert code == 0, res
    d = Path(res["result"]["samples"][0]["dir"])
    f = json.loads((d / SC.PROVENANCE).read_text())["notes"]["sptsv_filter"]
    assert f["known"] and f["min_cell_count"] == 50 and f["min_feature_count"] == 20
    assert f["makefile"] == "fic/run_ficture2_multi_cells.seg.mk"
    assert "fewer than 20 counts in cells" in f["note"] and "fewer than 50 counts" in f["note"]
    assert "fic/run_ficture2_multi_cells.seg.mk" in json.loads((d / SC.PROVENANCE).read_text())[
        "inputs"]["dataset"]["fic_files"]
    (run / "fic" / "run_ficture2_multi_cells.seg.mk").write_text(
        "\tspatula pixel2sptsv --out x/rep1.seg.sptsv --min-cell-count 7\n")
    flt = D.open_dataset(str(run)).fic.sptsv_filter("seg")
    assert flt["min_cell_count"] == 7 and flt["min_feature_count"] == 1 and flt["defaulted"] == [
        "min_feature_count", "ignore_ids"]
    assert flt["ignore_ids"] == "UNASSIGNED,-1,0,NA" and flt["ignore_ids_used"]   # spatula's own default
    assert "spatula's default" in SCM.sptsv_filter_text(flt, {"cells": 3, "genes": 2, "cells_all": 5,
                                                               "genes_all": 4})
    assert "3 of the 5 cells with molecules and 2 of the 4 genes" in SCM.sptsv_filter_text(
        flt, {"cells": 3, "genes": 2, "cells_all": 5, "genes_all": 4})


def test_sptsv_filter_reads_every_pixel2sptsv_filter(run):
    """Gene lists, regular expressions, substrings and cell id lists are part of the stated filter; an id list
    replaces --ignore-ids in spatula, which the filter records."""
    _sptsv_sidecars(run)
    (run / "fic" / "cells.mk").write_text(
        "\tspatula pixel2sptsv --out x/rep1.seg.sptsv --min-cell-count 50 --exclude-feature-list ctrl.txt "
        "--include-feature-substr AB --exclude-id-list bad_cells.txt\n")
    flt = D.open_dataset(str(run)).fic.sptsv_filter("seg")
    assert flt["exclude_feature_list"] == "ctrl.txt" and flt["include_feature_substr"] == "AB"
    assert flt["exclude_id_list"] == "bad_cells.txt" and flt["ignore_ids_used"] is False
    text = SCM.sptsv_filter_text(flt, {"cells": 3, "genes": 2, "cells_all": None, "genes_all": None})
    assert "the genes listed in ctrl.txt were not counted" in text
    assert "only genes whose name contains AB were counted" in text
    assert "the cells listed in bad_cells.txt were left out" in text


def test_sc_mex_sptsv_molecule_counts_from_the_run(run, fake_spatula, run_json, tmp_path):
    """molecules_in_cell / molecules_not_in_cell on the fic route are counted in the run's molecules (cell id or
    not), as on the molecule route: counts in cells the per-cell table left out are still in cells."""
    _sptsv_sidecars(run)
    sd = _sdir(run)
    (sd / "rep1.tiled.tsv").write_text(
        "#X\tY\tgene\tcount\tcell_id\n"
        "1\t2\tNPHS1\t10\tc1\n2\t2\tUMOD\t5\tc2\n3\t2\tUMOD\t3\tc3\n4\t2\tUMOD\t7\tc4\n"
        "5\t2\tNPHS1\t2\tUNASSIGNED\n6\t2\tUMOD\t1\t-1\n")
    code, res = run_json("sc", "mex", str(run), "--whole", "--min-tx", "3", "-o", str(tmp_path / "mex"))
    assert code == 0, res
    s = res["result"]["samples"][0]
    assert s["molecules_in_cell"] == 25 and s["molecules_not_in_cell"] == 3   # c4 is not in the table, still in a cell
    prov = json.loads((Path(s["dir"]) / SC.PROVENANCE).read_text())
    mol = prov["notes"]["molecules"]
    assert mol["in_cell"] == 25 and mol["in_cells_left_out_of_table"] == 25 - 16   # the table holds 16
    assert prov["notes"]["sptsv_filter"]["cells_with_molecules"] == 4   # c1..c4 (spatula's ignore ids left out)


def test_sc_mex_sptsv_rerun_states_the_filter(run, fake_spatula, run_json, tmp_path):
    """A rerun that keeps the existing MEX states the per-cell table's filter again (result, warning, provenance)."""
    _sptsv_sidecars(run)
    (run / "fic" / "cells.mk").write_text(MK_LINE.format(pre="x"))
    out = tmp_path / "mex"
    code, first = run_json("sc", "mex", str(run), "--whole", "-o", str(out))
    assert code == 0, first
    note = list(first["result"]["per_cell_table_filter"].values())[0]
    assert "fewer than 50 counts" in note
    code, again = run_json("sc", "mex", str(run), "--whole", "-o", str(out))
    assert code == 0 and again["result"]["samples"][0]["status"] == "skipped (exists)"
    assert list(again["result"]["per_cell_table_filter"].values()) == [note]
    assert any("fewer than 50 counts" in w for w in again["warnings"])
    top = json.loads((out / "sc_mex.provenance.json").read_text())
    assert list(top["notes"]["per_cell_table_filter"].values()) == [note]


def test_sc_mex_sptsv_mismatch_exits_5(run, fake_spatula, run_json, tmp_path):
    _sptsv_sidecars(run, bad_cell="c1")
    code, res = run_json("sc", "mex", str(run), "--whole", "-o", str(tmp_path / "mex"))
    assert code == 5 and "cell.metadata" in res["message"]


def test_sc_mex_route_choice(run):
    from argparse import Namespace
    ds = D.open_dataset(str(run))
    a = Namespace(whole=True, bin_um=None, zoom=None, cell_model=None, source="auto")
    assert SCM.mex_route(ds, a, []) == "fic"
    for change, why in ((dict(whole=False), "whole Samples only"), (dict(bin_um=8.0), "bin-um"),
                        (dict(zoom=12), "zoom")):
        b = Namespace(**{**vars(a), **change})
        assert SCM.mex_route(ds, b, []) == "pmtiles"
        with pytest.raises(UserFixableError, match=why):
            SCM.mex_route(ds, Namespace(**{**vars(b), "source": "fic"}), [])
    assert SCM.mex_route(ds, a, ["layer"]) == "pmtiles"
    assert SCM.mex_route(ds, Namespace(**{**vars(a), "source": "pmtiles"}), []) == "pmtiles"


# ---------------------------------------------------------------- real Run directory (CARTOAGENT_TEST_RUN_DIR)

@pytest.mark.localdata
def test_de_region_routes_agree_on_a_run_directory(tmp_path, monkeypatch):
    """de region (whole Sample vs a 300 µm box) on both Routes of a real Run directory. On the rows with enough units
    in both groups (not low_n): |d beta| <= 0.15 (99 % <= 0.03), -log10 p within 15 % where p < 0.05 (99 % within
    5 %), and the fdr < 0.05 calls differ by at most 2 %. Measured on Xenium bull2024 rep1, t12-f48: box |d beta| max
    0.080 (p99 0.0096), log10p relative max 8.4 % (p99 1.6 %), 665 of 666 calls shared; glomerulus ROI |d beta| max
    0.031, the same 84 calls; the 20260516 run of the same data: box |d beta| max 0.106. The PMTiles' 0.02 µm
    coordinate grid moves molecules between 20 µm units (and across the ROI edge); a low_n row can move more (up to
    0.28 seen), since one molecule weighs more there."""
    from cartoagent import cli
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    root = os.environ["CARTOAGENT_TEST_RUN_DIR"]
    ds = D.open_dataset(root)
    lda = [m["id"] for m in ds.models() if m["kind"] == "lda" and not m.get("local_only")]
    x0, y0, x1, y1 = ds.bbox()
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    roi = _roi(tmp_path / "box.geojson", cx - 150, cy - 150, cx + 150, cy + 150, "box")
    tabs = {}
    for src in ("fic", "pmtiles"):
        out = tmp_path / src
        with pytest.raises(SystemExit) as e:
            cli.main(["de", "region", root, "-m", lda[-1], "-r", str(roi), "--source", src, "-o", str(out)])
        assert e.value.code == 0
        tabs[src] = pd.read_csv(f"{out}.sample_vs_box.tidy.tsv", sep="\t")
    j = tabs["fic"].merge(tabs["pmtiles"], on=["K", "gene"], suffixes=("_f", "_p"))
    assert len(j) >= 0.98 * max(len(tabs["fic"]), len(tabs["pmtiles"]))
    ok = j[~j["low_n_f"].astype(bool) & ~j["low_n_p"].astype(bool)]
    db = (ok["beta_f"] - ok["beta_p"]).abs()
    assert len(ok) and db.max() <= 0.15 and db.quantile(0.99) <= 0.03
    s = ok[np.isfinite(ok["log10p_p"]) & (ok["log10p_p"] > 1.3)]
    rel = (s["log10p_f"] - s["log10p_p"]).abs() / s["log10p_p"]
    assert rel.max() <= 0.15 and rel.quantile(0.99) <= 0.05
    cf = set(map(tuple, j.loc[(j["fdr_f"] < 0.05) & ~j["low_n_f"].astype(bool), ["K", "gene"]].values))
    cp = set(map(tuple, j.loc[(j["fdr_p"] < 0.05) & ~j["low_n_p"].astype(bool), ["K", "gene"]].values))
    assert len(cf ^ cp) <= 0.02 * max(len(cf | cp), 1)


@pytest.mark.localdata
def test_sc_mex_routes_agree_on_a_run_directory(tmp_path, monkeypatch):
    """sc mex --whole on both Routes of a real Run directory: every cell of the sptsv has the same counts per gene on
    the molecule route, the same label where both have one and x, y within 0.05 µm; the sptsv lacks only cells the
    molecule route holds (cartloader's pixel2sptsv cell filter). Measured on Xenium bull2024 rep1 (xeniumranger):
    25,176 sptsv cells identical over 376 genes; 5,606 cells with 5-50 counts and the gene LY6D only on pmtiles;
    x, y within 0.006 µm. About 35 s."""
    from cartoagent import cli
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    root = os.environ["CARTOAGENT_TEST_RUN_DIR"]
    ds = D.open_dataset(root)
    cm = ds.cell_models[0]
    mex = {}
    for src in ("fic", "pmtiles"):
        with pytest.raises(SystemExit) as e:
            cli.main(["sc", "mex", root, "--whole", "--cell-model", cm, "--source", src, "-o", str(tmp_path / src)])
        assert e.value.code == 0
        d = tmp_path / src / M.safe_name(ds.sample)
        mex[src] = (*SC.read_mex(d), SC.read_cells(d).set_index("barcode"))
    Xf, bf, gf, cf = mex["fic"]
    Xp, bp, gp, cp = mex["pmtiles"]
    assert set(bf) <= set(bp) and set(gf) <= set(gp)
    ip, jp = {b: i for i, b in enumerate(bp)}, {g: i for i, g in enumerate(gp)}
    sub = Xp[[ip[b] for b in bf]][:, [jp[g] for g in gf]]
    assert (sub != Xf).nnz == 0
    j = cf.join(cp, how="inner", rsuffix="_p")
    both = j["label"].notna() & j["label_p"].notna()
    assert (j.loc[both, "label"] == j.loc[both, "label_p"]).all()
    assert (j["x"] - j["x_p"]).abs().max() <= 0.05 and (j["y"] - j["y_p"]).abs().max() <= 0.05
    # the stated sizes are the real ones: the table's cells and genes, every cell with molecules (before --min-tx)
    f = json.loads((tmp_path / "fic" / M.safe_name(ds.sample) / SC.PROVENANCE).read_text())["notes"]["sptsv_filter"]
    assert f["cells_in_table"] >= len(bf) and f["genes_in_table"] >= len(gf)
    if f["cells_with_molecules"] is not None:
        assert f["cells_with_molecules"] >= len(bp) >= f["cells_in_table"] - (f["cells_in_table"] - len(bf))

