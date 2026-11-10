"""The local FICTURE2 route's data side (ADR 0010): Run directory discovery, Sample mapping, manifest rebasing,
punkst index headers, Access modes, the public copy and provenance_record. Offline, on the synthetic Run directory
tests/data/run (helpers/run.py); no punkst needed."""

import json
import os
import shutil
import struct

import pytest
import yaml

from helpers import run as RUN

from cartoagent import dataset as D
from cartoagent import fic, lambda_handler
from cartoagent.errors import AmbiguousError, UserFixableError


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Offline, an isolated cache, an empty CartoStore index folder, no Runbook, not in Lambda."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API",
              "CARTOAGENT_S3_REGION"):
        monkeypatch.delenv(v, raising=False)
    D._read_metainfo.cache_clear()   # the public copy's metainfo is keyed by its (shared) s3:// folder
    yield tmp_path
    D._read_metainfo.cache_clear()


@pytest.fixture
def run(env):
    return RUN.copy_run(env)


def _forms(root):
    return [root, root / "cartl", root / "cartl" / "samples" / "rep1",
            root / "cartl" / "samples" / "rep1" / "catalog.yaml", root / "fic"]


# ---------------------------------------------------------------- discovery

def test_find_run_from_every_form(run):
    for p in _forms(run) + [run / "fic" / "samples" / "rep1"]:
        assert fic.find_run(p) == run.absolute(), p
    assert fic.find_run(run / "custom") is None          # an extra folder of the run is not the run
    assert fic.fic_samples(run) == ["rep1"]
    cats, multi = fic.local_catalogs(run)
    assert multi is None and list(cats) == ["rep1"]


def test_open_every_form_same_dataset(run):
    seen = set()
    for p in _forms(run):
        ds = D.open_dataset(str(p))
        assert ds.access["mode"] == "local-run" and ds.fic_sample == "rep1" and ds.sample == "toy-run"
        assert ds.access["fic"] and ds.access["catalog_local"] and ds.run_root == run.absolute()
        seen.add(ds.catalog_url)
    assert len(seen) == 1 and seen.pop().endswith("cartl/samples/rep1/catalog.yaml")
    ds = D.open_dataset(str(run), sample="rep1")          # the fic Sample name selects the one Sample too
    assert ds.sample == "toy-run"
    res = D.resolve_ref(str(run))
    assert res["kind"] == "run" and res["run"]["sample_map"] == {"": "rep1"}


def test_catalog_elsewhere_in_run_is_local_catalog(run):
    shutil.copytree(run / "cartl" / "samples" / "rep1", run / "custom" / "cat")
    ds = D.open_dataset(str(run / "custom" / "cat"))
    assert ds.access["mode"] == "local-catalog" and ds.fic is None and ds.fic_sample is None
    assert ds.pixel_decode("t12-f3") is None and ds.tiled_prefix() is None


def test_empty_dir_and_nested_fic(env, run):
    (env / "empty").mkdir()
    with pytest.raises(UserFixableError, match="no catalog.yaml, multi-catalog.yaml or fic/samples here"):
        D.open_dataset(str(env / "empty"))
    outer = env / "outer"
    outer.mkdir()
    shutil.copytree(run, outer / "fic")                     # <outer>/fic/fic/samples, <outer>/fic/cartl
    with pytest.raises(UserFixableError, match=r"FICTURE2 output is at .*outer/fic/fic; pass -d .*outer/fic"):
        D.open_dataset(str(outer))
    ds = D.open_dataset(str(outer / "fic"))
    assert ds.access["mode"] == "local-run" and ds.fic_sample == "rep1"


# ---------------------------------------------------------------- Sample mapping

def test_match_samples():
    assert fic.match_samples(["rep1"], ["rep1"]) == {"rep1": "rep1"}
    assert fic.match_samples(["multi-igan", "x"], ["igan", "nd"]) == {"multi-igan": "igan", "x": None}
    assert fic.match_samples([None], ["rep1"]) == {None: "rep1"}
    assert fic.match_samples([None], []) == {None: None}
    with pytest.raises(AmbiguousError) as e:
        fic.match_samples(["m-a-b"], ["b", "a-b"])
    assert sorted(e.value.choices) == ["a-b", "b"]
    with pytest.raises(AmbiguousError):
        fic.match_samples([None], ["rep1", "rep2"])


