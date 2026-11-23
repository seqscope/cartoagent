"""`cartoagent annotate evidence` and cartoagent.annotate.evidence: cartloader's evidence read from a Catalog.

Offline tests run on synthetic Catalogs (tests/helpers): for each model family the evidence equals what
scheme.build_profiles gives on the same published files, and with --no-extensions every prompt file is exactly
scheme.prompt_text of scheme.build_request(..., ext=None), i.e. cartloader's text. The network tests repeat this on
public CartoStore Catalogs and, when CARTOAGENT_CARTLOADER names a cartloader checkout, against cartloader's own
functions (imported read-only).
"""

import importlib.util
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from cartoagent import runbook as rbmod, tools
from cartoagent.annotate import evidence as E, scheme as S
from helpers.catalogs import make_multi, make_single, model_genes, sample_folders, write_model_tables
from helpers.frames import fake_molecules, patch_loaders

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


def _edit_catalog(folder, model_id, **keys):
    p = Path(folder) / "catalog.yaml"
    cat = yaml.safe_load(p.read_text())
    entry = next(f for f in cat["assets"]["factors"] if (f.get("id") or f.get("model_id")) == model_id)
    for k, v in keys.items():
        if v is None:
            entry.pop(k, None)
        else:
            entry[k] = v
    p.write_text(yaml.safe_dump(cat, sort_keys=False))


@pytest.fixture
def single(env):
    """A single-sample Catalog with an LDA model t12-f6, a cell model cellm and a square model sq016."""
    folder = make_single(env / "data" / "single")
    root = yaml.safe_load((folder / "catalog.yaml").read_text())
    root["title"] = "Toy kidney section"
    (folder / "catalog.yaml").write_text(yaml.safe_dump(root, sort_keys=False))
    genes = model_genes(48)
    write_model_tables(folder, "t12-f6", K=6, genes=genes, seed=1)
    write_model_tables(folder, "cellm", K=4, genes=genes, seed=2)
    _edit_catalog(folder, "cellm", decode_id="cellm", cells_id="cellm",
                  pmtiles={"cells": "seg-cells.pmtiles", "boundaries": "seg-boundaries.pmtiles"})
    write_model_tables(folder, "sq016", K=5, genes=genes, seed=3)
    _edit_catalog(folder, "sq016", decode_id=None, square_id="sq016", kind="square",
                  pmtiles={"boundaries": "seg-boundaries.pmtiles"})
    return folder


def _scheme_requests(matrix_path, de_path, tissue, mode, batch=0, samples=(), sample_paths=None, organism="human"):
    """What scheme (cartloader's port) gives for these files, read independently of the evidence builder."""
    m = S.read_gene_by_factor(matrix_path)
    de = S.read_de(de_path) if de_path else None
    raw = {s["name"]: S.read_gene_by_factor(sample_paths[s["name"]]) for s in samples}
    b = S.build_profiles(m, de, list(samples), raw, tissue=tissue)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= 5]
    ctx = S.prompt_context(usable, list(samples), b.tissues, [], organism, mode, False)
    reqs = [S.build_request(ctx, x, f"batch{i:02d}") for i, x in enumerate(S.make_batches(usable, batch), 1)]
    return b, reqs


def _evidence(out):
    return json.loads(Path(f"{out}.evidence.json").read_text())


def test_evidence_of_a_notebook_step_has_no_cache_folder_and_no_date(env, run_json, monkeypatch):
    # the model tables in the cache, as for a remote Catalog
    folder = make_single(env / "cache" / "remote" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(48), seed=1)
    args = ("annotate", "evidence", str(folder), "-l", "t12-f6", "--organism", "human", "--tissue", "kidney",
            "--context-region", "none", "--no-extensions")
    # outside a notebook step: as before
    out = env / "res" / "plain"
    code, js = run_json(*args, "-o", str(out))
    assert code == 0, js
    plain = _evidence(out)
    assert plain["created"] and Path(plain["sources"]["model"]).is_file() and Path(plain["sources"]["de"]).is_file()
    assert plain["sources"]["model"].startswith(str(env / "cache"))
    # as a notebook step
    monkeypatch.setenv("CARTOAGENT_RECORD_ROOT", str(env / "rb"))
    out = env / "rb" / "common" / "01-a" / "results" / "f6"
    code, js = run_json(*args, "-o", str(out))
    assert code == 0, js
    step = _evidence(out)
    assert "created" not in step
    assert step["sources"]["model"] == "<cache>/remote/single/" + Path(plain["sources"]["model"]).name
    assert step["sources"]["de"] == "<cache>/remote/single/" + Path(plain["sources"]["de"]).name
    assert {k: v for k, v in plain.items() if k not in ("created", "sources", "out", "batches")} == \
        {k: v for k, v in step.items() if k not in ("sources", "out", "batches")}
    first = Path(f"{out}.evidence.json").read_bytes()
    code, js = run_json(*args, "-o", str(out))
    assert code == 0 and Path(f"{out}.evidence.json").read_bytes() == first          # the same file again
    rec = json.loads(Path(f"{out}.evidence.provenance.json").read_text())
    assert rec["inputs"]["sources"]["model"] == step["sources"]["model"] and rec["time"]


