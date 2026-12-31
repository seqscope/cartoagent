"""`annotate evidence --vet` and cartoagent.annotate.vetting: the per-factor vetting columns (mass, xk / xk_min,
eff_genes, model territory, conc_top1, focus enrichment, hotspot neighbours, class shares).

Offline tests use synthetic Catalogs and hexagon frames (tests/helpers). The xk test is the earlier analysis's
test_xk_best_match, ported to compare.compare (sqrt, cosine) on a 15-gene matrix (compare needs 10 genes).
The network smoke test runs --vet on a small public CartoStore Catalog.
"""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import cartostore, tools
from cartoagent.annotate import evidence as E, vetting as V
from cartoagent.compare import ModelRef
from helpers.catalogs import make_single, model_genes, write_model_tables
from helpers.frames import fake_hexes, patch_loaders


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


def _edit(folder, model_id, drop=False, **keys):
    p = Path(folder) / "catalog.yaml"
    cat = yaml.safe_load(p.read_text())
    facs = cat["assets"]["factors"]
    entry = next(f for f in facs if (f.get("id") or f.get("model_id")) == model_id)
    if drop:
        facs.remove(entry)
    else:
        entry.update(keys)
    p.write_text(yaml.safe_dump(cat, sort_keys=False))


@pytest.fixture
def two_models(env):
    """t12-f6 (annotated, with a hexagon PMTiles) and t12-f4 on the same 48 genes; the toy t12-f3 is dropped."""
    folder = make_single(env / "data" / "vet")
    _edit(folder, "t12-f3", drop=True)
    genes = model_genes(48)
    write_model_tables(folder, "t12-f6", K=6, genes=genes, seed=1)
    write_model_tables(folder, "t12-f4", K=4, genes=genes, seed=5)
    _edit(folder, "t12-f6", pmtiles={"hex": "t12-f6-hex.pmtiles"})
    (folder / "t12-f6-hex.pmtiles").write_bytes(b"")
    return folder


@pytest.fixture
def one_model(env):
    folder = make_single(env / "data" / "one")
    _edit(folder, "t12-f3", drop=True)
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(48), seed=1)
    return folder


def _base(folder, out, *extra):
    return ("annotate", "evidence", str(folder), "-l", "t12-f6", "--organism", "human", "--tissue", "kidney",
            "--context-region", "none", "-o", str(out), *extra)