def test_sampleless_catalog_maps_to_fic_sample(run):
    cart = run / "cartl"
    for f in (cart / "samples" / "rep1").iterdir():
        f.rename(cart / f.name)
    shutil.rmtree(cart / "samples")
    cats, _ = fic.local_catalogs(run)
    assert list(cats) == [None]
    ds = D.open_dataset(str(run))
    assert ds.sample == "toy-run" and ds.fic_sample == "rep1"   # never a fake Sample named 'cartl'
    shutil.copytree(run / "fic" / "samples" / "rep1", run / "fic" / "samples" / "rep2")
    (run / "fic" / "samples" / "rep2" / "ficture.params.json").write_text(
        (run / "fic" / "samples" / "rep1" / "ficture.params.json").read_text())
    with pytest.raises(AmbiguousError) as e:
        D.open_dataset(str(run))
    assert e.value.choices == ["rep1", "rep2"]
    assert D.open_dataset(str(run), sample="rep2").fic_sample == "rep2"


def test_several_cartl_catalogs_ask(run):
    shutil.copytree(run / "cartl" / "samples" / "rep1", run / "cartl" / "samples" / "rep2")
    with pytest.raises(AmbiguousError) as e:
        D.open_dataset(str(run))
    assert e.value.choices == ["rep1", "rep2"]
    ds = D.open_dataset(str(run / "cartl" / "samples" / "rep2"))
    assert ds.fic_sample is None and ds.fic is None              # rep2 has no FICTURE2 output
    assert D.open_dataset(str(run), sample="rep1").fic_sample == "rep1"


# ---------------------------------------------------------------- FicSample

def test_rebase(run, tmp_path):
    fs = fic.FicSample(run, "rep1")
    pre = "cartostore/2026_05/c/toy-run/fic/samples/rep1/rep1.t12_f3_pixel"
    assert fs.rebase(pre) == run / "fic" / "samples" / "rep1" / "rep1.t12_f3_pixel"   # a prefix of files
    assert fs.rebase("/net/elsewhere/x/fic/t12_f3.model.tsv") == run / "fic" / "t12_f3.model.tsv"
    assert fs.rebase("/net/a/fic/fic/samples/rep1/rep1.tiled") == run / "fic" / "samples" / "rep1" / "rep1.tiled"
    existing = str(run / "fic" / "t12_f3.model.tsv")
    assert fs.rebase(existing) == run / "fic" / "t12_f3.model.tsv"           # an existing absolute path is kept
    assert fs.rebase("t12_f3.model.tsv") == run / "fic" / "t12_f3.model.tsv"
    assert fs.rebase("") is None
    # a run whose own path holds '/fic/': the last '/fic/' whose rest exists wins, absolute paths are kept
    deep = RUN.copy_run(tmp_path / "fic", "run")
    fd = fic.FicSample(deep, "rep1")
    p = str(deep / "fic" / "samples" / "rep1" / "rep1.tiled")
    assert fd.rebase(p) == deep / "fic" / "samples" / "rep1" / "rep1.tiled"
    assert fd.rebase("/elsewhere" + p) == deep / "fic" / "samples" / "rep1" / "rep1.tiled"