# ---------------------------------------------------------------- family and pooling (ported)

def test_model_family():
    from cartoagent.dataset import model_family, normalize_kind
    assert model_family("t12-f48") == "lda" and model_family("t12_f48") == "lda" and model_family("t18-f192") == "lda"
    assert model_family("xeniumranger", {"cells_id": "xeniumranger"}) == "cell"
    assert model_family("xeniumranger-cell") == "cell"
    assert model_family("spaceranger-sq016", {"square_id": "sq016"}) == "square"
    assert model_family("scres10") == "external" and model_family("sc-level2") == "external"
    assert normalize_kind("projected") == "external"
    assert E.default_mode("cell") == "cell_type" and E.default_mode("square") == "cell_type"
    assert E.default_mode("lda") == "either" and E.default_mode("external") == "either"


def test_pool_samples_never_pools_per_sample_clusterings():
    """Square clusterings (and cell models without a shared profile) have per-sample ids: one sample only."""
    class DS:
        is_multi_sample, samples, sample = True, ["a", "b"], "a"
    ds = DS()
    assert E.pool_samples(ds, "t12-f24", "lda", None) == (True, None)
    assert E.pool_samples(ds, "x-cell", "cell", "shared.tsv") == (True, None)
    multi, note = E.pool_samples(ds, "spaceranger-sq016-cell", "square", None)
    assert not multi and "per sample" in note and "sample a" in note
    assert not E.pool_samples(ds, "x-cell", "cell", None)[0]
    assert E.pool_samples(ds, "t12-f24", "lda", None, single_sample=True) == (False, None)


# ---------------------------------------------------------------- single-sample families

def test_lda_evidence_and_prompt(single, run_json):
    out = single.parent / "res" / "f6"
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human",
                        "--tissue", "kidney", "--context-region", "none", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["family"] == "lda" and r["mode"] == "either" and r["mode_source"].startswith("family default")
    assert r["n_labels"] == 6 and r["n_usable"] == 6 and len(r["batches"]) == 1
    assert r["batches"][0] == {"prompt": f"{out}.prompt.md", "annotations": f"{out}.annotations.json",
                               "factors": [str(k) for k in range(6)]}
    assert "annotate apply" in r["next"] and f"{out}.annotations.json" in r["next"]
    for suf in ("evidence.json", "names.json", "evidence.tsv", "schema.json", "prompt.md",
                "evidence.provenance.json"):
        assert Path(f"{out}.{suf}").exists(), suf
    evi = _evidence(out)
    b, reqs = _scheme_requests(single / "t12-f6-model.tsv", single / "t12-f6-bulk-de.tsv", "kidney", "either")
    assert evi["profiles"] == json.loads(json.dumps(b.profiles))
    assert evi["schema"] == S.response_schema() == json.loads(Path(f"{out}.schema.json").read_text())
    # agent mode: cartloader's text plus the fenced additions; removing them gives cartloader's text back
    prompt = Path(f"{out}.prompt.md").read_text()
    system, user = prompt.removeprefix("# SYSTEM\n").split("\n\n# USER\n", 1)
    assert system == reqs[0][1]
    user = user.rstrip("\n")
    i0, i1 = user.index(f"\n\n{S.EXT_HEADING}"), user.index("\nCandidate labels")
    notes = user[i0:i1]
    assert "pixel-level LDA model (12 um hexagons, 6 factors)" in notes
    assert "gene panel (48 genes in the profiles" in notes and "G047" in notes
    assert "layer t12-f6" in notes and "Profiles: t12-f6-model.tsv; DE: t12-f6-bulk-de.tsv." in notes
    trailer = user[user.index(f"\n\n{S.EXT_RULES_HEADING}"):]
    assert f"`{out}.annotations.json`" in trailer and '"dataset_summary"' in trailer
    assert user[:i0] + user[i1:len(user) - len(trailer)] == reqs[0][2]
    # names apart from the evidence: Catalog manual alias wins over the AI alias
    names = json.loads(Path(f"{out}.names.json").read_text())
    assert names["0"]["current"] == "Manual0" and names["0"]["alias_ai"] == "Program0"
    assert names["1"] == {"current": "Program1", "source": "alias_ai", "status": "draft", "alias": "",
                          "alias_ai": "Program1"}
    assert "current" not in Path(f"{out}.evidence.json").read_text()
    tsv = pd.read_csv(f"{out}.evidence.tsv", sep="\t")
    assert list(tsv["factor"]) == list(range(6)) and tsv["usable"].all()
    prov = json.loads(Path(f"{out}.evidence.provenance.json").read_text())
    assert prov["params"]["organism"] == "human" and prov["inputs"]["layer"] == "t12-f6"


