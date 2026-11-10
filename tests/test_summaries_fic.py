"""The summary commands on the fic Route (docs/adr/0010): --source through summaries.load_for, composition from
punkst prob-dot marginals (summaries.composition_punkst), the markers pseudobulk cache keyed on the Route, the
annotate evidence sample kinds and the pooled crosstab Route, and Dataset.provenance_record in each provenance.

Offline, no punkst run: the synthetic Run directory of tests/helpers/run.py with the punkst outputs a real run would
cache (tile-op extracts, prob-dot marginals, the merged fic table) written into the cache first."""

import json
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from helpers import run as RUN
from cartoagent import layers as laymod, molecules as M, summaries as S, tools
from cartoagent.errors import UserFixableError

BOX = (0, 0, 60, 30)   # inside the synthetic Run directory (coord range 0.2..99.6 x 0.1..49.7)
MERGED_TSV = ("#X\tY\tgene\tcount\tcell_id\tt12-f3-pixel_K1\tt12-f3-pixel_P1\tt12-f3-pixel_K2\tt12-f3-pixel_P2"
              "\tt12-f3-pixel_K3\tt12-f3-pixel_P3\n"
              "1.00\t2.00\tNPHS1\t1\tc1\t0\t0.9\t1\t0.1\t2\t1e-40\n"
              "50.00\t20.00\tUMOD\t1\tUNASSIGNED\t1\t0.6\t2\t0.4\t-1\t0\n")
# the prob-dot marginal of the same two molecules: K0 0.9, K1 0.1 + 0.6, K2 0.4 (+1e-40)
MARGINAL = "#K\tSum\n0\t9.0000000000e-01\n1\t7.0000000000e-01\n2\t4.0000000000e-01\n"
TILED_TSV = "#X\tY\tgene\tcount\tcell_id\n1.00\t2.00\tNPHS1\t1\tc1\n50.00\t20.00\tUMOD\t1\tUNASSIGNED\n"


def _header(mode, topk, n_feat=0):
    """A punkst IndexHeader (extern/punkst src/tile_io.hpp, 56 bytes)."""
    return (b"XITSKNUP" + struct.pack("<IiffIIII", mode, 500, -1.0, -1.0, topk, 0, n_feat, 0)
            + struct.pack("<4f", 0, 0, 0, 0))


def _tiled_index(path, n):
    entry = struct.pack("<QQIiiiiii", 0, 100, n, 0, 500, 0, 500, 0, 0) + bytes(4)
    path.write_bytes(_header(0, 0) + entry)


@pytest.fixture
def run_root(tmp_path, monkeypatch):
    """A private copy of the synthetic Run directory, offline, own cache; the t12-f3 decode index is a full
    single-molecule header with top-3 records and every tiled molecule has count 1 (30 records, 30 counts)."""
    from helpers import run as RUN
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir(exist_ok=True)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    root = RUN.copy_run(tmp_path)
    sdir = root / "fic" / "samples" / "rep1"
    (sdir / "rep1.t12_f3_pixel.index").write_bytes(_header(0x30041, 3, 2))
    _tiled_index(sdir / "rep1.tiled.index", 30)   # NPHS1 10 + UMOD 20 in rep1.tiled.features.tsv
    return root


@pytest.fixture
def run_ds(run_root):
    from cartoagent.dataset import open_dataset
    return open_dataset(str(run_root))


def _cache_box(ds, marginal=MARGINAL):
    """The punkst outputs of the BOX region on the fic Route: tiled and .bin extracts, the merged table, the
    prob-dot marginal."""
    (reg,) = M.regions(bbox=BOX)
    d = reg.dir(ds)
    (d / "fic.tiled.tsv").write_text(TILED_TSV)
    (d / "fic.t12-f3-pixel.tsv").write_text(MERGED_TSV)
    for name in ("fic.tiled", "fic.t12-f3-pixel", "fic.bin.t12-f3-pixel"):
        (d / f"{name}.index").write_bytes(b"")
    (d / "fic.bin.t12-f3-pixel.bin").write_bytes(b"")
    (d / "fic.probdot.t12-f3-pixel.marginal.tsv").write_text(marginal)
    (d / "fic.probdot.t12-f3-pixel.joint.tsv").write_text("#K1\tK2\tJoint\n")
    RUN.stamp_fic_caches(d, ds)
    return reg, d