def _box(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def _write_partition(path):
    """A two-level partition as `domains partition` writes it: domain A/D001 encloses B/D002 (exterior rings only)."""
    feats = [
        {"type": "Feature", "properties": {"title": "DOM.A/D001", "level": "domain", "domain_id": 1,
                                           "class_token": "A"}, "geometry": _box(-5, -5, 60, 100)},
        {"type": "Feature", "properties": {"title": "DOM.B/D002", "level": "domain", "domain_id": 2,
                                           "class_token": "B"}, "geometry": _box(10, 10, 30, 30)},
        {"type": "Feature", "properties": {"title": "DOM.A", "level": "class", "class_token": "A"},
         "geometry": _box(-5, -5, 60, 100)},
        {"type": "Feature", "properties": {"title": "DOM.B", "level": "class", "class_token": "B"},
         "geometry": _box(10, 10, 30, 30)}]
    Path(path).write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return path


# ---------------------------------------------------------------- ported from the earlier analysis code

def _ref(mat, name="a"):
    df = pd.DataFrame(mat, index=[f"G{i:02d}" for i in range(mat.shape[0])], columns=list(range(mat.shape[1])))
    return ModelRef(SimpleNamespace(name=name, sample=None), name, df)


def test_xk_best_match():
    """A permuted copy matches at cosine 1 with the permutation as the match; a factor whose genes the other model
    lacks matches below 0.5; eff_genes of a uniform factor over 100 genes is 100."""
    M = np.zeros((15, 3))
    for k in range(3):
        M[3 * k:3 * k + 3, k] = 9.0
    M[9:, :] = 1.0                 # six background genes
    best, _ = V.best_matches(_ref(M), _ref(M[:, [2, 0, 1]], "b"))
    assert np.allclose(best["best"], 1.0), best
    assert list(best["match"]) == [1, 2, 0]
    assert (best["second"] < 0.5).all()
    other = np.zeros((15, 2))
    other[3:6, 0] = 9.0          # factor 1's genes
    other[0:3, 1] = 9.0          # factor 0's genes; factor 2's genes (6..8) are absent from the other model
    other[9:, :] = 1.0
    b2, info = V.best_matches(_ref(M), _ref(other, "c"))
    assert b2.set_index("factor").loc["2", "best"] < 0.5, b2
    assert info["transform"] == "sqrt" and info["metric"] == "cosine"
    eg = V.eff_genes(pd.DataFrame(np.ones((100, 1)), index=[f"g{i}" for i in range(100)]))
    assert abs(eg["0"] - 100) < 1e-6


def test_xk_min_and_bands():
    t1 = pd.DataFrame({"best": [0.9, 0.2], "match": [1, 0], "second": [0.1, 0.1], "second_match": [0, 1]},
                      index=["0", "1"])
    t2 = pd.DataFrame({"best": [0.7, 0.5], "match": [0, 1], "second": [0.1, 0.1], "second_match": [1, 0]},
                      index=["0", "1"])
    x = V.xk_min({"m1": t1, "m2": t2}, ["0", "1"])
    assert x == {"0": 0.7, "1": 0.2}
    assert V.band(0.7, 0.6, 0.3) == "stable" and V.band(0.2, 0.6, 0.3) == "low"
    assert V.band(0.45, 0.6, 0.3) == "marginal" and V.band(float("nan"), 0.6, 0.3) == V.NOT_MEASURED
    assert V.xk_min({}, ["0"]) == {}    # nothing compared: not measured, never 0


# ---------------------------------------------------------------- columns on synthetic inputs

def test_conc_top1_on_synthetic_hexes():
    N = 1000
    P = np.zeros((N, 3))
    P[:10, 0] = 1.0                       # factor 0 lives in 1% of the hexagons
    P[10:, 1] = 1.0                       # factor 1 spreads evenly over the rest
    P[:, 2] = 0.0                         # factor 2 has no mass
    c = V.concentration(P)
    assert c[0] == pytest.approx(1.0)
    assert c[1] == pytest.approx(10 / 990)
    assert np.isnan(c[2])
    hx = fake_hexes(n=400, K=4, seed=3)
    from cartoagent import domains as D
    _xy, P2, ids, _ = D.hex_arrays(hx)
    c2 = V.concentration(P2.astype(float))
    assert list(ids) == [0, 1, 2, 3] and ((c2 > 0.01) & (c2 < 1)).all()


def test_class_shares_sum_to_one_with_unassigned(tmp_path):
    rng = np.random.default_rng(0)
    P = rng.dirichlet(np.ones(5), 300)
    P[:, 4] = 0.0
    labels = rng.integers(-1, 3, 300)
    shares, un = V.class_shares(P, labels, 3)
    assert np.allclose(shares[:, :4].sum(axis=0) + un[:4], 1.0)
    assert (un[:4] > 0).all() and np.isnan(un[4])
    text = V.class_text(shares, un, ["X", "Y", "Z"], 0, 0.005, 5)
    assert text.split(",")[-1].startswith("UNASSIGNED:") and text.count(":") == 4
    # a partition GeoJSON: domains grouped by class; the enclosed (smaller) domain wins its hexagons
    units, what = V.read_partition(_write_partition(tmp_path / "part.geojson"))
    assert [u[0] for u in units] == ["DOM.A", "DOM.B"] and "2 classes, 2 domains" in what
    xy = np.array([[20.0, 20.0], [50.0, 50.0], [80.0, 50.0]])
    lab, names, n_over = V.assign_classes(xy, units)
    assert names == ["DOM.A", "DOM.B"] and list(lab) == [1, 0, -1] and n_over == 1
    # any ROI file: one class per named ROI
    roi = tmp_path / "rois.geojson"
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"title": "left"}, "geometry": _box(0, 0, 10, 10)},
        {"type": "Feature", "properties": {"title": "right"}, "geometry": _box(20, 0, 30, 10)}]}))
    units, what = V.read_partition(roi)
    assert [u[0] for u in units] == ["left", "right"] and "each one class" in what