def test_no_extensions_is_cartloader_text(single, run_json):
    """--no-extensions: each prompt file is exactly cartloader's request (build_request ext=None), batched too."""
    out = single.parent / "res" / "plain"
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human",
                        "--tissue", "kidney (IgA nephropathy)", "--no-extensions", "--batch-size", "4",
                        "-o", str(out))
    assert code == 0, js
    _, reqs = _scheme_requests(single / "t12-f6-model.tsv", single / "t12-f6-bulk-de.tsv",
                               "kidney (IgA nephropathy)", "either", batch=4)
    batches = js["result"]["batches"]
    assert len(batches) == len(reqs) == 2
    for bt, rq in zip(batches, reqs):
        assert bt["prompt"].endswith(f".{rq[0]}.prompt.md") and bt["factors"] == rq[4]
        assert Path(bt["prompt"]).read_text() == S.prompt_text(rq[1], rq[2])
        assert S.EXT_HEADING not in Path(bt["prompt"]).read_text()
    assert _evidence(out)["ext"] == {} and not _evidence(out)["params"]["extensions"]


@pytest.mark.parametrize("layer", ["cellm", "cellm-cell"])
def test_cell_layers(single, run_json, layer):
    """'<cell>' and '<cell>-cell': the cluster pseudobulk (post) and its DE; mode cell_type."""
    out = single.parent / "res" / layer
    code, js = run_json("annotate", "evidence", str(single), "-l", layer, "--organism", "human",
                        "--tissue", "kidney", "--no-extensions", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["family"] == "cell" and r["mode"] == "cell_type" and r["n_labels"] == 4
    evi = _evidence(out)
    assert evi["sources"]["model"].endswith("cellm-pixel-pseudobulk.tsv.gz")
    assert evi["sources"]["de"].endswith("cellm-bulk-de.tsv")
    b, reqs = _scheme_requests(single / "cellm-pixel-pseudobulk.tsv.gz", single / "cellm-bulk-de.tsv", "kidney",
                               "cell_type")
    assert evi["profiles"] == json.loads(json.dumps(b.profiles))
    assert Path(f"{out}.prompt.md").read_text() == S.prompt_text(reqs[0][1], reqs[0][2])


def test_square_layer_and_family_note(single, run_json):
    out = single.parent / "res" / "sq"
    code, js = run_json("annotate", "evidence", str(single), "-l", "sq016-cell", "--organism", "human",
                        "--tissue", "kidney", "--context-region", "none", "-o", str(out))
    assert code == 0, js
    assert js["result"]["family"] == "square" and js["result"]["mode"] == "cell_type"
    prompt = Path(f"{out}.prompt.md").read_text()
    assert "labels are clusters of fixed-size square bins" in prompt and "cell types (including" in prompt
    b, _ = _scheme_requests(single / "sq016-pixel-pseudobulk.tsv.gz", single / "sq016-bulk-de.tsv", "kidney",
                            "cell_type")
    assert _evidence(out)["profiles"] == json.loads(json.dumps(b.profiles))


def test_mode_option_and_min_markers(single, run_json):
    out = single.parent / "res" / "prog"
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "mouse", "--tissue",
                        "brain", "--mode", "program", "--min-markers", "100", "--context-region", "none", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["mode"] == "program" and r["mode_source"] == "--mode" and r["n_usable"] == 0 and r["batches"] == []
    assert "no label has enough marker genes" in r["next"]


def test_external_without_profiles_uses_pmtiles_pseudobulk(single, run_json, monkeypatch):
    """An external model with no published model or DE: the Layer's PMTiles pseudobulk with compute_de."""
    cat = yaml.safe_load((single / "catalog.yaml").read_text())
    cat["assets"]["factors"].append({"id": "scres", "decode_id": "scres", "rgb": "t12-f6-rgb.tsv"})
    (single / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    genes = model_genes(48)
    calls = patch_loaders(monkeypatch, molecules=fake_molecules(n=6000, genes=genes, layers={"scres": 6}))
    out = single.parent / "res" / "ext"
    code, js = run_json("annotate", "evidence", str(single), "-l", "scres", "--organism", "human", "--tissue",
                        "kidney", "--min-markers", "0", "--context-region", "none", "-o", str(out))
    assert code == 0, js
    assert calls["molecules"] and js["result"]["family"] == "external" and js["result"]["mode"] == "either"
    evi = _evidence(out)
    assert "PMTiles pseudobulk of layer scres" in evi["sources"]["evidence_source"]
    assert "6000 molecules" in evi["sources"]["evidence_source"]
    assert evi["sources"]["model"] == f"{out}.profiles.tsv"
    b = S.build_profiles(S.read_gene_by_factor(f"{out}.profiles.tsv"), None, tissue="kidney")
    assert evi["profiles"] == json.loads(json.dumps(b.profiles))
    assert "- evidence_source: no published profiles" in Path(f"{out}.prompt.md").read_text()


def test_refresh_re_extracts_cached_inputs(single, run_json, monkeypatch):
    """--refresh (miniagent `annotate evidence --refresh`) reaches every extract: the PMTiles pseudobulk and the
    context region's molecules; without it the cache is reused."""
    cat = yaml.safe_load((single / "catalog.yaml").read_text())
    cat["assets"]["factors"].append({"id": "scres", "decode_id": "scres", "rgb": "t12-f6-rgb.tsv"})
    (single / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    mol = fake_molecules(n=3000, genes=model_genes(48), layers={"scres": 6})
    for flag, want in (([], False), (["--refresh"], True)):
        calls = patch_loaders(monkeypatch, molecules=mol)
        out = single.parent / "res" / f"refresh{int(want)}"
        code, js = run_json("annotate", "evidence", str(single), "-l", "scres", "--organism", "human", "--tissue",
                            "kidney", "--min-markers", "0", "--context-region", "sample", "--context-layers", "none",
                            *flag, "-o", str(out))
        assert code == 0, (js.get("message"), js.get("result"))
        assert len(calls["molecules"]) >= 2, calls["molecules"]          # pseudobulk and context region
        assert all(bool(c.get("refresh")) is want for c in calls["molecules"]), calls["molecules"]


def test_dry_run_writes_nothing(single, run_json):
    out = single.parent / "res" / "dry"
    code, js = run_json("--dry-run", "annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human",
                        "--tissue", "kidney", "--context-region", "none", "-o", str(out))
    assert code == 0, js
    assert js["result"]["dry_run"] is True and js["result"]["family"] == "lda"
    assert not list(out.parent.glob("dry*"))


# ---------------------------------------------------------------- organism and tissue

def test_missing_tissue_exits_3_with_catalog_hint(single, run_json):
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human",
                        "-o", str(single.parent / "res" / "x"))
    assert code == 3, js
    assert js["error"] == "AmbiguousError" and "--tissue" in js["message"]
    assert "title: Toy kidney section" in js["message"]
    assert not (single.parent / "res" / "x.evidence.json").exists()


def test_missing_organism_exits_3(single, run_json):
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--tissue", "kidney",
                        "-o", str(single.parent / "res" / "x"))
    assert code == 3 and js["choices"] == ["human", "mouse"]


def test_organism_and_tissue_from_runbook(checkout, tmp_path, run_json, monkeypatch):
    single = make_single(tmp_path / "data" / "single")
    write_model_tables(single, "t12-f6", K=6, genes=model_genes(48), seed=1)
    d = checkout.parent / "ws" / "personal" / "evi-rb"
    rbmod.create("evi-rb")
    meta = rbmod.load_meta(d)
    meta.update({"datasets": {"kid": str(single)}, "organism": {"kid": "human"},
                 "tissue": {"kid": "kidney (IgA nephropathy)"}})
    rbmod.write_meta(d, meta)
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "evi-rb")
    code, js = run_json("annotate", "evidence", "kid", "-l", "t12-f6", "--no-extensions",
                        "-o", str(d / "results" / "f6"))
    assert code == 0, js
    assert js["result"]["organism"] == "human" and js["result"]["tissues"] == ["kidney (IgA nephropathy)"]
    evi = _evidence(d / "results" / "f6")
    assert evi["organism_source"] == "runbook.yaml organism.kid" and evi["dataset"] == "kid"