def _no_tools(monkeypatch):
    def fail(cmd, *a, **kw):
        raise AssertionError(f"unexpected tool call: {cmd}")
    monkeypatch.setattr(tools, "run", fail)


# ---------------------------------------------------------------- composition_punkst

def test_punkst_composition_unavailable_reasons(run_ds, run_root):
    ds = run_ds
    lays = laymod.resolve_many(ds, "t12-f3")
    whole, roi = M.regions(), M.regions(bbox=BOX)
    assert S.punkst_composition_unavailable(ds, lays, whole) is None
    assert S.punkst_composition_unavailable(ds, lays, roi) is None
    # a pixel-mode decode (one record per pixel) cannot give molecule masses
    res1 = laymod.resolve_many(ds, "t12-f3-res1")
    assert "pixel-mode" in S.punkst_composition_unavailable(ds, res1, whole)
    # a '-cell' layer always needs the molecule table (the run's cluster pseudobulk counts other molecules)
    cell = laymod.resolve_many(ds, "seg-cell")
    assert "molecule table" in S.punkst_composition_unavailable(ds, cell, roi)
    assert "molecule table" in S.punkst_composition_unavailable(ds, cell, whole)
    # more slots per record than the molecule table keeps
    sdir = run_root / "fic" / "samples" / "rep1"
    (sdir / "rep1.t12_f3_pixel.index").write_bytes(_header(0x30041, 5, 2))
    assert "keeps 5 labels" in S.punkst_composition_unavailable(ds, lays, whole)
    (sdir / "rep1.t12_f3_pixel.index").write_bytes(_header(0x30041, 3, 2))
    # molecules with count > 1: a .bin record carries no count
    _tiled_index(sdir / "rep1.tiled.index", 29)
    assert "count 1" in S.punkst_composition_unavailable(ds, lays, whole)
    assert ds.fic_files_used() == []            # checks are not reads


def test_composition_punkst_roi_equals_molecule_table(run_ds, monkeypatch):
    ds = run_ds
    reg, _ = _cache_box(ds)
    _no_tools(monkeypatch)
    lays = laymod.resolve_many(ds, "t12-f3")
    comp = S.composition_punkst(ds, lays, [reg])
    df = M.load_molecules(ds, bbox=BOX, layers="t12-f3", source="fic")
    ref = S.composition(ds, df, "t12-f3")
    assert comp["mass"].tolist() == pytest.approx(ref["mass"].tolist(), rel=1e-6)   # the table's P are float32
    assert comp["fraction"].tolist() == pytest.approx(ref["fraction"].tolist())
    assert comp["coverage"].iloc[0] == pytest.approx(ref["coverage"].iloc[0]) == pytest.approx(1.0)
    assert comp["total_count"].iloc[0] == 2 and comp["n_molecules"].isna().all()
    assert list(comp.columns) == list(ref.columns)
    assert comp.attrs["n_genes"] == {"bbox": 2} and comp.attrs["sources"] == {"t12-f3": "punkst prob-dot"}
    rec = ds.provenance_record(route="fic")
    assert {"fic/samples/rep1/rep1.tiled", "fic/samples/rep1/rep1.t12_f3_pixel"} <= set(rec["fic_files"])


