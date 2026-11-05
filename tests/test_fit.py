"""`cartoagent fit` (prep / lda / transform / sbatch) and cartoagent.fitprep, offline.

Catalog loaders are patched (tests/helpers), punkst is faked through tools.run, and the sbatch renderer tests port
carto-ops tests/test_render_sbatch.py onto a toy config (no dataset values). One test runs a rendered sbatch with a
fake punkst binary on a `fit prep` directory.
"""

import json
import math
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import dataset as D, fitprep, hexgrid, molecules as M, tools
from cartoagent.commands import fit as F
from helpers.catalogs import make_single
from helpers.frames import fake_hexes, patch_loaders

PITCH = 12.0


# ================================================================ fixtures

@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    return tmp_path / "cache"


@pytest.fixture
def catalog(tmp_path, cache):
    return make_single(tmp_path / "cat")


def _write_export(path, rows):
    """A genes_all export TSV (punkst export-pmtiles layout: #X Y feature count ...)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        fh.write("#X\tY\tfeature\tcount\tt12-f3-pixel_K1\n")
        for x, y, g, c in rows:
            fh.write(f"{x:.4f}\t{y:.4f}\t{g}\t{c}\t0\n")
    return path


def _molecules(hexes, seed=0, per_hex=6):
    """Molecules inside every hexagon (within 0.9 apothem of its centre), plus one EDGE molecule 0.45 pitch to the
    right of hexagon 0 (nearer to it than to its right neighbour) and one FAR molecule beyond every hexagon."""
    rng = np.random.default_rng(seed)
    rows = []
    for i, (x, y) in enumerate(zip(hexes["x"], hexes["y"])):
        if i % 7 == 3:          # some hexagons get no molecule: dropped from the prep
            continue
        for _ in range(per_hex):
            r = rng.uniform(0, 0.9 * PITCH / 2); a = rng.uniform(0, 2 * math.pi)
            rows.append((x + r * math.cos(a), y + r * math.sin(a), rng.choice(["NPHS1", "UMOD", "LRP2"]),
                         int(rng.integers(1, 3))))
    x0, y0 = float(hexes["x"][0]), float(hexes["y"][0])
    rows.append((x0 + 0.45 * PITCH, y0, "EDGE", 1))
    rows.append((-500.0, -500.0, "FAR", 4))
    return rows


@pytest.fixture
def patched(monkeypatch, tmp_path):
    """Patch load_hexes (fake hexagons at PITCH) and export_genes_all (an export of _molecules)."""
    hexes = fake_hexes(n=30, K=3, pitch=PITCH, seed=1, origin=(20.0, 20.0))
    rows = _molecules(hexes)
    export = _write_export(tmp_path / "export" / "genes_all.tsv", rows)
    calls = patch_loaders(monkeypatch, hexes=hexes)
    calls["export"] = []

    def fake_export(ds, region=None, bbox=None, refresh=False, decode_ids=None):
        calls["export"].append({"bbox": bbox})
        return str(export)[:-4]

    monkeypatch.setattr(M, "export_genes_all", fake_export)
    return {"hexes": hexes, "rows": rows, "calls": calls}


def _ds(catalog, model="t12-f3"):
    return D.open_dataset(str(catalog), model=model)


# ================================================================ fit prep (hexagon PMTiles route)

def test_write_prep_round_trip(catalog, patched, tmp_path):
    out = tmp_path / "prep"
    res = fitprep.write_prep(_ds(catalog), "t12-f3", out)
    p = hexgrid.prep_paths(out, "t12-f3")
    assert res["route"] == "hexagon-pmtiles" and res["pitch"] == PITCH
    assert abs(res["measured_pitch"] - PITCH) < 1e-6

    h = hexgrid.read_hex(p["hex"])
    rows = patched["rows"]
    total = sum(c for *_, g, c in [(r[0], r[1], r[2], r[3]) for r in rows])
    far = sum(r[3] for r in rows if r[2] == "FAR")
    # token sums equal the molecule counts: every molecule but the far one is in a written hexagon
    assert int(h.nmol.sum()) == total - far == res["molecules_assigned"]
    assert res["molecules_unassigned"] == far and res["molecules"] == total
    assert int(h.counts.sum()) == int(h.nmol.sum())
    meta = hexgrid.read_hex_meta(p["hex"])
    assert meta["n_units"] == len(h.x) == res["n_hexagons"]
    assert meta["hex_grid_dist"] == PITCH
    assert sorted(h.features) == h.features and "FAR" not in h.features   # FAR never assigned: no column
    assert res["empty_hexagons_dropped"] == sum(1 for i in range(30) if i % 7 == 3)

    # results rows align with hex rows (same order and coordinates), theta from the PMTiles
    r = hexgrid.read_results(p["results"])
    assert list(r.factors) == [0, 1, 2]
    assert r.keys == list(h.keys)
    assert np.allclose(r.xy[:, 0], h.x) and np.allclose(r.xy[:, 1], h.y)
    hx = patched["hexes"]
    look = {(round(x, 3), round(y, 3)): i for i, (x, y) in enumerate(zip(hx["x"], hx["y"]))}
    for (x, y), th in zip(r.xy, r.theta):
        i = look[(round(x, 3), round(y, 3))]
        assert np.allclose(th, hx.loc[i, [0, 1, 2]].to_numpy(float), atol=1e-4)
    # a list co-ordered walk agrees as well
    assert sum(1 for _, _, t in hexgrid.co_ordered(p["hex"], p["results"]) if t is not None) == len(h.x)

    # the model: Feature 0..K-1 (the toy Catalog's header is 'gene 0 1 2', so it is rewritten)
    assert Path(p["model"]).read_text().splitlines()[0].split("\t") == ["Feature", "0", "1", "2"]
    genes, beta = hexgrid.read_model(p["model"])
    assert genes == ["NPHS1", "UMOD"] and beta.shape == (2, 3)
    assert res["model_file"] == "rewritten"
    assert res["theta_row_sum"]["max"] <= 1.0001


def test_edge_molecule_goes_to_nearest_centre(catalog, patched, tmp_path):
    out = tmp_path / "prep"
    fitprep.write_prep(_ds(catalog), "t12-f3", out)
    h = hexgrid.read_hex(out / "hex.txt")
    g = h.features.index("EDGE")
    col = h.counts[:, g].toarray().ravel()
    assert col.sum() == 1
    i = int(np.flatnonzero(col)[0])
    hx = patched["hexes"]
    assert (round(h.x[i], 3), round(h.y[i], 3)) == (round(float(hx["x"][0]), 3), round(float(hx["y"][0]), 3))
    # and directly: nearest centre within the circumradius, else -1
    cx, cy = np.array([0.0, PITCH]), np.array([0.0, 0.0])
    got = hexgrid.assign_to_centres([0.45 * PITCH, 0.55 * PITCH, 0.0], [0.0, 0.0, PITCH], cx, cy, PITCH)
    assert got.tolist() == [0, 1, -1]


def test_prep_cli_and_provenance(catalog, patched, tmp_path, run_json):
    out = tmp_path / "prep"
    code, payload = run_json("fit", "prep", str(catalog), "--model", "t12-f3", "-o", str(out))
    assert code == 0, payload
    res = payload["result"]
    assert res["route"] == "hexagon-pmtiles" and res["n_hexagons"] > 0
    prov = json.loads((out / "fit.prep.provenance.json").read_text())
    assert prov["inputs"]["model"] == "t12-f3" and prov["outputs"]


def test_prep_with_roi_keeps_centres_inside(catalog, patched, tmp_path):
    hx = patched["hexes"]
    xmid = float(np.median(hx["x"]))
    roi = tmp_path / "left.geojson"
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"title": "left"},
        "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [xmid, 0], [xmid, 200], [0, 200], [0, 0]]]}}]}))
    out = tmp_path / "prep"
    res = fitprep.write_prep(_ds(catalog), "t12-f3", out, rois=[str(roi)])
    h = hexgrid.read_hex(out / "hex.txt")
    assert len(h.x) and (h.x <= xmid + 1e-9).all()
    assert res["outside_roi"] > 0
    assert int(h.nmol.sum()) == res["molecules_assigned"]
    # the export and hexagons were read over the ROI's bounds grown by one pitch
    bbox = patched["calls"]["export"][0]["bbox"]
    assert bbox[0] == pytest.approx(0 - PITCH) and bbox[2] == pytest.approx(xmid + PITCH)
    assert patched["calls"]["hexes"][0]["bbox"] == bbox


def test_prep_refuses_wrong_lattice(catalog, monkeypatch, tmp_path, run_json):
    patch_loaders(monkeypatch, hexes=fake_hexes(n=30, K=3, pitch=18.0))
    export = _write_export(tmp_path / "e" / "genes_all.tsv", [(0.0, 0.0, "NPHS1", 1)])
    monkeypatch.setattr(M, "export_genes_all", lambda ds, region=None, bbox=None, **kw: str(export)[:-4])
    code, payload = run_json("fit", "prep", str(catalog), "--model", "t12-f3", "-o", str(tmp_path / "p"))
    assert code == 4 and "pitch" in payload["message"] and "18" in payload["message"]


def test_prep_remote_whole_needs_flag(catalog, patched, monkeypatch, tmp_path, run_json):
    monkeypatch.setattr(D.Dataset, "genes_pmtiles", lambda self, genes=None: "s3://bucket/x/genes_all.pmtiles")
    code, payload = run_json("fit", "prep", str(catalog), "--model", "t12-f3", "-o", str(tmp_path / "p"))
    assert code == 4 and "--allow-remote-whole" in payload["message"]
    code, payload = run_json("fit", "prep", str(catalog), "--model", "t12-f3", "-o", str(tmp_path / "p"),
                             "--allow-remote-whole")
    assert code == 0, payload


def test_prep_refuses_cell_model_and_id_without_pitch(catalog):
    ds = _ds(catalog)
    with pytest.raises(fitprep.FitPrepError, match="LDA"):
        fitprep.write_prep(ds, "seg", "/nonexistent")
    with pytest.raises(fitprep.FitPrepError, match="t<w>"):
        fitprep.model_pitch("leiden-res1")
    assert fitprep.model_pitch("t12_f48") == 12.0 and fitprep.size_tag(7.5) == "7.5"


def test_dedupe_centres_drops_split_fragments():
    x = np.array([0.0, 0.5, 12.0, 24.0]); y = np.zeros(4)
    assert fitprep.dedupe_centres(x, y, 12.0).tolist() == [True, False, True, True]


# ================================================================ fake punkst

class FakePunkst:
    """Replaces tools.run: records argv and writes the files each punkst step would."""

    def __init__(self, hexes=None):
        self.calls = []
        self.hexes = hexes

    def __call__(self, cmd, stdout=None, check=True, capture=False, cwd=None):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        tools._STATE["commands"].append(" ".join(cmd))
        sub = cmd[1]
        opt = {cmd[i]: cmd[i + 1] for i in range(2, len(cmd) - 1) if cmd[i].startswith("--")}
        if stdout:
            Path(stdout).write_text("fake punkst log\n")
        if sub == "pts2tiles":
            pre = opt["--out-prefix"]
            for ext in (".tsv", ".index", ".features.tsv"):
                Path(pre + ext).write_text("")
        elif sub == "tiles2hex":
            h = self.hexes
            hexgrid.write_hex(opt["--out"], h["x"], h["y"], np.ones((len(h), 2), int), ["NPHS1", "UMOD"],
                              float(opt["--hex-grid-dist"]))
        elif sub == "lda-transform":
            n = hexgrid.read_hex_meta(opt["--in-data"])["n_units"]
            hexgrid.write_results(opt["--out-prefix"] + ".results.tsv", [f"k{i}" for i in range(n)],
                                  np.zeros(n), np.zeros(n), np.full((n, 3), 1 / 3))
        elif sub == "topic-model":
            pre = opt["--out-prefix"]
            K = int(opt["--n-topics"])
            hexgrid.write_model(pre + ".model.tsv", ["NPHS1", "UMOD"], np.ones((2, K)))
            hexgrid.write_results(pre + ".results.tsv", ["a"], [0.0], [0.0], np.full((1, K), 1 / K))
            Path(pre + ".pseudobulk.tsv").write_text("Feature\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def sub(self, name):
        return [c for c in self.calls if c[1] == name]


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def test_prep_without_hex_pmtiles_runs_punkst(catalog, patched, monkeypatch, tmp_path):
    fake = FakePunkst(hexes=patched["hexes"])
    monkeypatch.setattr(tools, "run", fake)
    monkeypatch.setattr(D.Dataset, "hex_pmtiles", lambda self, model=None: None)
    out = tmp_path / "prep"
    res = fitprep.write_prep(_ds(catalog), "t12-f3", out)
    assert res["route"] == "punkst-tiles2hex"
    assert [c[1] for c in fake.calls] == ["pts2tiles", "tiles2hex", "lda-transform"]
    p2t, t2h, tr = fake.calls
    # the export's columns by header name; tiles2hex gets the same indices and the feature dictionary
    assert (_arg(p2t, "--icol-x"), _arg(p2t, "--icol-y"), _arg(p2t, "--icol-feature"), _arg(p2t, "--icol-int")) \
        == ("0", "1", "2", "3")
    assert _arg(p2t, "--skip") == "1"
    assert _arg(t2h, "--icol-feature") == "2" and _arg(t2h, "--hex-grid-dist") == "12"
    assert _arg(t2h, "--feature-dict").endswith("tiles.features.tsv") and "--randomize" in t2h
    assert _arg(t2h, "--out") == str(out / "hex.txt")
    assert _arg(tr, "--in-model") == str(out / "t12-f3.model.tsv")
    assert _arg(tr, "--out-prefix") == str(out / "t12-f3")
    assert (out / "t12-f3.results.tsv").exists() and not (out / "work").exists()


def test_hex_units_reuses_lattice_and_caches(catalog, patched, monkeypatch):
    ds = _ds(catalog)
    res = fitprep.hex_units(ds, None, 12)
    assert res["route"] == "hexagon-pmtiles" and res["model"] == "t12-f3" and not res["cached"]
    assert res["txt"].endswith(f"{ds.sample}.hex_12.txt") and res["json"].endswith(f"{ds.sample}.hex_12.json")
    assert Path(res["txt"]).exists() and Path(res["json"]).exists() and Path(res["features"]).exists()
    assert hexgrid.read_hex_meta(res["txt"])["hex_grid_dist"] == 12.0
    again = fitprep.hex_units(ds, None, 12)
    assert again["cached"] and again["txt"] == res["txt"]


def test_hex_units_other_size_runs_tiles2hex(catalog, patched, monkeypatch):
    fake = FakePunkst(hexes=patched["hexes"])
    monkeypatch.setattr(tools, "run", fake)
    res = fitprep.hex_units(_ds(catalog), None, 18)
    assert res["route"] == "punkst-tiles2hex" and res["model"] is None
    assert [c[1] for c in fake.calls] == ["pts2tiles", "tiles2hex"]
    assert _arg(fake.calls[1], "--hex-grid-dist") == "18"
    assert Path(res["txt"]).name.endswith(".hex_18.txt") and Path(res["json"]).exists()


# ================================================================ fit lda / transform

@pytest.fixture
def prep_dir(tmp_path):
    d = tmp_path / "prep"
    n = 1000
    rng = np.random.default_rng(0)
    hexgrid.write_hex(d / "hex.txt", rng.uniform(0, 500, n), rng.uniform(0, 500, n),
                      rng.integers(1, 5, (n, 2)), ["NPHS1", "UMOD"], PITCH)
    return d


def test_fit_lda_argv_and_outputs(prep_dir, monkeypatch, run_json):
    fake = FakePunkst()
    monkeypatch.setattr(tools, "run", fake)
    code, payload = run_json("fit", "lda", str(prep_dir), "--k", "24", "--seeds", "1,2,3", "--unit-epochs",
                             "1200000", "--min-epochs", "2", "--min-count-train", "20")
    assert code == 0, payload
    tm = fake.sub("topic-model")
    assert [_arg(c, "--seed") for c in tm] == ["1", "2", "3"]
    for c, s in zip(tm, (1, 2, 3)):
        assert _arg(c, "--n-topics") == "24"
        assert _arg(c, "--n-epochs") == "1200"            # max(2, round(1.2e6 / 1000 hexagons))
        assert _arg(c, "--in-data") == str(prep_dir / "hex.txt")
        assert _arg(c, "--in-meta") == str(prep_dir / "hex.json")
        assert _arg(c, "--features") == str(prep_dir / "hex.feature.stats.tsv")
        assert _arg(c, "--minibatch-size") == "500" and _arg(c, "--min-count-train") == "20"
        assert "--transform" in c and "--reproducible-init" in c and "--sort-topics" not in c
        assert _arg(c, "--out-prefix") == str(prep_dir / f"k24_s{s}.partial")
        assert (prep_dir / f"k24_s{s}.results.tsv").exists() and (prep_dir / f"k24_s{s}.model.tsv").exists()
        assert not list(prep_dir.glob(f"k24_s{s}.partial*"))
    res = payload["result"]
    assert res["n_epochs"] == 1200 and res["n_units"] == 1000
    gates = {g["key"]: g for g in res["gates"]}
    assert gates["unit_epochs"]["origin"] == "flag" and gates["minibatch_size"]["origin"] == "default"
    assert (prep_dir / "k24.lda.provenance.json").exists()

    # an existing results file is reused; --refresh refits
    fake.calls.clear()
    code, payload = run_json("fit", "lda", str(prep_dir), "--k", "24", "--seeds", "1", "--n-epochs", "3")
    assert code == 0 and not fake.calls and payload["result"]["fits"][0]["reused"]
    code, payload = run_json("fit", "lda", str(prep_dir), "--k", "24", "--seeds", "1", "--n-epochs", "3",
                             "--refresh", "--no-reproducible-init", "--sort-topics")
    assert code == 0 and _arg(fake.calls[0], "--n-epochs") == "3"
    assert "--reproducible-init" not in fake.calls[0] and "--sort-topics" in fake.calls[0]


def test_fit_lda_needs_epochs_rule_and_k(prep_dir, monkeypatch, run_json, tmp_path):
    monkeypatch.setattr(tools, "run", FakePunkst())
    code, payload = run_json("fit", "lda", str(prep_dir), "--k", "12")
    assert code == 4 and "fit.unit_epochs" in payload["message"]
    code, payload = run_json("fit", "lda", str(prep_dir), "--n-epochs", "2")
    assert code == 4 and "fit.k" in payload["message"]
    pf = tmp_path / "params.yaml"
    pf.write_text("fit:\n  k: 12\n  unit_epochs: {value: 4000, class: INHERITED, source: test}\n  min_epochs: 2\n")
    code, payload = run_json("fit", "lda", str(prep_dir), "--params", str(pf), "--seeds", "7")
    assert code == 0, payload
    assert payload["result"]["n_epochs"] == 4 and payload["result"]["k"] == 12
    gates = {g["key"]: g for g in payload["result"]["gates"]}
    assert gates["unit_epochs"]["origin"] == "params-file" and gates["unit_epochs"]["class"] == "INHERITED"


def test_fit_lda_refuses_non_prep(tmp_path, run_json):
    code, payload = run_json("fit", "lda", str(tmp_path), "--k", "3", "--n-epochs", "2")
    assert code == 4 and "not a prep directory" in payload["message"]


def test_fit_transform_argv(prep_dir, monkeypatch, run_json):
    fake = FakePunkst()
    monkeypatch.setattr(tools, "run", fake)
    hexgrid.write_model(prep_dir / "k3_s1.model.tsv", ["NPHS1", "UMOD"], np.ones((2, 3)))
    code, payload = run_json("fit", "transform", str(prep_dir), "--model", "k3_s1")
    assert code == 0, payload
    (c,) = fake.sub("lda-transform")
    assert _arg(c, "--in-model") == str(prep_dir / "k3_s1.model.tsv")
    assert _arg(c, "--in-data") == str(prep_dir / "hex.txt") and _arg(c, "--in-meta") == str(prep_dir / "hex.json")
    assert _arg(c, "--out-prefix") == str(prep_dir / "k3_s1")
    code, payload = run_json("fit", "transform", str(prep_dir), "--model", "k3_s1")
    assert code == 4 and "--overwrite" in payload["message"]
    code, payload = run_json("fit", "transform", str(prep_dir), "--model", "k3_s1", "--out-name", "again")
    assert code == 0 and _arg(fake.calls[-1], "--out-prefix") == str(prep_dir / "again")
    code, payload = run_json("fit", "transform", str(prep_dir), "--model", "nope")
    assert code == 4


def test_fit_refused_in_lambda(prep_dir, monkeypatch, run_json):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "cartoagent")
    code, payload = run_json("fit", "lda", str(prep_dir), "--k", "3", "--n-epochs", "2")
    assert code == 4 and "Lambda" in payload["message"]


# ================================================================ fit sbatch (port of test_render_sbatch.py)

PARAMS_YAML = """\
fit_harness:
  min_count_per_feature: {value: 100, class: INHERITED, source: "toy test"}
  min_count_train: 20
  exclude_feature_regex: '^(?:Blank|NegCon|mt-|MT-).*$'
  exclude_feature_egrep: '^(Blank|NegCon|mt-|MT-)'
  effk_floor: 9
  effk_instantiation_ratio: 10