# ---------------------------------------------------------------- candidates

def test_candidates_auto_needs_a_cache(single, run_json, env):
    out = single.parent / "res" / "c"
    args = ["annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human", "--tissue", "Kidney",
            "--candidates", "auto", "--context-region", "none", "-o", str(out)]
    code, js = run_json(*args)
    assert code == 4 and "annotate candidates" in js["message"]
    key = S.cache_key("human", "Kidney", "either")
    path = Path(S.cache_path(str(E.candidate_cache_root()), key, "agent", "agent"))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema_version": 1, "key": key, "candidates": [
        {"label": "Podocyte", "alias": "Podocyte", "kind": "cell_type", "description": "d",
         "canonical_markers": ["G000", "NPHS2"], "tissues": ["kidney"], "source": "tissue"}]}))
    code, js = run_json(*args)
    assert code == 0, js
    evi = _evidence(out)
    assert evi["candidate_files"] == [f"{out}.candidates.json"]
    assert evi["candidates"][0]["canonical_markers"] == ["G000"]   # restricted to the panel
    assert "- Podocyte [cell_type]: G000" in Path(f"{out}.prompt.md").read_text()


def test_candidates_auto_copied_into_runbook(checkout, tmp_path, run_json, monkeypatch):
    """--candidates auto in a Runbook keeps the cached lists it used under names/candidates/ (cache layout)."""
    single = make_single(tmp_path / "data" / "single")
    write_model_tables(single, "t12-f6", K=6, genes=model_genes(48), seed=1)
    d = checkout.parent / "ws" / "personal" / "cand-rb"
    rbmod.create("cand-rb")
    meta = rbmod.load_meta(d)
    meta.update({"datasets": {"kid": str(single)}})
    rbmod.write_meta(d, meta)
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "cand-rb")
    tools.configure()
    key = S.cache_key("human", "Kidney", "either")
    src = Path(S.cache_path(str(E.candidate_cache_root()), key, "agent", "agent"))
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"schema_version": 1, "key": key, "candidates": [
        {"label": "Podocyte", "alias": "Podocyte", "kind": "cell_type", "description": "d",
         "canonical_markers": ["G000"], "tissues": ["kidney"], "source": "tissue"}]}))
    code, js = run_json("annotate", "evidence", "kid", "-l", "t12-f6", "--organism", "human", "--tissue", "Kidney",
                        "--candidates", "auto", "--no-extensions", "-o", str(d / "results" / "c"))
    assert code == 0, js
    copy = d / "names" / "candidates" / src.relative_to(E.candidate_cache_root())
    assert copy.read_text() == src.read_text() and str(copy) in js["result"]["outputs"]
    assert E.find_cached_candidates("human", "Kidney", "either", root=d / "names" / "candidates") == copy