def test_composition_punkst_whole_sample(run_ds, monkeypatch):
    """Whole Sample: prob-dot on the run's own .bin (no extract), the total from <s>.tiled.features.tsv; a '-cell'
    layer next to it sends the whole command to the molecule table (None here)."""
    ds = run_ds
    (reg,) = M.regions()
    d = reg.dir(ds)
    (d / "fic.probdot.t12-f3-pixel.marginal.tsv").write_text("#K\tSum\n0\t1.2e+01\n2\t3.0e+00\n")
    (d / "fic.probdot.t12-f3-pixel.joint.tsv").write_text("")
    RUN.stamp_fic_caches(d, ds)
    _no_tools(monkeypatch)
    comp = S.composition_punkst(ds, laymod.resolve_many(ds, "t12-f3"), [reg])
    a = comp.set_index("K")
    assert a["mass"].tolist() == [12.0, 0.0, 3.0] and a["total_count"].iloc[0] == 30   # features: 10 + 20
    assert a["coverage"].iloc[0] == pytest.approx(0.5) and a["fraction"].tolist() == pytest.approx([.8, 0, .2])
    assert comp.attrs["n_genes"] == {"all": 2} and comp.attrs["sources"] == {"t12-f3": "punkst prob-dot"}
    assert any(f.endswith("rep1.tiled.features.tsv") for f in comp.attrs["files"])
    assert S.composition_punkst(ds, laymod.resolve_many(ds, "t12-f3,seg-cell"), [reg]) is None


# ---------------------------------------------------------------- the composition command

def test_composition_command_routes(run_ds, run_root, run_json, tmp_path, monkeypatch):
    _cache_box(run_ds)
    _no_tools(monkeypatch)
    out = tmp_path / "out" / "c"
    code, p = run_json("composition", "-d", str(run_root), "--bbox", ",".join(map(str, BOX)), "-l", "t12-f3",
                       "-o", str(out))
    assert code == 0, p
    r = p["result"]
    assert r["route"] == "fic" and r["method"] == "punkst tile-op --prob-dot marginals"
    prov = json.loads((tmp_path / "out" / "c.composition.provenance.json").read_text())
    assert prov["inputs"]["route"] == "fic" and prov["inputs"]["dataset"]["input_kind"] == "local-run"
    assert prov["inputs"]["dataset"]["route"] == "fic" and prov["params"]["source"] == "auto"
    assert "fic/samples/rep1/rep1.t12_f3_pixel" in prov["inputs"]["dataset"]["fic_files"]
    fast = pd.read_csv(f"{out}.composition.tsv", sep="\t")
    # --from-molecules: the same masses from the molecule table, with n_molecules
    code, p = run_json("composition", "-d", str(run_root), "--bbox", ",".join(map(str, BOX)), "-l", "t12-f3",
                       "--from-molecules", "-o", str(out) + "m")
    assert code == 0 and p["result"]["method"] == "molecule table" and p["result"]["route"] == "fic"
    slow = pd.read_csv(f"{out}m.composition.tsv", sep="\t")
    assert fast["mass"].tolist() == pytest.approx(slow["mass"].tolist(), rel=1e-6)
    assert fast["n_molecules"].isna().all() and slow["n_molecules"].tolist() == [1, 1, 0]
    # --top-factors works on the prob-dot table (n_genes from the tiled extract)
    code, p = run_json("composition", "-d", str(run_root), "--bbox", ",".join(map(str, BOX)), "-l", "t12-f3",
                       "--top-factors", "2", "-o", str(out) + "t")
    assert code == 0 and p["result"]["top_factors"][0]["n_genes"] == 2
    # --source pmtiles never takes the fic files; a fic-only Layer then exits 4
    code, p = run_json("composition", "-d", str(run_root), "-l", "t12-f3-res1", "--source", "pmtiles",
                       "-o", str(out) + "x")
    assert code == 4 and "local FICTURE2 output" in p["message"]


def test_source_fic_on_a_local_catalog_exits_4(run_root):
    """A Catalog opened on its own (no Run directory): pmtiles only; --source fic exits 4 saying why."""
    from cartoagent.dataset import Dataset
    ds = Dataset(None, str(run_root / "cartl" / "samples" / "rep1" / "catalog.yaml"), run=False)
    assert ds.access["mode"] == "local-catalog"
    assert M.choose_source(ds, laymod.resolve_many(ds, "t12-f3"), "auto") == "pmtiles"
    with pytest.raises(UserFixableError, match="source 'fic' is not available"):
        M.choose_source(ds, laymod.resolve_many(ds, "t12-f3"), "fic")