def test_ficsample_files(run):
    fs = fic.FicSample(run, "rep1")
    s = run / "fic" / "samples" / "rep1"
    assert fs.models() == ["t12-f3", "seg"] and fs.is_cell("seg") and not fs.multi
    decs = fs.decodes("t12-f3")
    assert [d["layer"] for d in decs] == ["t12-f3", "t12-f3-res1"] and all(d["available"] for d in decs)
    assert fs.pixel_decode("t12_f3") == s / "rep1.t12_f3_pixel"
    assert fs.pixel_decode("t12-f3", layer="t12-f3-res1") == s / "rep1.t12_f3_res1"
    assert fs.pixel_decode("seg") == s / "rep1.seg.pixel"
    assert fs.tiled_prefix() == s / "rep1.tiled"
    assert fs.hex_results("t12-f3") == s / "rep1.t12_f3.results.tsv.gz"
    assert fs.cluster_path("seg") == s / "rep1.seg.leiden.tsv.gz"
    assert fs.cell_xy("seg") == s / "rep1.seg.leiden.xy.tsv.gz"
    assert fs.sptsv_prefix("seg") == s / "rep1.seg.sptsv"
    assert fs.hex_units(12) == {"txt": s / "rep1.hex_12.txt", "json": s / "rep1.hex_12.json"}
    assert fs.hex_units(18) is None
    assert fs.model_tsv("t12-f3") == run / "fic" / "t12_f3.model.tsv"
    assert fs.model_tsv("seg") == run / "fic" / "seg.leiden.pseudobulk.tsv"
    assert fs.table("t12-f3", "info", level="sample") == s / "rep1.t12_f3_pixel.factor.info.tsv"
    assert fs.features() == s / "rep1.tiled.features.tsv"
    assert fs.coord_range() == {"xmin": 0.2, "ymin": 0.1, "xmax": 99.6, "ymax": 49.7}
    (s / "rep1.t12_f3_res1.bin").unlink()
    assert fs.pixel_decode("t12-f3", layer="t12-f3-res1") is None


def test_stem_spellings(run):
    fs = fic.FicSample(run, "rep1")
    assert fs.stem("t12-f3") == "t12_f3"
    assert fs.stem("sc-level2") == "sc_level2"                   # nothing on disk: the underscore form
    (run / "fic" / "sc-level2.model.tsv").write_text("gene\t0\n")
    assert fs.stem("sc-level2") == "sc-level2"                   # only the hyphen form exists
    (run / "fic" / "samples" / "rep1" / "rep1.t12-f9_pixel.index").write_bytes(b"")
    assert fs.stem("t12_f9") == "t12-f9"


def test_index_header(run, tmp_path):
    s = run / "fic" / "samples" / "rep1"
    sm = fic.index_info(s / "rep1.t12_f3_pixel")
    assert sm == {"mode": 0x30041, "k": 3, "binary": True, "single_molecule": True, "three_d": False}
    assert fic.is_single_molecule(s / "rep1.t12_f3_pixel.index")
    assert not fic.is_single_molecule(s / "rep1.t12_f3_res1") and fic.index_info(s / "rep1.t12_f3_res1")["k"] == 3
    p = tmp_path / "three.index"
    p.write_bytes(b"XITSKNUP" + struct.pack("<I", 0x30051))
    assert fic.is_3d(p)
    (tmp_path / "bad.index").write_bytes(b"NOTPUNKST" + bytes(8))
    with pytest.raises(UserFixableError, match="not a punkst index"):
        fic.index_mode(tmp_path / "bad")


# ---------------------------------------------------------------- Dataset hooks

def test_dataset_hooks_and_layers(run):
    ds = D.open_dataset(str(run))
    s = run / "fic" / "samples" / "rep1"
    assert ds.layer_ids() == ["t12-f3", "seg", "seg-cell", "t12-f3-res1"]
    e = ds.entry("t12-f3-res1")
    assert e["extra_of"] == "t12-f3" and e["local_only"] and not ds.entry("t12-f3")["local_only"]
    assert ds.pixel_decode("t12-f3") == s / "rep1.t12_f3_pixel"
    assert ds.pixel_decode("t12-f3-res1") == s / "rep1.t12_f3_res1"
    assert ds.pixel_decode("seg") == s / "rep1.seg.pixel"
    assert ds.tiled_prefix() == s / "rep1.tiled" and ds.hex_results("t12-f3-res1") == s / "rep1.t12_f3.results.tsv.gz"
    assert ds.cell_clusters("seg") == s / "rep1.seg.leiden.tsv.gz" and ds.cell_xy() == s / "rep1.seg.leiden.xy.tsv.gz"
    assert ds.sptsv_prefix() == s / "rep1.seg.sptsv" and ds.hex_units(12)["txt"] == s / "rep1.hex_12.txt"
    # a further decode reads its model's fit tables and its own per-Sample tables
    assert ds.model_matrix("t12-f3-res1").equals(ds.model_matrix("t12-f3")) and ds.n_factors("t12-f3-res1") == 3
    assert ds.info("t12-f3-res1", level="sample")["TopGene_pval"].tolist() == ["UMOD"]
    assert ds.info("t12-f3", level="sample")["TopGene_pval"].tolist() == ["NPHS1"]   # fic: the Catalog has none
    used = ds.fic_files_used()
    assert str(s / "rep1.t12_f3_pixel") in used and str(s / "rep1.tiled") in used
    m = {x["id"]: x for x in ds.models()}
    assert m["t12-f3-res1"]["local_only"] and m["t12-f3-res1"]["extra_of"] == "t12-f3"