def test_eff_genes_empty_slot_flag():
    genes = [f"g{i}" for i in range(50)]
    m = pd.DataFrame(1.0, index=genes, columns=["0", "1", "2"])
    m.loc["g0", "1"] = 500.0               # a marker factor
    m["2"] = 0.0                           # no mass
    eg = V.eff_genes(m)
    assert eg["0"] == pytest.approx(50.0) and eg["1"] < 5 and np.isnan(eg["2"])
    flags = V.empty_slots(eg, len(genes), 0.9)
    assert flags == {"0": True, "1": False, "2": True}
    mf = V.mass_fraction(m)
    assert mf["2"] == 0.0 and sum(mf.values()) == pytest.approx(1.0)


def test_territory_by_factor_id_not_column_position():
    genes = [f"g{i}" for i in range(30)]
    m = pd.DataFrame(1.0, index=genes, columns=["2", "0", "1"])   # columns out of numeric order
    m.loc["g2", "2"] = 100.0
    m.loc["g0", "0"] = 100.0
    m.loc["g1", "1"] = 100.0
    t = V.territory(m, ["0", "1", "2"])
    assert [t[f][0][0] for f in ("0", "1", "2")] == ["g0", "g1", "g2"]
    assert len(t["0"]) == 20 and t["0"][0][1] == pytest.approx(1e4 * 100 / 129)
    texts = {f: V.territory_text(v) for f, v in t.items()}
    V.check_territory(m, texts)
    bad = dict(texts, **{"0": texts["2"]})
    with pytest.raises(RuntimeError, match="factor 0"):
        V.check_territory(m, bad)


def test_stability_models_auto_and_explicit(two_models):
    from cartoagent import layers as laymod
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(two_models), model="t12-f6")
    ly = laymod.resolve(ds, "t12-f6")
    assert V.stability_models(ds, ly, "lda", "auto")[0] == ["t12-f4"]
    assert V.stability_models(ds, ly, "lda", "none")[0] == []
    assert V.stability_models(ds, ly, "lda", "t12_f4")[0] == ["t12-f4"]
    models, note = V.stability_models(ds, ly, "cell", "auto")
    assert models == [] and "factor models only" in note


# ---------------------------------------------------------------- the command