"""


def _base_config():
    return {
        "_note": "toy config: values are placeholders, not a dataset's",
        "dataset_id": "toy_sample",
        "input": "raw",
        "description": "a toy sweep",
        "input_tsv": "/scratch/toy/transcripts.tsv.gz",
        "out_dir": "/scratch/toy/fit_k12",
        "binary": "/opt/punkst/bin/punkst",
        "hex_dist": 36,
        "units_per_um": 2.0,
        "k": 12,
        "array": "1-4",
        "threads": 8,
        "tile_size": 1000,
        "skip": 7,
        "columns": {"feature": 0, "x": 1, "y": 2, "int": 3},
        "slurm": {"job_name": "toy_k12", "partition": "short", "time": "04:00:00", "mem": "32G",
                  "prep_mem": "64G"},
        "train_args": ["--n-epochs", "2", "--sort-topics",
                       "--min-count-per-feature", "{{params:fit_harness.min_count_per_feature}}",
                       "--min-count-train", "{{params:fit_harness.min_count_train}}",
                       "--exclude-feature-regex", "{{params:fit_harness.exclude_feature_regex}}",
                       "--transform", "--reproducible-init"],
        "extra_env": {"FEATURE_MIN_COUNT": "{{params:fit_harness.min_count_per_feature}}",
                      "FEATURE_EXCLUDE_EGREP": "{{params:fit_harness.exclude_feature_egrep}}",
                      "EFFK_FLOOR": "{{params:fit_harness.effk_floor}}"},
        "post_cmd": [
            "EK=$(awk -F'\\t' 'NR==1{next} {for(i=2;i<=NF;i++){s[i]+=$i; c[i]++; if($i+0>m[i]+0) m[i]=$i}} "
            "END{k=0; for(i in s){if(s[i]>0 && c[i]>0 && m[i]/(s[i]/c[i]) >= "
            "{{params:fit_harness.effk_instantiation_ratio}}) k++} print k+0}' \"$MODEL_TSV\")",
            "if [ \"$EK\" -ge \"$EFFK_FLOOR\" ]; then GATE=PASS; else GATE=DEGENERATE; fi",
            "LINE=\"SEEDRESULT dataset=$DATASET_ID arm=$ARM seed=$SEED K=$K effK=$EK gate=$GATE\"",
            "echo \"$LINE\"",
            "echo \"$LINE\" >> \"$RESULTS_FILE\""],
    }


@pytest.fixture
def sb(tmp_path):
    """(write_config, render, params) for the sbatch tests."""
    pfile = tmp_path / "params.yaml"
    pfile.write_text(PARAMS_YAML)
    from cartoagent import params as params_mod
    P = params_mod.load([pfile])

    def write(cfg, name="cfg.json"):
        path = tmp_path / name
        path.write_text(json.dumps(cfg))
        return path

    def render(cfg, P=P):
        return F.render(write(cfg), P=P)

    return {"write": write, "render": render, "P": P, "pfile": pfile}


def _refuses(sb, cfg, mention, P="default"):
    with pytest.raises(F.ConfigError) as e:
        sb["render"](cfg) if P == "default" else sb["render"](cfg, P=P)
    assert mention in str(e.value), str(e.value)
    return str(e.value)


def test_sbatch_renders_values_that_matter(sb):
    cfg = _base_config()
    text, gates = sb["render"](cfg)
    assert "@@" not in text, "unsubstituted placeholder left in rendered sbatch"
    for line in ("#SBATCH --job-name=toy_k12", "#SBATCH --partition=short", "#SBATCH --time=04:00:00",
                 "#SBATCH --mem=32G", "#SBATCH --cpus-per-task=8", "#SBATCH --array=1-4"):
        assert line in text, line
    for step in ("pts2tiles", "tiles2hex", "topic-model"):
        assert step in text
    assert text.index('"$BINARY" pts2tiles') < text.index('"$BINARY" tiles2hex') < text.index('"$BINARY" topic-model')
    assert 'HEX_DIST="36"' in text and '--hex-grid-dist "$HEX_DIST"' in text
    assert 'UNITS_PER_UM="2.0"' in text
    assert 'K="12"' in text and '--n-topics "$K"' in text
    assert 'SKIP="7"' in text and 'INPUT_MODE="raw"' in text
    for name, key in (("ICOL_X", "x"), ("ICOL_Y", "y"), ("ICOL_FEATURE", "feature"), ("ICOL_INT", "int")):
        assert '%s="%d"' % (name, cfg["columns"][key]) in text
    assert cfg["input_tsv"] in text and cfg["binary"] in text and cfg["out_dir"] in text
    # seed discipline: array task id == seed, the non-swept knobs pinned
    assert 'SEED="$TASK_ID"' in text and '--seed "$SEED"' in text
    for var in ("PYTHONHASHSEED", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        assert var in text
    assert "--exclude-feature-regex" in text and "--transform" in text and "--min-count-per-feature" in text
    assert "--reproducible-init" in text
    assert "POST_CMD" in text and "SEEDRESULT" in text and "RESULTS_FILE" in text
    assert "PREPCHECK" in text and "EXPECT_HEX_MIN" in text
    assert "mol_skipped=$mol_skipped" in text and "total_mol_skipped_rows" in text
    assert "--mem=64G" in text and "CARTOAGENT_STAGE=prep" in text   # the launch header uses the prep memory


def test_sbatch_refuses_missing_hex_dist(sb):
    cfg = _base_config()
    del cfg["hex_dist"]
    msg = _refuses(sb, cfg, "hex_dist")
    assert "micrometre" in msg
    cfg["hex_dist"] = None
    _refuses(sb, cfg, "hex_dist")


def test_sbatch_refuses_other_missing_keys(sb):
    base = _base_config()
    for key in F.REQUIRED_TOP + F.BY_INPUT["raw"]:
        cfg = json.loads(json.dumps(base))
        del cfg[key]
        _refuses(sb, cfg, key)
    cfg = json.loads(json.dumps(base))
    del cfg["columns"]["feature"]
    _refuses(sb, cfg, "feature")
    cfg = json.loads(json.dumps(base))
    del cfg["slurm"]["mem"]
    _refuses(sb, cfg, "mem")


def test_sbatch_refuses_missing_units_per_um(sb):
    for mutate in (lambda c: c.pop("units_per_um"), lambda c: c.__setitem__("units_per_um", None),
                   lambda c: c.__setitem__("units_per_um", 0), lambda c: c.__setitem__("units_per_um", "2.0")):
        cfg = _base_config()
        mutate(cfg)
        _refuses(sb, cfg, "units_per_um")


def test_sbatch_refuses_unusable_hex_dist(sb):
    for value in (0, -36, "36", float("nan"), float("inf")):
        cfg = _base_config()
        cfg["hex_dist"] = value
        msg = _refuses(sb, cfg, "hex_dist")
        assert "positive finite number" in msg


def test_sbatch_refuses_unknown_keys(sb):
    cfg = _base_config(); cfg["expect"] = {"hex_mim": 250000}
    _refuses(sb, cfg, "hex_mim")
    cfg = _base_config(); cfg["hex_dst"] = 36
    _refuses(sb, cfg, "hex_dst")
    cfg = _base_config(); cfg["slurm"]["prep_meme"] = "700G"
    _refuses(sb, cfg, "prep_meme")
    cfg = _base_config(); cfg["_some_new_note"] = "free text"
    assert "@@" not in sb["render"](cfg)[0]
    cfg = _base_config(); cfg["input"] = "fic"
    _refuses(sb, cfg, "input")
    cfg = _base_config(); cfg["profile"] = "pup_xenium5k"
    _refuses(sb, cfg, "--params")


def test_sbatch_refuses_string_argv_keys(sb):
    for key in ("pts2tiles_args", "tiles2hex_args", "train_args"):
        cfg = _base_config(); cfg[key] = "--n-epochs 2"
        assert "LIST" in _refuses(sb, cfg, key)
    cfg = _base_config(); cfg["modules"] = "gcc/9.2.0"
    assert "module load gcc/9.2.0" in sb["render"](cfg)[0]


def test_sbatch_refuses_bad_column_indices(sb):
    for mutate, mention in (
            (lambda c: c["columns"].__setitem__("feature", c["columns"]["x"]), "distinct"),
            (lambda c: c["columns"].__setitem__("int", -1), "columns.int"),
            (lambda c: c["columns"].__setitem__("x", True), "columns.x"),
            (lambda c: c["columns"].__setitem__("y", 1.5), "columns.y")):
        cfg = _base_config()
        mutate(cfg)
        _refuses(sb, cfg, mention)


def test_sbatch_gate_never_reports_pass_for_a_check_it_skipped(sb):
    text = sb["render"](_base_config())[0]
    assert re.search(r"gate=NOGATE\b(?!_)", text)
    for token in ("NOGATE_HEXCOUNT", "NOGATE_MOLPERHEX", "FAIL_HEXCOUNT", "FAIL_MOLPERHEX", "FAIL_MOLPERHEX_UNKNOWN"):
        assert re.search(r"gate=%s\b" % token, text), token
    assert "ALLOW_PREP_GATE_FAIL" in text and "gate_fail" in text
    for arm in ("NOGATE)", "NOGATE_HEXCOUNT)", "NOGATE_MOLPERHEX)"):
        body = text.split(arm, 1)[1].split(";;", 1)[0]
        assert body.lstrip().startswith("say "), arm
        assert "gate_fail" not in body and "die " not in body
    unknown_arm = text.split("FAIL_MOLPERHEX_UNKNOWN)", 1)
    assert len(unknown_arm) == 2 and "gate_fail" in unknown_arm[1].split(";;", 1)[0]


def test_sbatch_sentinel_bounds_stay_coupled_to_expect_defaults(sb):
    text = sb["render"](_base_config())[0]
    sentinel = "\n".join(ln for ln in text.splitlines() if "lo+0==" in ln)
    assert sentinel
    for val in F.EXPECT_DEFAULTS.values():
        assert str(val) in sentinel
    cfg = _base_config(); cfg["expect"] = {"hex_min": 100, "hex_max": 5000}
    text = sb["render"](cfg)[0]
    assert 'EXPECT_HEX_MIN="100"' in text and 'EXPECT_MOLHEX_MAX="1000000000"' in text


@pytest.mark.skipif(not shutil.which("bash"), reason="no bash")
def test_sbatch_is_valid_bash(sb, tmp_path):
    for cfg in (_base_config(), _prep_config(tmp_path / "prepdir")):
        path = tmp_path / "x.sbatch"
        path.write_text(sb["render"](cfg)[0])
        proc = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_sbatch_prep_race_and_marker_guards(sb):
    body = sb["render"](_base_config())[0]
    assert "prep|all)" in body and "SLURM_ARRAY_TASK_COUNT" in body
    for fn in ("fingerprint_pts2tiles", "fingerprint_tiles2hex", "fingerprint_prepin", "marker_ok"):
        assert fn in body
    assert 'touch "$PREP_DIR/.pts2tiles.done"' not in body and 'touch "$PREP_DIR/.tiles2hex.done"' not in body
    assert '> "$PREP_DIR/.pts2tiles.done"' in body and '> "$PREP_DIR/.tiles2hex.done"' in body
    fp = body.split("fingerprint_pts2tiles() {", 1)[1].split("\n}", 1)[0]
    for needle in ("head -c 1048576", "PTS2TILES_ARGS[*]", "bin_size", "$BINARY"):
        assert needle in fp
    assert "TILES2HEX_ARGS[*]" in body.split("fingerprint_tiles2hex() {", 1)[1].split("\n}", 1)[0]


def test_sbatch_params_tokens_resolve_and_refuse(sb):
    text, gates = sb["render"](_base_config())
    assert "{{params:" not in text
    assert "--min-count-per-feature 100 --min-count-train 20" in text
    assert "'^(?:Blank|NegCon|mt-|MT-).*$'" in text
    assert "export EFFK_FLOOR=9" in text and "export FEATURE_MIN_COUNT=100" in text
    assert "m[i]/(s[i]/c[i]) >= 10) k++" in text
    names = {f"{g['module']}.{g['key']}" for g in gates}
    assert {"fit_harness.min_count_per_feature", "fit_harness.effk_floor",
            "fit_harness.effk_instantiation_ratio"} <= names
    assert {g["class"] for g in gates if g["key"] == "min_count_per_feature"} == {"INHERITED"}

    from cartoagent import params as params_mod
    msg = _refuses(sb, _base_config(), "fit_harness.", P=params_mod.Params.none())
    assert "none was given" in msg
    bad = _base_config(); bad["train_args"] = bad["train_args"] + ["{{params:fit_harness.no_such_key}}"]
    _refuses(sb, bad, "fit_harness.no_such_key")
    stray = _base_config(); stray["slurm"]["mem"] = "{{params:fit_harness.min_count_train}}G"
    _refuses(sb, stray, "does not")
    old = _base_config(); old["train_args"] = ["{{profile:fit_harness.min_count_train}}"]
    _refuses(sb, old, "{{params:")


def test_sbatch_refuses_delimiter_smuggled_by_a_param(sb, tmp_path):
    from cartoagent import params as params_mod
    pf = tmp_path / "smuggle.yaml"
    pf.write_text("fit_harness:\n  smuggle: " + json.dumps("true\n" + F.POST_CMD_DELIM + "\necho escaped") + "\n")
    cfg = _base_config(); cfg["post_cmd"] = "{{params:fit_harness.smuggle}}"
    _refuses(sb, cfg, "heredoc delimiter", P=params_mod.load([sb["pfile"], pf]))


def _prep_config(prep_dir):
    cfg = _base_config()
    for k in ("input_tsv", "skip", "columns", "tile_size"):
        cfg.pop(k)
    cfg.update(input="prep", prep_dir=str(prep_dir), hex_dist=PITCH, units_per_um=1)
    return cfg


def test_sbatch_input_modes(sb, tmp_path):
    cfg = _prep_config(tmp_path / "prepdir")
    text = sb["render"](cfg)[0]
    assert 'INPUT_MODE="prep"' in text and f'PREP_IN="{tmp_path / "prepdir"}"' in text and 'SKIP=""' in text
    cfg2 = dict(cfg); cfg2.pop("prep_dir")
    _refuses(sb, cfg2, "prep_dir")
    cfg3 = dict(cfg); cfg3["input_tsv"] = "/x.tsv"
    _refuses(sb, cfg3, "input_tsv")
    cfg4 = _base_config(); cfg4["prep_dir"] = "/p"
    _refuses(sb, cfg4, "prep_dir")
    # input extract: columns and skip are read from a local Extract's header when left out
    export = _write_export(tmp_path / "ex" / "genes_all.tsv", [(1.0, 2.0, "NPHS1", 1)])
    cfg5 = _base_config(); cfg5.update(input="extract", input_tsv=str(export), units_per_um=1, hex_dist=12)
    cfg5.pop("columns"); cfg5.pop("skip")
    text = sb["render"](cfg5)[0]
    assert 'ICOL_X="0"' in text and 'ICOL_FEATURE="2"' in text and 'ICOL_INT="3"' in text and 'SKIP="1"' in text
    cfg6 = dict(cfg5); cfg6["input_tsv"] = "/not/local.tsv"
    _refuses(sb, cfg6, "columns")


def test_sbatch_cli_writes_executable(sb, tmp_path, run_json):
    cfg = sb["write"](_base_config())
    out = tmp_path / "rendered.sbatch"
    code, payload = run_json("fit", "sbatch", str(cfg), "-o", str(out), "--params", str(sb["pfile"]))
    assert code == 0, payload
    assert os.access(out, os.X_OK) and out.read_text().startswith("#!/bin/bash")
    assert payload["result"]["submitted"] is False and payload["result"]["gates"]
    assert (tmp_path / "rendered.sbatch.provenance.json").exists()
    bad = sb["write"]({"dataset_id": "x"}, name="bad.json")
    code, payload = run_json("fit", "sbatch", str(bad), "-o", str(tmp_path / "b.sbatch"))
    assert code == 4 and "hex_dist" in payload["message"]


def test_sbatch_help_names_no_default_keys(capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["fit", "sbatch", "--help"])
    assert e.value.code == 0
    assert "hex_dist" in capsys.readouterr().out


# ---------------------------------------------------------------- run a rendered prep-mode job with a fake punkst

FAKE_PUNKST = r"""#!/bin/bash
sub="$1"; shift
[ "$sub" = "--help" ] && exit 0
if [ "$sub" = "topic-model" ]; then
  while [ $# -gt 0 ]; do
    case "$1" in
      --out-prefix) pre="$2"; shift 2 ;;
      --n-topics) k="$2"; shift 2 ;;
      *) shift ;;
    esac
  done
  { printf 'Feature'; for i in $(seq 0 $((k-1))); do printf '\t%s' "$i"; done; printf '\n'
    printf 'NPHS1'; for i in $(seq 0 $((k-1))); do printf '\t%s' $(( (i % 3) * 50 + 1 )); done; printf '\n'
    printf 'UMOD'; for i in $(seq 0 $((k-1))); do printf '\t1'; done; printf '\n'; } > "$pre.model.tsv"
  exit 0