def test_catalog_decode_id_picks_main_decode(run):
    """cartloader's Catalog keeps the LAST decode_params entry of a model with several: the model's Layer reads
    that decode on the fic route too, and the other decode is the local-only further Layer."""
    cp = run / "cartl" / "samples" / "rep1" / "catalog.yaml"
    cp.write_text(cp.read_text().replace("decode_id: t12-f3-pixel", "decode_id: t12-f3-res1"))
    ds = D.open_dataset(str(run))
    s = run / "fic" / "samples" / "rep1"
    assert ds.entry("t12-f3")["decode_id"] == "t12-f3-res1" and not ds.entry("t12-f3")["local_only"]
    assert ds.pixel_decode("t12-f3") == s / "rep1.t12_f3_res1"
    e = ds.entry("t12-f3-d0")   # decode_params[0] is '<m>_pixel': '<m>-pixel' would name the model itself
    assert e["extra_of"] == "t12-f3" and e["local_only"] and e["decode_id"] == "t12-f3-d0"
    assert ds.pixel_decode("t12-f3-d0") == s / "rep1.t12_f3_pixel"
    assert "t12-f3-res1" not in ds.layer_ids()
    assert ds.info("t12-f3-d0", level="sample")["TopGene_pval"].tolist() == ["NPHS1"]
    fs = fic.FicSample(run, "rep1")
    assert [d["layer"] for d in fs.decodes("t12-f3", main="t12-f3-res1")] == ["t12-f3", "t12-f3-d0"]
    assert [d["layer"] for d in fs.decodes("t12-f3", main="nope")] == ["t12-f3", "t12-f3-res1"]


def test_fic_sample_path_picks_its_catalog(run):
    """-d <run>/fic/samples/<s> opens that Sample's Catalog; a fic Sample with no cartl Catalog (a partial cartl/)
    exits 4 instead of silently opening the other Sample."""
    src, dst = run / "fic" / "samples" / "rep1", run / "fic" / "samples" / "rep2"
    shutil.copytree(src, dst)
    assert D.open_dataset(str(src)).fic_sample == "rep1"
    with pytest.raises(UserFixableError, match="fic/samples/rep2 has no Catalog"):
        D.open_dataset(str(dst))
    with pytest.raises(UserFixableError, match="--sample is rep2"):
        D.open_dataset(str(src), sample="rep2")
    shutil.copytree(run / "cartl" / "samples" / "rep1", run / "cartl" / "samples" / "rep2")
    ds = D.open_dataset(str(dst))
    assert ds.fic_sample == "rep2" and ds.catalog_url.endswith("cartl/samples/rep2/catalog.yaml")