# ---------------------------------------------------------------- extension hook

def test_extension_hook(single, run_json, monkeypatch):
    def fake(ctx):
        assert ctx.family == "lda" and ctx.layer.id == "t12-f6" and ctx.options["tissue"] == "kidney"
        return ("probe", "- cartoagent.probe: a test value per factor.",
                {f: {"a": int(f), "b": [f, "x"]} for f in ctx.factors if f != "5"})

    monkeypatch.setattr(E, "EXTENSIONS", [fake])
    monkeypatch.setattr(E, "AGENT_RULES", ["14. A test rule."])
    out = single.parent / "res" / "hook"
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human",
                        "--tissue", "kidney", "-o", str(out))
    assert code == 0, js
    prompt = Path(f"{out}.prompt.md").read_text()
    assert '"cartoagent": {"probe": {"a": 2, "b": ["2", "x"]}}' in prompt
    assert f"{S.EXT_HEADING}\n" in prompt and "- cartoagent.probe: a test value per factor." in prompt
    assert f"{S.EXT_RULES_HEADING}\n14. A test rule.\nOutput:" in prompt
    evi = _evidence(out)
    assert evi["ext"]["0"] == {"probe": {"a": 0, "b": ["0", "x"]}} and "5" not in evi["ext"]
    tsv = pd.read_csv(f"{out}.evidence.tsv", sep="\t", dtype=str)
    assert list(tsv["probe_b"][:2]) == ["0,x", "1,x"]
    # --no-extensions never calls them
    out2 = single.parent / "res" / "hook2"
    monkeypatch.setattr(E, "EXTENSIONS", [lambda ctx: pytest.fail("called")])
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human",
                        "--tissue", "kidney", "--no-extensions", "-o", str(out2))
    assert code == 0, js


# ---------------------------------------------------------------- Multi-sample dataset