# ---------------------------------------------------------------- load_for / provenance

def test_load_for_records_route_and_run_files(run_ds, monkeypatch):
    _cache_box(run_ds)
    _no_tools(monkeypatch)
    args = SimpleNamespace(roi=[], bbox=",".join(map(str, BOX)), genes=None, refresh=False, source="auto")
    ds, df, inputs = S.load_for(args, "t12-f3", ds=run_ds)
    assert df.attrs["route"] == "fic" and inputs["route"] == "fic" and len(df) == 2
    rec = inputs["dataset"]
    assert rec["route"] == "fic" and rec["input_kind"] == "local-run" and rec["fic_sample"] == "rep1"
    assert rec["catalog"] == "cartl/samples/rep1/catalog.yaml" and rec["name"] == ds.name
    assert "fic/samples/rep1/rep1.tiled" in rec["fic_files"]
    assert inputs["rois"][0]["name"] == "bbox" and inputs["rois"][0]["area_um2"] == pytest.approx(1800)
    with pytest.raises(UserFixableError, match="exist only in the local FICTURE2 output"):
        S.load_for(args, "t12-f3-res1", ds=run_ds, source="pmtiles")


def test_dataset_record_of_a_stand_in():
    rec = S.dataset_record(SimpleNamespace(name="x", id="x-id", sample="s", catalog_url="c.yaml"), "pmtiles")
    assert rec == {"name": "x", "id": "x-id", "sample": "s", "catalog": "c.yaml", "route": "pmtiles"}
    with pytest.raises(ValueError):
        S.dataset_inputs(SimpleNamespace(name="x", provenance_record=lambda route, files: (_ for _ in ()).throw(
            ValueError(route))), "auto")


# ---------------------------------------------------------------- markers pseudobulk cache

def test_markers_pseudobulk_cache_keyed_on_route(run_ds, monkeypatch):
    from cartoagent.commands import markers as MK
    ds = run_ds
    ly = laymod.resolve(ds, "t12-f3")
    calls = []

    def fake_decode(ds_, layer, bbox=None, rois=None, refresh=False, source="auto"):
        calls.append(source)
        df = pd.DataFrame({"x": [1.0, 2.0], "y": [1.0, 1.0], "gene": ["NPHS1", "UMOD"], "count": [1, 1],
                           "roi": ["r", "r"], "t12-f3_K1": [0, 1], "t12-f3_P1": [1.0, 0.5], "t12-f3_K2": [-1, 2],
                           "t12-f3_P2": [0.0, 0.5], "t12-f3_K3": [-1, -1], "t12-f3_P3": [0.0, 0.0]})
        df.attrs.update(route=source, rows="molecules")
        return df

    monkeypatch.setattr(M, "load_decode", fake_decode)
    pb = MK.pseudobulk(ds, ly, None)
    assert calls == ["fic"] and pb.attrs["route"] == "fic" and pb.attrs["rows"] == "molecules"
    assert pb.attrs["cache"].endswith("/all/pseudobulk.t12-f3.fic.tsv")
    meta = Path(pb.attrs["cache"]).with_suffix(".json")
    old = json.loads(meta.read_text())
    meta.write_text(json.dumps(dict(old, rows="decoded")) + "\n")   # a cache from the old .bin dump path
    MK.pseudobulk(ds, ly, None)                            # is rebuilt from the molecule table
    assert calls == ["fic", "fic"] and json.loads(meta.read_text())["rows"] == "molecules"
    calls.pop()
    assert pb.loc["UMOD", 1] == 0.5 and pb.loc["UMOD", 2] == 0.5 and pb.loc["NPHS1", 0] == 1.0
    again = MK.pseudobulk(ds, ly, None)                    # cached: no second read
    assert calls == ["fic"] and again.attrs["coverage"] == pytest.approx(1.0) and again.equals(pb)
    assert "fic/samples/rep1/rep1.t12_f3_pixel" in ds.provenance_record(route="fic")["fic_files"]
    MK.pseudobulk(ds, ly, None, source="pmtiles")          # another Route: its own cache file
    assert calls == ["fic", "pmtiles"]
    MK.pseudobulk(ds, ly, None, refresh=True)
    assert calls == ["fic", "pmtiles", "fic"]