def test_vet_cli(two_models, run_json, monkeypatch, tmp_path):
    calls = patch_loaders(monkeypatch, hexes=fake_hexes(n=400, K=6, pitch=5.0, seed=2, model="t12-f6"))
    focus = tmp_path / "focus.geojson"
    focus.write_text(json.dumps({"type": "Feature", "properties": {"title": "core"}, "geometry": _box(0, 0, 50, 40)}))
    part = _write_partition(tmp_path / "part.geojson")
    out = two_models.parent / "res" / "vet"
    args = _base(two_models, out, "--vet", "--focus", f"core={focus}", "--partition", str(part))
    # the xk bands are tuned on one dataset: no default, exit 4 naming the key and the flag
    code, js = run_json(*args)
    assert code == 4, js
    assert "vetting.xk_stable_min" in js["message"] and "--xk-bands" in js["message"]
    assert not Path(f"{out}.evidence.json").exists() and not calls["hexes"]
    # the empty-slot fraction has no default either
    code, js = run_json(*args, "--xk-bands", "0.60,0.30")
    assert code == 4 and "vetting.empty_slot_frac" in js["message"] and "--empty-slot-frac" in js["message"]
    code, js = run_json(*args, "--xk-bands", "0.60,0.30", "--empty-slot-frac", "0.9")
    assert code == 0, js
    r = js["result"]
    assert "vetting" in r["ext_keys"] and f"{out}.vetting.tsv" in r["outputs"]
    assert r["vetting"]["stability_compared"] == ["t12-f4"] and r["vetting"]["hexagons"]["n"] == 400
    gates = {g["key"]: g for g in r["gates"]}
    assert gates["xk_stable_min"]["value"] == 0.6 and gates["xk_stable_min"]["origin"] == "flag"
    assert gates["empty_slot_frac"]["value"] == 0.9 and gates["empty_slot_frac"]["origin"] == "flag"
    assert calls["hexes"] and calls["hexes"][0].get("model") == "t12-f6"
    vt = pd.read_csv(f"{out}.vetting.tsv", sep="\t")
    for col in ("factor", "mass_frac", "xk_t12-f4", "xk_t12-f4_match", "xk_t12-f4_second", "xk_min", "xk_band",
                "eff_genes", "empty_slot", "model_territory_top20", "conc_top1", "neighbours", "cited_by",
                "focus_enrich", "focus_neighbours", "focus_cited_by", "class_shares", "unassigned"):
        assert col in vt.columns, col
    assert not any("lift" in c for c in vt.columns)
    assert list(vt["factor"]) == list(range(6))
    assert vt["mass_frac"].sum() == pytest.approx(1.0, abs=1e-4)
    assert set(vt["xk_band"]) <= {"stable", "marginal", "low"}
    assert (vt["xk_min"] == vt["xk_t12-f4"]).all()
    assert vt["class_shares"].str.contains("UNASSIGNED:").all()
    # territory starts with each factor's own marker block (gene i marks factor i % K)
    for f, t in zip(vt["factor"], vt["model_territory_top20"]):
        assert int(t.split(":")[0][1:]) % 6 == f
    # the prompt: one fenced vetting block and a per-factor value; bands are descriptive
    prompt = Path(f"{out}.prompt.md").read_text()
    assert "- cartoagent.vetting:" in prompt and "Descriptive bands, not gates" in prompt
    assert '"vetting": {"mass":' in prompt and "focus_neighbours" in prompt and "class_shares" in prompt
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    assert evi["ext"]["0"]["vetting"]["xk"]["t12-f4"].startswith(f"{vt['xk_t12-f4'][0]:.2f}")
    tsv = pd.read_csv(f"{out}.evidence.tsv", sep="\t")
    assert "vetting_xk_min" in tsv.columns and "vetting_conc_top1" in tsv.columns
    prov = json.loads(Path(f"{out}.evidence.provenance.json").read_text())
    assert prov["params"]["vetting"]["xk_bands"]["use"] == "descriptive, not a gate"
    # the same bands from a Parameter file
    pf = tmp_path / "params.yaml"
    pf.write_text(yaml.safe_dump({"vetting": {"xk_stable_min": {"value": 0.6, "class": "INHERITED",
                                                                "source": "the earlier pup profile"},
                                              "xk_low_max": 0.3, "empty_slot_frac": 0.9}}))
    code, js = run_json(*_base(two_models, two_models.parent / "res" / "vet2", "--vet", "--params", str(pf)))
    assert code == 0, js
    g = {x["key"]: x for x in js["result"]["gates"]}
    assert g["xk_stable_min"]["origin"] == "params-file" and g["xk_low_max"]["class"] == "DECLARED"


def test_not_measured_with_one_model(one_model, run_json):
    """One factor model: xk is 'not measured' (never low), no bands needed; no hexagon PMTiles: hexagon columns
    not measured either."""
    out = one_model.parent / "res" / "one"
    code, js = run_json(*_base(one_model, out, "--vet", "--empty-slot-frac", "0.9"))
    assert code == 0, js
    vt = pd.read_csv(f"{out}.vetting.tsv", sep="\t", dtype=str)
    assert (vt["xk_min"] == "not measured").all() and (vt["xk_band"] == "not measured").all()
    assert (vt["conc_top1"] == "not measured").all()
    assert not any(c.startswith("xk_t") for c in vt.columns)
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    assert evi["ext"]["1"]["vetting"]["xk"].startswith("not measured (the Dataset has no other factor model")
    assert "low" not in set(vt["xk_band"])
    assert js["result"]["vetting"]["xk_bands"] is None