@pytest.fixture
def multi(env):
    """A Multi-sample Catalog (Samples a, b) sharing model t12-f6; each Sample's post holds mostly its own factors
    (a: 0-2, b: 3-5)."""
    folder = make_multi(env / "data" / "multi")
    genes = model_genes(48)
    posts = {}
    for i, (s, sd) in enumerate(sample_folders(folder).items()):
        paths = write_model_tables(sd, "t12-f6", K=6, genes=genes, seed=1)
        mat = S.read_gene_by_factor(paths["model"])
        weight = [1.0 if (k < 3) == (i == 0) else 0.02 for k in range(6)]
        post = (mat * weight).round(0)
        post.index.name = "Feature"
        posts[s] = sd / "t12-f6-pixel-pseudobulk.tsv.gz"
        post.to_csv(posts[s], sep="\t", float_format="%.0f")
    return folder, posts


def test_multi_sample_distribution_from_post(multi, run_json):
    folder, posts = multi
    out = folder.parent / "res" / "m"
    code, js = run_json("annotate", "evidence", str(folder / "multi-catalog.yaml"), "-s", "a", "-l", "t12-f6",
                        "--organism", "human", "--sample-tissue", "a=kidney", "--sample-tissue", "b=lung",
                        "--no-extensions", "-o", str(out))
    assert code == 0, js
    evi = _evidence(out)
    assert [s["name"] for s in evi["samples"]] == ["a", "b"] and evi["tissues"] == ["kidney", "lung"]
    assert {s: v["source"] for s, v in evi["sources"]["samples"].items()} == {"a": "post", "b": "post"}
    assert evi["params"]["sample_kind"] == "pixel"
    samples = [{"name": "a", "tissue": "kidney"}, {"name": "b", "tissue": "lung"}]
    sd = sample_folders(folder)
    b, reqs = _scheme_requests(sd["a"] / "t12-f6-model.tsv", sd["a"] / "t12-f6-bulk-de.tsv", None, "either",
                               samples=samples, sample_paths=posts)
    assert evi["profiles"] == json.loads(json.dumps(b.profiles))
    ev = {p["factor"]: p["evidence"] for p in evi["profiles"]}
    assert ev["0"]["distribution"] == "specific" and ev["0"]["found_in_samples"] == ["a"]
    assert ev["4"]["found_in_samples"] == ["b"] and "markers_by_sample" in ev["4"]
    prompt = Path(f"{out}.prompt.md").read_text()
    assert prompt == S.prompt_text(reqs[0][1], reqs[0][2])
    assert "kidney; lung (Samples: a = kidney; b = lung)" in prompt and '"found_in": ["a (kidney)"]' in prompt


def test_multi_sample_never_mixes_sources(multi, run_json, monkeypatch):
    """A Sample without post: auto sends every Sample to the PMTiles pseudobulk; pixel exits 4."""
    folder, _ = multi
    _edit_catalog(sample_folders(folder)["b"], "t12-f6", post=None)
    base = ["annotate", "evidence", str(folder / "multi-catalog.yaml"), "-s", "a", "-l", "t12-f6", "--organism",
            "human", "--tissue", "kidney", "--context-region", "none"]
    code, js = run_json(*base, "--sample-source", "pixel", "-o", str(folder.parent / "res" / "p"))
    assert code == 4 and "post" in js["message"] and "b" in js["message"]
    calls = patch_loaders(monkeypatch, molecules=fake_molecules(n=4000, genes=model_genes(48),
                                                                 layers={"t12-f6": 6}))
    out = folder.parent / "res" / "auto"
    code, js = run_json(*base, "-o", str(out))
    assert code == 0, js
    evi = _evidence(out)
    assert {v["source"] for v in evi["sources"]["samples"].values()} == {"pmtiles"}
    assert len(calls["molecules"]) == 2 and evi["params"]["sample_kind"] == "pmtiles"
    assert Path(f"{out}.sample.a.pseudobulk.tsv").exists() and Path(f"{out}.sample.b.pseudobulk.tsv").exists()
    assert "a: PMTiles pseudobulk; b: PMTiles pseudobulk." in Path(f"{out}.prompt.md").read_text()


def test_multi_sample_needs_every_tissue(multi, run_json):
    folder, _ = multi
    code, js = run_json("annotate", "evidence", str(folder / "multi-catalog.yaml"), "-s", "a", "-l", "t12-f6",
                        "--organism", "human", "--sample-tissue", "a=kidney", "-o", str(folder.parent / "x"))
    assert code == 3 and "Sample 'b'" in js["message"]