# ---------------------------------------------------------------- annotate evidence kinds, pooled crosstab

def _fake_routes(monkeypatch, routes):
    def choose(ds, layers=None, source="auto"):
        r = routes[ds.sample]
        if source == "fic" and r != "fic":
            raise UserFixableError("source 'fic' is not available: test")
        return r if source == "auto" else source
    monkeypatch.setattr(M, "choose_source", choose)
    monkeypatch.setattr(laymod, "resolve", lambda ds, lid: lid)


def test_annotate_sample_kinds(monkeypatch):
    from cartoagent.annotate import evidence as E
    assert "fic" in E.SAMPLE_SOURCES
    dss = {s: SimpleNamespace(sample=s) for s in ("a", "b")}
    _fake_routes(monkeypatch, {"a": "fic", "b": "fic"})
    assert E._molecule_kind(dss, "t12-f3", "auto") == "fic"
    assert E._sample_kind(dss, "t12-f3", "lda", "fic") == "fic"
    assert E._sample_kind(dss, "t12-f3", "lda", "pmtiles") == "pmtiles"
    _fake_routes(monkeypatch, {"a": "fic", "b": "pmtiles"})
    assert E._molecule_kind(dss, "t12-f3", "auto") == "pmtiles"     # never mixed
    with pytest.raises(UserFixableError, match="not available"):
        E._sample_kind(dss, "t12-f3", "lda", "fic")
    monkeypatch.setattr(E, "published_sample_profile", lambda d, m, f: None if d.sample == "b" else "post.tsv")
    _fake_routes(monkeypatch, {"a": "fic", "b": "fic"})
    assert E._sample_kind(dss, "t12-f3", "lda", "auto") == "fic"     # a Sample without post: molecules, fic
    # ... on the command's --source Route: --source pmtiles keeps every per-Sample profile on PMTiles
    assert E._sample_kind(dss, "t12-f3", "lda", "auto", source="pmtiles") == "pmtiles"
    with pytest.raises(UserFixableError, match="contradicts --source pmtiles"):
        E._sample_kind(dss, "t12-f3", "lda", "fic", source="pmtiles")
    monkeypatch.setattr(E, "published_sample_profile", lambda d, m, f: "post.tsv")
    assert E._sample_kind(dss, "t12-f3", "lda", "auto") == "pixel"


def test_pooled_crosstab_one_route(monkeypatch):
    from cartoagent.commands import crosstab as CT
    dss = [SimpleNamespace(sample=s) for s in ("a", "b")]
    _fake_routes(monkeypatch, {"a": "fic", "b": "fic"})
    assert CT.pooled_route(dss, [[], []], "auto") == "fic"
    _fake_routes(monkeypatch, {"a": "fic", "b": "pmtiles"})
    assert CT.pooled_route(dss, [[], []], "auto") == "pmtiles"
    with pytest.raises(UserFixableError):
        CT.pooled_route(dss, [[], []], "fic")


def test_index_topk_reader(tmp_path):
    (tmp_path / "a.index").write_bytes(_header(0x30041, 3))
    (tmp_path / "b.index").write_bytes(_header(0x30041, (1 << 31) | (2 << 16) | 6))
    (tmp_path / "c.index").write_bytes(b"XITSKNUP")
    assert S._bin_topk(tmp_path / "a") == 3 and S._bin_topk(tmp_path / "b") == 6
    assert S._bin_topk(tmp_path / "c") is None and S._bin_topk(tmp_path / "missing") is None
    (tmp_path / "f.tsv").write_text("gene\tcount\nA\t3\nB\t0\nC\t2.5\n")
    total, genes = S._features_total(tmp_path / "f.tsv")
    assert np.isclose(total, 5.5) and genes == 2