def test_lambda_forces_fic_off(run, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_LAMBDA", "1")
    ds = D.open_dataset(str(run))
    assert ds.fic is None and ds.fic_sample == "rep1"
    assert ds.access["lambda"] and not ds.access["fic"] and ds.access["mode"] == "local-run"
    assert ds.pixel_decode("t12-f3") is None and ds.tiled_prefix() is None and "t12-f3-res1" not in ds.layer_ids()
    assert ds.capabilities()["routes"] == ["pmtiles"]


def test_lambda_handler_sets_and_restores(run, monkeypatch, tmp_path):
    monkeypatch.setattr(lambda_handler, "WORKDIR", str(tmp_path / "work"))
    monkeypatch.chdir(tmp_path)
    out = lambda_handler.handler({"command": "info", "args": ["-d", str(run)]})
    assert out["ok"], out
    acc = out["result"]["access"]
    assert acc["lambda"] is True and acc["fic"] is False
    assert "CARTOAGENT_LAMBDA" not in os.environ


# ---------------------------------------------------------------- Access, public copy, provenance

def test_describe_without_public_copy(run):
    ds = D.open_dataset(str(run))
    assert "mode=local-run fic=yes browser=?" in repr(ds)
    d = ds.describe()                                       # offline, no index: no public copy, opening still works
    assert d["mode"] == "local-run" and d["fic_sample"] == "rep1" and d["cartoscope_uri"] is None
    assert d["capabilities"]["routes"] == ["fic", "pmtiles"] and d["capabilities"]["browser"] is False
    assert d["capabilities"]["local_only_layers"] == ["t12-f3-res1"]
    assert d["access"]["public_copy"] is None and d["access"]["public_copy_checked"]
    assert "index" in d["access"]["public_copy_problem"] or "metainfo" in d["access"]["public_copy_problem"]
    assert d["assets"]["fic"]["decodes"]["t12-f3-res1"].endswith("rep1.t12_f3_res1")
    assert "browser=no" in repr(ds)
    with pytest.raises(UserFixableError, match="no verified public copy"):
        ds.public_copy(require=True)


def test_public_copy_by_metainfo(env, run):
    RUN.seed_public_copy(env / "cache", run)
    ds = D.open_dataset(str(run))
    t = ds.public_copy()
    assert t["matched_by"] == "metainfo" and t["id"] == "toy-run" and t["catalog_url"] == RUN.PUBLIC_COPY_URL
    c = t["checks"]
    assert c["id"]["ok"] and c["models"]["ok"] and c["bbox"]["ok"] and c["sha256"]["ok"]
    assert c["models"]["local_only"] == ["t12-f3-res1"]        # refused in the browser by a later check
    assert ds.access["browser"] and ds.access["launch_from"] == "public_copy"
    assert t["cartoscope_uri"] == "s3%2Ftoybucket%2Ftoy-collection%2Ftoy-run"
    assert ds.describe()["capabilities"]["browser"] == "public_copy" and "browser=public_copy" in repr(ds)


def test_public_copy_checks_fail(env, run):
    RUN.seed_public_copy(env / "cache", run, size={"xmin": "0.2", "ymin": "0.1", "xmax": "101.5", "ymax": "50.5"})
    assert D.open_dataset(str(run)).public_copy()   # a slightly larger public copy bbox is accepted (rounded sizes)
    D._read_metainfo.cache_clear()
    RUN.seed_public_copy(env / "cache", run, size={"xmin": "0.2", "ymin": "0.1", "xmax": "400", "ymax": "49.7"})
    ds = D.open_dataset(str(run))   # ... a much larger one is not: the local run would be a crop of it
    assert ds.public_copy() is None and "beyond the local" in ds.access["public_copy_problem"]
    D._read_metainfo.cache_clear()
    RUN.seed_public_copy(env / "cache", run, size={"xmin": "5", "ymin": "0.1", "xmax": "99.6", "ymax": "49.7"})
    ds = D.open_dataset(str(run))
    assert ds.public_copy() is None and "µm outside the public copy" in ds.access["public_copy_problem"]
    with pytest.raises(UserFixableError, match="outside the public copy"):
        ds.public_copy(require=True)
    D._read_metainfo.cache_clear()
    RUN.seed_public_copy(env / "cache", run,
                         catalog_text=(run / "cartl/samples/rep1/catalog.yaml").read_text() + "\n# x\n")
    ds = D.open_dataset(str(run))
    assert ds.public_copy() is None and "sha256" in ds.access["public_copy_problem"]


def test_public_copy_bbox_is_two_sided():
    """The local bbox may reach 1 µm outside the public copy's, and the public copy's only a rounding margin beyond the
    local one: a cropped local run with the same id is not verified (review finding)."""
    big = (4.71, 6.53, 1835.01, 7951.81)
    c, probs = D.public_copy_checks(["x"], ["x"], ["m"], ["m"], (100, 100, 200, 200), big)
    assert c["bbox"]["ok"] is False and any("beyond the local" in p for p in probs)
    c, probs = D.public_copy_checks(["x"], ["x"], ["m"], ["m"], (4.9, 6.6, 1833.2, 7950.0), big)   # rounded up ~1.9 µm
    assert c["bbox"]["ok"] and not probs


def test_public_copy_checks_the_fic_output(env, run):
    """local-run: the public copy must match the FICTURE2 output the analysis reads, not only the cartl/ copy (which may
    come from the public copy itself)."""
    RUN.seed_public_copy(env / "cache", run)
    (run / "fic" / "samples" / "rep1" / "rep1.tiled.coord_range.tsv").write_text(
        "xmin\t0.2\nxmax\t20\nymin\t0.1\nymax\t10\n")
    ds = D.open_dataset(str(run))
    assert ds.public_copy() is None and "FICTURE2 output" in ds.access["public_copy_problem"]


def test_public_copy_sha_checked_however_found(env, run):
    """The sha256 the local metainfo records is checked for a public copy found through an Alias `public:` (or the
    index) at another URL too: another build with the same id is refused."""
    RUN.seed_public_copy(env / "cache", run)
    other = env / "cache" / "remote" / "toybucket" / "toy-collection" / "toy-run-v2"
    shutil.copytree(env / "cache" / "remote" / "toybucket" / "toy-collection" / "toy-run", other)
    (other / "catalog.yaml").write_text((other / "catalog.yaml").read_text() + "\n# another build\n")
    ds = D.open_dataset(str(run))
    ds._public_hint = "s3://toybucket/toy-collection/toy-run-v2/catalog.yaml"
    t = ds.public_copy()
    assert t is not None and t["matched_by"] == "metainfo"          # the alias failed on its sha256
    meta = run / "cartl" / "samples" / "rep1" / "metainfo.yaml"
    m = yaml.safe_load(meta.read_text())
    m["source"]["catalog"] = "s3://toybucket/elsewhere/catalog.yaml"
    meta.write_text(yaml.safe_dump(m))
    D._read_metainfo.cache_clear()
    ds = D.open_dataset(str(run))
    ds._public_hint = "s3://toybucket/toy-collection/toy-run-v2/catalog.yaml"
    assert ds.public_copy() is None and "sha256" in ds.access["public_copy_problem"]


def test_bare_id_shadowed_by_run_directory_asks(env, monkeypatch):
    """A bare CartoStore id that is also a Run directory under the current folder exits 3 (a CartoStore id means
    the public Catalog); ./<name> opens the local run."""
    RUN.copy_run(env, RUN.PUBLIC_COPY_ID)
    RUN.seed_public_copy(env / "cache", env / RUN.PUBLIC_COPY_ID)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(RUN.write_index(env / "metadb")))
    monkeypatch.chdir(env)
    with pytest.raises(AmbiguousError) as e:
        D.open_dataset(RUN.PUBLIC_COPY_ID)
    assert e.value.choices[0] == f"./{RUN.PUBLIC_COPY_ID}" and e.value.choices[1].startswith("s3://toybucket/")
    assert D.open_dataset(f"./{RUN.PUBLIC_COPY_ID}").access["mode"] == "local-run"
    assert D.open_dataset(e.value.choices[1]).access["mode"] == "remote"