def test_single_sample_flag_on_multi(multi, run_json):
    folder, _ = multi
    out = folder.parent / "res" / "one"
    code, js = run_json("annotate", "evidence", str(folder / "multi-catalog.yaml"), "-s", "b", "-l", "t12-f6",
                        "--organism", "human", "--tissue", "kidney", "--single-sample", "--context-region", "none", "-o", str(out))
    assert code == 0, js
    evi = _evidence(out)
    assert evi["samples"] == [] and not any("distribution" in p["evidence"] for p in evi["profiles"])


# ---------------------------------------------------------------- public CartoStore Catalogs (network)

BULL = "xenium-human-kidney-igan-bull2024-20260516"
MULTI = "xenium-human-kidney-igan-healthy-multisample-20260717"


@pytest.fixture
def online(env):
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    try:
        urllib.request.urlopen("https://cartostore.s3.amazonaws.com/metadb/", timeout=10).close()
    except urllib.error.HTTPError:
        pass
    except OSError as e:
        pytest.skip(f"CartoStore not reachable: {e}")


def _cartloader():
    """cartloader's annotate_factors_with_llm module from $CARTOAGENT_CARTLOADER (read only), or None."""
    root = os.environ.get("CARTOAGENT_CARTLOADER")
    if not root:
        return None
    spec = importlib.util.spec_from_file_location("refresh_annotate_goldens",
                                                  REPO / "scripts" / "refresh-annotate-goldens.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.load_cartloader(root)[0]


def _cartloader_requests(evi, samples=()):
    """The requests for the files the evidence recorded: cartloader's own functions when available, else scheme."""
    de = evi["sources"]["de"] if os.path.exists(str(evi["sources"]["de"])) else None
    samples = list(samples)
    cl = _cartloader()
    if cl is None:
        paths = {s["name"]: s["pseudobulk"] for s in samples}
        return _scheme_requests(evi["sources"]["model"], de, evi["tissues"][0], evi["mode"],
                                batch=evi["params"]["batch_size"],
                                samples=[{"name": s["name"], "tissue": s["tissue"]} for s in samples],
                                sample_paths=paths, organism=evi["organism"])
    args = SimpleNamespace(model=evi["sources"]["model"], de=de, primary_rank="Chi2", secondary_rank="FoldChange",
                           top_n=10, no_specificity=False, no_sample_markers=False, tissue=evi["tissues"][0])
    b = cl.build_profiles(args, samples)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= 5]
    ctx = cl.prompt_context(usable, samples, b.tissues, [], evi["organism"], evi["mode"], False)
    return b, [cl.build_request(ctx, x, f"batch{i:02d}")
               for i, x in enumerate(cl.make_batches(usable, evi["params"]["batch_size"]), 1)]


@pytest.mark.network
def test_kidney_golden(online, tmp_path, run_json):
    """bull2024 t12-f48: the published model and DE, prompt byte-identical to cartloader's under --no-extensions."""
    out = tmp_path / "f48"
    code, js = run_json("annotate", "evidence", BULL, "-l", "t12-f48", "--organism", "human", "--tissue",
                        "kidney (IgA nephropathy)", "--no-extensions", "-o", str(out))
    assert code == 0, js
    evi = _evidence(out)
    assert evi["family"] == "lda" and evi["mode"] == "either"
    assert evi["sources"]["model"].endswith("t12-f48-model.tsv") and evi["sources"]["de"].endswith("bulk-de.tsv")
    b, reqs = _cartloader_requests(evi)
    assert evi["profiles"] == json.loads(json.dumps(b.profiles))
    assert Path(f"{out}.prompt.md").read_text() == S.prompt_text(reqs[0][1], reqs[0][2])
    # with the additions: cartloader's text once the fenced parts are removed
    code, js = run_json("annotate", "evidence", BULL, "-l", "t12-f48", "--organism", "human", "--tissue",
                        "kidney (IgA nephropathy)", "--context-region", "none", "-o", str(tmp_path / "x"))
    assert code == 0, js
    user = Path(f"{tmp_path / 'x'}.prompt.md").read_text().split("\n\n# USER\n", 1)[1].rstrip("\n")
    i0, i1 = user.index(f"\n\n{S.EXT_HEADING}"), user.index("\nCandidate labels")
    trailer = user.index(f"\n\n{S.EXT_RULES_HEADING}")
    assert user[:i0] + user[i1:trailer] == reqs[0][2]
    assert "pixel-level LDA model (12 um hexagons, 48 factors)" in user[i0:i1]