fi
exit 1
"""


@pytest.mark.skipif(not shutil.which("bash") or not (shutil.which("sha256sum") or shutil.which("shasum")),
                    reason="needs bash and sha256sum/shasum")
def test_sbatch_prep_mode_runs(sb, prep_dir, tmp_path):
    binary = tmp_path / "bin" / "punkst"
    binary.parent.mkdir()
    binary.write_text(FAKE_PUNKST)
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    out_dir = tmp_path / "run"
    cfg = _prep_config(prep_dir)
    cfg.update(binary=str(binary), out_dir=str(out_dir), k=6, train_args=["--transform"],
               extra_env={"EFFK_FLOOR": "1"}, expect={"hex_min": 500, "hex_max": 2000})
    cfg["post_cmd"] = [s.replace("{{params:fit_harness.effk_instantiation_ratio}}", "1.5") for s in cfg["post_cmd"]]
    path = tmp_path / "job.sbatch"
    path.write_text(sb["render"](cfg)[0])
    env = dict(os.environ, CARTOAGENT_STAGE="all", SLURM_ARRAY_TASK_ID="3")
    env.pop("SLURM_ARRAY_TASK_COUNT", None)
    proc = subprocess.run(["bash", str(path)], capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    results = (out_dir / "results.txt").read_text()
    assert "PREPCHECK" in results and "input=prep" in results and "n_hex=1000" in results
    assert "gate=NOGATE_MOLPERHEX" in results                  # hex bounds stated and passed; mol bounds not stated
    assert re.search(r"SEEDRESULT .*seed=3 K=6 effK=\d+ gate=PASS", results)
    assert (out_dir / "fits" / "whole_s3" / "whole_s3.model.tsv").exists()
    # a hex_dist that is not the prep's spacing stops the job before fitting
    cfg["hex_dist"] = 18
    cfg["out_dir"] = str(tmp_path / "run2")
    path.write_text(sb["render"](cfg)[0])
    proc = subprocess.run(["bash", str(path)], capture_output=True, text=True, env=env)
    assert proc.returncode != 0 and "hex_dist=18" in proc.stderr