def test_vet_off_and_no_extensions(two_models, run_json):
    out = two_models.parent / "res" / "off"
    code, js = run_json(*_base(two_models, out))
    assert code == 0, js
    assert "vetting" not in js["result"]["ext_keys"] and js["result"]["vetting"] is None
    assert not Path(f"{out}.vetting.tsv").exists()
    out2 = two_models.parent / "res" / "plain"
    code, js = run_json(*_base(two_models, out2, "--vet", "--no-extensions"))
    assert code == 0, js
    assert not Path(f"{out2}.vetting.tsv").exists()


def test_dry_run_plans_the_hexagon_export(two_models, run_json):
    out = two_models.parent / "res" / "dry"
    code, js = run_json("--dry-run", *_base(two_models, out, "--vet", "--xk-bands", "0.6,0.3", "--empty-slot-frac",
                                            "0.9"))
    assert code == 0, js
    r = js["result"]
    assert r["vetting"]["stability_models"] == ["t12-f4"]
    # the hexagons are read in Python (no outside program): the plan lists the read as a '# ' line
    assert any(str(c).startswith("# read the hexagons of ") for c in r["commands"])
    assert not any("export-polygon" in str(c) for c in r["commands"])
    assert not Path(f"{out}.vetting.tsv").exists()


def test_hex_posteriors_follow_the_route(env, monkeypatch):
    """--vet's hexagon columns read the Route the command asked for: the Run directory's results.tsv.gz on fic /
    auto, the hexagon PMTiles with --source pmtiles (review finding: load_hexes defaulted to auto)."""
    from helpers import run as RUN
    from cartoagent import dataset as D, molecules as M
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (env / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(env / "noindex"))
    for v in ("CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    D._read_metainfo.cache_clear()
    ds = D.open_dataset(str(RUN.copy_run(env)))
    from cartoagent import layers as L
    ly = L.resolve(ds, "t12-f3")
    seen = []

    def fake(ds_, model=None, refresh=False, source="auto", **kw):
        seen.append(source)
        return pd.DataFrame()

    monkeypatch.setattr(M, "load_hexes", fake)
    assert V.load_hex_posteriors(ds, ly, source="pmtiles")[0] is None
    assert V.load_hex_posteriors(ds, ly, source="auto")[0] is None
    assert seen == ["pmtiles", "fic"]
    D._read_metainfo.cache_clear()


def test_extension_registered_once():
    assert E.EXTENSIONS.count(V.ext_vetting) == 1
    V.register()
    assert E.EXTENSIONS.count(V.ext_vetting) == 1


# ---------------------------------------------------------------- network

BULL = "xenium-human-kidney-igan-bull2024-20260516"


@pytest.fixture
def online(env):
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    try:
        urllib.request.urlopen(cartostore.INDEX_URL, timeout=10).close()
    except urllib.error.HTTPError:
        pass
    except OSError as e:
        pytest.skip(f"CartoStore not reachable: {e}")


@pytest.mark.network
def test_vet_smoke_on_cartostore(online, tmp_path, run_json):
    """bull2024 t12-f10 (three t12 models, small Sample): xk against t12-f24 and t12-f48 from the published model
    matrices, hexagon columns from the published hexagon PMTiles."""
    out = tmp_path / "f10"
    code, js = run_json("annotate", "evidence", BULL, "-l", "t12-f10", "--organism", "human", "--tissue",
                        "kidney (IgA nephropathy)", "--context-region", "none", "--vet", "--xk-bands", "0.60,0.30", "--empty-slot-frac", "0.9",
                        "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert sorted(r["vetting"]["stability_compared"]) == ["t12-f24", "t12-f48"]
    assert r["vetting"]["hexagons"]["n"] > 1000
    vt = pd.read_csv(f"{out}.vetting.tsv", sep="\t")
    assert len(vt) == 10 and vt["xk_min"].between(0, 1).all()
    assert vt["conc_top1"].between(0, 1).all() and vt["mass_frac"].sum() == pytest.approx(1.0, abs=1e-3)