def test_public_copy_by_index_id(env, run, monkeypatch):
    meta = run / "cartl" / "samples" / "rep1" / "metainfo.yaml"
    m = yaml.safe_load(meta.read_text())
    m.pop("source")
    meta.write_text(yaml.safe_dump(m))
    RUN.seed_public_copy(env / "cache", run)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(RUN.write_index(env / "metadb")))
    t = D.open_dataset(str(run)).public_copy()
    assert t["matched_by"] == "index-id" and t["checks"]["sha256"]["ok"] is None


def test_remote_mode(env, run):
    RUN.seed_public_copy(env / "cache", run)
    ds = D.open_dataset(RUN.PUBLIC_COPY_URL)
    a = ds.access
    assert a["mode"] == "remote" and a["browser"] and a["launch_from"] == "self" and not a["fic"]
    assert ds.public_copy() is None and ds.pixel_decode("t12-f3") is None and ds.fic_sample is None
    rec = ds.provenance_record(route="pmtiles")
    assert rec["input_kind"] == "remote" and rec["catalog"] == RUN.PUBLIC_COPY_URL and rec["fic_files"] == []


def test_provenance_record(run):
    ds = D.open_dataset(str(run))
    with pytest.raises(ValueError):
        ds.provenance_record(route="auto")
    rec = ds.provenance_record()
    assert rec["input_kind"] == "local-run" and rec["fic_sample"] == "rep1" and rec["route"] is None
    assert rec["catalog"] == "cartl/samples/rep1/catalog.yaml" and rec["run_root"] == str(run.absolute())
    assert rec["fic_files"] == [] and list(rec["fingerprint"]) == ["cartl/samples/rep1/catalog.yaml"]
    # lazy: not looked up, which is not "no public copy"
    assert rec["public_copy"] is None and rec["public_copy_checked"] is False
    assert ds.pixel_decode("t12-f3", record=False) is not None and ds.tiled_prefix(record=False) is not None
    assert ds.fic_files_used() == []                         # a check is not a read
    ds.pixel_decode("t12-f3")
    ds.tiled_prefix()
    rec = ds.provenance_record(route="fic", files=[run / "fic" / "t12_f3.model.tsv"])
    assert rec["route"] == "fic"
    assert rec["fic_files"][:2] == ["fic/samples/rep1/ficture.params.json", "fic/samples/rep1/ficture.seg.params.json"]
    fp = rec["fingerprint"]
    assert "sha256" in fp["fic/samples/rep1/ficture.params.json"] and "sha256" in fp["fic/t12_f3.model.tsv"]
    assert set(fp["fic/samples/rep1/rep1.t12_f3_pixel.bin"]) == {"size", "mtime"}
    assert set(fp["fic/samples/rep1/rep1.tiled.tsv"]) == {"size", "mtime"}
    json.dumps(rec)