@pytest.mark.network
def test_kidney_leiden_layers(online, tmp_path, run_json):
    """xeniumranger and xeniumranger-cell: identical evidence from the cluster pseudobulk and its DE; cell_type."""
    evis = {}
    for lay in ("xeniumranger", "xeniumranger-cell"):
        code, js = run_json("annotate", "evidence", BULL, "-l", lay, "--organism", "human", "--tissue", "kidney",
                            "--no-extensions", "-o", str(tmp_path / lay))
        assert code == 0, js
        evis[lay] = _evidence(tmp_path / lay)
    a, b = evis["xeniumranger"], evis["xeniumranger-cell"]
    assert a["profiles"] == b["profiles"] and a["family"] == b["family"] == "cell"
    assert a["mode"] == "cell_type" and a["mode_source"].startswith("family default")
    assert a["sources"]["model"].endswith("xeniumranger-pseudobulk.tsv.gz")
    bb, reqs = _cartloader_requests(a)
    assert a["profiles"] == json.loads(json.dumps(bb.profiles))
    assert Path(f"{tmp_path / 'xeniumranger-cell'}.prompt.md").read_text() == S.prompt_text(reqs[0][1], reqs[0][2])


@pytest.mark.network
def test_kidney_multi(online, tmp_path, run_json):
    """The Multi-sample dataset: distribution / found_in / markers_by_sample from each Sample's post, as cartloader
    computes them from the same files."""
    out = tmp_path / "m"
    code, js = run_json("annotate", "evidence", MULTI, "-s", "igan", "-l", "t12-f48", "--organism", "human",
                        "--tissue", "kidney", "--no-extensions", "--batch-size", "20", "-o", str(out))
    if code == 3:
        pytest.skip(f"Sample names changed: {js.get('choices')}")
    assert code == 0, js
    evi = _evidence(out)
    assert len(evi["samples"]) >= 2 and {v["source"] for v in evi["sources"]["samples"].values()} == {"post"}
    samples = [dict(s, pseudobulk=evi["sources"]["samples"][s["name"]]["path"]) for s in evi["samples"]]
    b, reqs = _cartloader_requests(evi, samples)
    assert evi["profiles"] == json.loads(json.dumps(b.profiles))
    assert any("markers_by_sample" in p["evidence"] for p in evi["profiles"])
    assert len(js["result"]["batches"]) == len(reqs) >= 2
    for bt, rq in zip(js["result"]["batches"], reqs):
        assert Path(bt["prompt"]).read_text() == S.prompt_text(rq[1], rq[2])


def test_marker_genes_the_dataset_does_not_measure_are_marked():
    """An external model's profiles can hold genes that are not on the Dataset's panel: they are listed per label,
    in the prompt notes and in the evidence table. Other families are made from the Dataset's own molecules."""
    ds = SimpleNamespace(genes=lambda: pd.DataFrame({"gene": ["A", "B", "C"]}))
    bundle = SimpleNamespace(genes={"A", "B", "C", "X", "Y"}, profiles=[
        {"factor": "0", "marker_genes": ["A", "X", "B"], "evidence": {"markers_by_sample": {"s1": ["Y", "A"]}}},
        {"factor": "1", "marker_genes": ["C", "B"], "evidence": {}}])
    nm = E.not_measured(ds, "external", bundle)
    assert nm == {"n_model_genes": 5, "n_not_measured": 2, "factors": {"0": ["X", "Y"]}}
    assert E.not_measured(ds, "lda", bundle) == {}
    assert E.not_measured(SimpleNamespace(), "external", bundle) == {}          # no gene list at hand
    assert E.not_measured(SimpleNamespace(genes=lambda: pd.DataFrame({"gene": list("ABCXY")})), "external",
                          bundle) == {}
    evi = {"model_id": "scres1", "family": "external", "dataset": "d", "layer": "scres1", "layer_description": "x",
           "n_labels": 2, "sources": {"model": None, "de": None}, "samples": [], "panel_genes": list("ABCXY"),
           "not_measured": nm, "usable": ["0", "1"], "ext": {},
           "profiles": [dict(p, evidence={}) for p in bundle.profiles]}
    notes = E.ext_notes(evi, {"notes": []})
    assert "NOT MEASURED HERE: 2 of the 5 genes" in notes and notes.rstrip().endswith("0: X, Y")
    t = E.evidence_table(evi).set_index("factor")
    assert t.loc["0", "not_measured"] == "X,Y" and pd.isna(t.loc["1", "not_measured"])
    assert "NOT MEASURED" not in E.ext_notes(dict(evi, not_measured={}), {"notes": []})