# ---------------------------------------------------------------- local-fic (no cartl/ Catalog)

def _drop_catalog(run):
    shutil.rmtree(run / "cartl" / "samples")
    (run / "cartl" / "dapi.pmtiles").write_bytes(b"")          # a cartl/ without a catalog counts as absent


def test_local_fic_without_public_copy_exits_4(run):
    _drop_catalog(run)
    with pytest.raises(UserFixableError) as e:
        D.open_dataset(str(run))
    msg = str(e.value)
    assert e.value.exit_code == 4 and "no cartl/ Catalog" in msg and "public:" in msg and "metainfo.yaml" in msg
    assert "toy-run" in msg and "No Catalog is synthesized" in msg


def test_local_fic_with_public_hint(env, run):
    RUN.seed_public_copy(env / "cache", run)
    _drop_catalog(run)
    res = D.resolve_ref(str(run), public=RUN.PUBLIC_COPY_URL)
    assert res["kind"] == "run" and res["catalog"] == RUN.PUBLIC_COPY_URL and res["run"]["catalog_local"] is False
    ds = D.Dataset(None, res["catalog"], run=res["run"])
    a = ds.access
    assert a["mode"] == "local-fic" and a["fic"] and a["launch_from"] == "public_copy" and a["browser"]
    assert a["public_copy"]["matched_by"] == "alias" and a["public_copy"]["checks"]["bbox"]["ok"]
    assert ds.pixel_decode("t12-f3").name == "rep1.t12_f3_pixel" and ds.fic_sample == "rep1"
    assert ds.provenance_record()["input_kind"] == "local-fic"


def test_local_fic_by_index_and_mismatch(env, run, monkeypatch):
    RUN.seed_public_copy(env / "cache", run, size={"xmin": "9", "ymin": "0.1", "xmax": "99.6", "ymax": "49.7"})
    _drop_catalog(run)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(RUN.write_index(env / "metadb")))
    with pytest.raises(UserFixableError, match="does not match the local FICTURE2 output: .*outside the public copy"):
        D.open_dataset(str(run))   # id from the manifests' in_tiled path; the bbox check fails


def test_alias_target(tmp_path, run):
    e = {"ref": None, "local": str(run), "public": RUN.PUBLIC_COPY_URL}
    assert D._alias_target("k", e, tmp_path) == (str(run), RUN.PUBLIC_COPY_URL)
    e = {"ref": None, "local": "missing/run", "public": RUN.PUBLIC_COPY_URL}
    assert D._alias_target("k", e, tmp_path) == (RUN.PUBLIC_COPY_URL, None)
    with pytest.raises(UserFixableError, match="no public: reference"):
        D._alias_target("k", {"ref": None, "local": "missing/run"}, tmp_path)
    assert D._alias_target("k", {"ref": "some-id"}, tmp_path) == ("some-id", None)
