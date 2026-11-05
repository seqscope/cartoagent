"""Gene-level statistics (cartoagent/genestats.py) and `cartoagent genes count|score|enrich`."""

import json

import numpy as np
import pandas as pd
import pytest
from helpers.catalogs import make_multi, make_single
from shapely.geometry import box

from cartoagent import genestats as G, roi as roimod
from cartoagent.errors import UserFixableError


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


def _pts(parts):
    """points frame from [(gene, x array, y array)]."""
    return pd.DataFrame({"x": np.concatenate([p[1] for p in parts]), "y": np.concatenate([p[2] for p in parts]),
                         "gene": np.concatenate([[p[0]] * len(p[1]) for p in parts]),
                         "count": 1.0})


def _uniform(rng, n, x0=0, y0=0, x1=1000, y1=1000):
    return rng.uniform(x0, x1, n), rng.uniform(y0, y1, n)


# ---------------------------------------------------------------- localization

def test_localization_uniform_about_one_concentrated_twenty():
    rng = np.random.default_rng(0)
    ux, uy = _uniform(rng, 200_000)
    cx, cy = _uniform(rng, 500, 410, 410, 440, 440)          # all inside one 50 µm bin
    t = G.localization(_pts([("U", ux, uy), ("C", cx, cy)]), ["U", "C", "ABSENT"], 50).set_index("gene")
    assert t.loc["U", "localization"] == pytest.approx(1.0, abs=0.15)
    assert t.loc["C", "localization"] == pytest.approx(20.0)
    assert t.loc["C", "bins_half"] == 1
    assert t.loc["U", "bins_half"] == pytest.approx(200, rel=0.1)   # half of 400 equal bins
    assert t.loc["U", "n_tissue_bins"] == 400
    assert np.isnan(t.loc["ABSENT", "localization"])


def test_localization_bad_bin():
    with pytest.raises(UserFixableError):
        G.localization(_pts([("U", np.zeros(1), np.zeros(1))]), ["U"], 0)


# ---------------------------------------------------------------- surrogate markers

def test_mask_enrichment_recovers_planted_gene():
    rng = np.random.default_rng(1)
    parts = [("MARK", *_uniform(rng, 3000, 400, 400, 500, 500)),      # the structure: a 100 µm square
             ("SURR", *_uniform(rng, 2000, 400, 400, 500, 500)),      # planted surrogate marker
             ("FLAT", *_uniform(rng, 20000)),                         # uniform over the tissue
             ("RARE", *_uniform(rng, 10))]                            # below min_reference
    t, info = G.mask_enrichment(_pts(parts), "MARK", ["SURR", "FLAT", "RARE"], 20, 0.97,
                                bbox=(0, 0, 1000, 1000), min_reference=30)
    assert list(t["gene"]) == ["SURR", "FLAT"]
    s = t.set_index("gene")
    assert s.loc["SURR", "frac_in_mask"] == pytest.approx(1.0)
    assert s.loc["SURR", "enrichment"] == pytest.approx(1 / info["mask_share"])
    assert s.loc["FLAT", "enrichment"] == pytest.approx(1.0, abs=0.2)
    assert info["mask_share"] < G.MASK_WARN_SHARE
    assert info["threshold"] >= G.MASK_MIN_COUNT


def test_mask_enrichment_needs_marker_and_quantile():
    rng = np.random.default_rng(2)
    p = _pts([("A", *_uniform(rng, 100))])
    with pytest.raises(UserFixableError):
        G.mask_enrichment(p, "MARK", ["A"], 20, 0.97)
    with pytest.raises(UserFixableError):
        G.mask_enrichment(p, "A", ["A"], 20, 1.5)


def test_grow_does_not_wrap():
    m = np.zeros((5, 5), bool)
    m[0, 0] = True
    g = G._grow(m)
    assert g[:2, :2].all() and g.sum() == 4          # np.roll would also light the far edges


# ---------------------------------------------------------------- ROI enrichment

def test_roi_enrichment_background_excludes_roi():
    rng = np.random.default_rng(3)
    parts = [("IN", *_uniform(rng, 400, 100, 100, 200, 200)),      # only inside the ROI
             ("ALL", *_uniform(rng, 9000, 0, 0, 300, 300))]        # uniform over the background box
    roi = box(100, 100, 200, 200)
    bg = G.background_geom(roi, box(0, 0, 300, 300))
    t, info = G.roi_enrichment(_pts(parts), roi, bg, ["IN", "ALL", "NONE"])
    s = t.set_index("gene")
    assert info["roi_area"] == pytest.approx(1e4)
    assert info["background_area"] == pytest.approx(9e4 - 1e4)    # ROI removed from the background
    assert s.loc["IN", "n_background"] == 0                          # the ROI's molecules never count as background
    assert s.loc["IN", "n_roi"] == 400 and s.loc["IN", "share_in_roi"] == 1.0
    n_all_roi = s.loc["ALL", "n_roi"]
    assert n_all_roi + s.loc["ALL", "n_background"] == 9000
    assert s.loc["ALL", "enrichment_norm"] < 1.0                     # less than all molecules together
    assert s.loc["ALL", "enrichment"] == pytest.approx(
        (n_all_roi / 1e4) / ((s.loc["ALL", "n_background"] + 1) / 8e4))
    assert s.loc["NONE", "n_roi"] == 0 and s.loc["NONE", "enrichment"] == 0
    assert t.iloc[0]["gene"] == "IN"
    # default background: the ROI's bounding box minus the ROI -> empty for a box ROI
    assert G.background_geom(roi).is_empty


# ---------------------------------------------------------------- small helpers

def test_parse_zoom_and_match():
    assert G.parse_zoom("max") is None and G.parse_zoom("13") == 13 and G.parse_zoom(None) is None
    for bad in ("x", "40", "-1"):
        with pytest.raises(UserFixableError):
            G.parse_zoom(bad)
    found, miss = G.match_genes(["Prox1", "pcp4", "Nope"], ["PROX1", "Pcp4"])
    assert found == {"Prox1": "PROX1", "pcp4": "Pcp4"} and miss == ["Nope"]


def test_gene_table_reads_gn_field(env):
    folder = make_single(env / "old")
    (folder / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": "NPHS1", "gn": 7, "bin": 1}, {"gene": "UMOD", "gn": 3, "bin": 2}]))
    from cartoagent.dataset import open_dataset
    t = G.gene_table(open_dataset(str(folder)))
    assert dict(zip(t["gene"], t["count"])) == {"NPHS1": 7, "UMOD": 3}


def test_load_points_runs_punkst_at_the_zoom(toy):
    from cartoagent import tools
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(toy))
    tools.configure(dry_run=True)
    try:
        df = G.load_points(ds, genes=["UMOD"], bounds=(0, 0, 50, 40), zoom=13)
        cmds = tools.commands_run()
    finally:
        tools.configure()
    assert len(df) == 0 and list(df.columns) == ["x", "y", "gene", "count"]
    assert len(cmds) == 1
    c = cmds[0]
    assert "export-pmtiles" in c and "genes_bin1.pmtiles" in c and "--zoom 13" in c
    assert "--xmin 0" in c and "--xmax 50" in c and ".z13" in c


# ---------------------------------------------------------------- commands

@pytest.fixture
def toy(env):
    folder = make_single(env / "single")
    (folder / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": g, "count": c, "bin": 1} for g, c in (("NPHS1", 100), ("UMOD", 300), ("LRP2", 50))]))
    return folder


def test_genes_count(toy, env, run_json):
    multi = make_multi(env / "multi")
    out = env / "res" / "c"
    code, js = run_json("genes", "count", str(toy), str(multi), "-g", "umod,NPHS1,XYZ", "-o", str(out))
    assert code == 0, js
    t = pd.read_csv(f"{out}.genes_count.tsv", sep="\t")
    s = t[t["dataset"] == "toy-single"].set_index("gene")
    assert s.loc["umod", "gene_in_dataset"] == "UMOD" and s.loc["umod", "count"] == 300
    assert s.loc["umod", "count_rank"] == 1 and s.loc["NPHS1", "count_rank"] == 2
    assert s.loc["XYZ", "present"] == 0
    assert set(t[t["dataset"] == "toy-multi"]["sample"]) == {"a", "b"}   # every Sample without --sample
    assert (env / "res" / "c.genes_count.provenance.json").exists()
    code, js = run_json("genes", "count", "-g", "UMOD")
    assert code == 4


def test_genes_score_command(toy, env, monkeypatch, run_json):
    rng = np.random.default_rng(4)
    seen = {}

    def fake_points(ds, genes=None, bounds=None, zoom=None, refresh=False):
        seen.update(genes=genes, zoom=zoom)
        df = _pts([("UMOD", *_uniform(rng, 50_000)), ("NPHS1", *_uniform(rng, 200, 0, 0, 40, 40))])
        df.attrs["sources"] = ["fake"]
        return df

    monkeypatch.setattr(G, "load_points", fake_points)
    out = env / "res" / "s"
    code, js = run_json("genes", "score", str(toy), "-g", "UMOD,nphs1,XYZ", "-o", str(out))
    assert code == 0, js
    assert seen == {"genes": ["UMOD", "NPHS1"], "zoom": 13}
    t = pd.read_csv(f"{out}.genes_score.tsv", sep="\t").set_index("gene")
    assert t.loc["UMOD", "localization"] == pytest.approx(1.0, abs=0.2)
    assert t.loc["nphs1", "localization"] == pytest.approx(20.0)
    assert np.isnan(t.loc["XYZ", "localization"]) and t.loc["XYZ", "present"] == 0
    assert (t["zoom"] == 13).all()
    assert js["result"]["bin_um"] == 50.0
    assert any(g["key"] == "score_bin_um" and g["class"] == "CONVENTION" for g in js["result"]["gates"])


def _write_roi(path, geom, name):
    roimod.write_roi(path, geom, name)
    return str(path)


def test_genes_enrich_roi_mode(toy, env, monkeypatch, run_json):
    rng = np.random.default_rng(5)
    seen = {}

    def fake_points(ds, genes=None, bounds=None, zoom=None, refresh=False):
        seen.update(genes=genes, bounds=bounds, zoom=zoom)
        return _pts([("UMOD", *_uniform(rng, 300, 10, 10, 20, 20)),
                     ("NPHS1", *_uniform(rng, 3000, 0, 0, 40, 40))])

    monkeypatch.setattr(G, "load_points", fake_points)
    roi = _write_roi(env / "roi.geojson", box(10, 10, 20, 20), "r")
    bg = _write_roi(env / "bg.geojson", box(0, 0, 40, 40), "bg")
    out = env / "res" / "e"
    code, js = run_json("genes", "enrich", str(toy), "--roi", roi, "--background", bg, "--min-roi", "1",
                        "-o", str(out))
    assert code == 0, js
    assert seen["genes"] is None and seen["zoom"] == 14
    assert tuple(seen["bounds"]) == pytest.approx((0, 0, 40, 40))
    t = pd.read_csv(f"{out}.genes_enrich.tsv", sep="\t").set_index("gene")
    assert t.loc["UMOD", "n_background"] == 0 and t.loc["UMOD", "n_roi"] == 300
    assert t.loc["UMOD", "total_count"] == 300
    assert t.loc["LRP2", "n_roi"] == 0
    assert t.loc["NPHS1", "n_roi"] + t.loc["NPHS1", "n_background"] == 3000
    info = js["result"]["info"]
    assert info["background_area"] == pytest.approx(1600 - 100)
    assert js["result"]["top"][0]["gene"] == "UMOD"
    # modes are exclusive
    code, js = run_json("genes", "enrich", str(toy), "--roi", roi, "--mask-gene", "UMOD", "-o", str(out))
    assert code == 4
    code, js = run_json("genes", "enrich", str(toy), "-o", str(out))
    assert code == 4


def test_genes_enrich_mask_mode_with_reference(toy, env, monkeypatch, run_json, caplog):
    ref = make_single(env / "ref", id_="toy-reference")
    (ref / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": g, "count": 1000, "bin": 1} for g in ("NPHS2", "Nphs1", "UMOD", "PODXL")]))
    rng = np.random.default_rng(6)
    seen = {}

    def fake_points(ds, genes=None, bounds=None, zoom=None, refresh=False):
        seen.update(dataset=ds.name, genes=genes, bounds=bounds)
        return _pts([("NPHS2", *_uniform(rng, 3000, 400, 400, 500, 500)),
                     ("Nphs1", *_uniform(rng, 2000, 400, 400, 500, 500)),
                     ("UMOD", *_uniform(rng, 20000, 0, 0, 1000, 1000))])

    monkeypatch.setattr(G, "load_points", fake_points)
    out = env / "res" / "m"
    code, js = run_json("genes", "enrich", str(toy), "--mask-gene", "NPHS2", "--reference", str(ref),
                        "--bbox", "0,0,1000,1000", "-o", str(out))
    assert code == 4 and "mask_quantile" in js["message"] and "--quantile" in js["message"]   # tuned: no default
    code, js = run_json("genes", "enrich", str(toy), "--mask-gene", "NPHS2", "--reference", str(ref),
                        "--bbox", "0,0,1000,1000", "--quantile", "0.97", "-o", str(out))
    assert code == 0, js
    assert seen["dataset"] == "toy-reference"
    assert set(seen["genes"]) == {"NPHS2", "Nphs1", "UMOD"}       # panel genes found in the reference + marker
    t = pd.read_csv(f"{out}.genes_enrich.tsv", sep="\t")
    assert t.iloc[0]["gene"] == "NPHS1" and t.iloc[0]["gene_in_reference"] == "Nphs1"
    assert t.iloc[0]["count_in_panel"] == 100
    r = js["result"]
    assert r["reference"]["dataset"] == "toy-reference"
    assert r["info"]["mask_share"] < 0.25
    assert {g["key"] for g in r["gates"]} >= {"mask_quantile", "mask_bin_um", "mask_min_reference"}
    # a mask over a quarter of the tissue is warned about
    code, js = run_json("genes", "enrich", str(toy), "--mask-gene", "NPHS2", "--reference", str(ref),
                        "--bbox", "380,380,520,520", "--quantile", "0.97", "-o", str(out))
    assert code == 0, js
    assert any("mask covers" in w for w in js["warnings"])


def test_genes_dry_run_lists_commands_and_writes_nothing(toy, env, run_json):
    """--dry-run lists the punkst exports of score and both enrich modes and writes no TSV or provenance."""
    out = env / "res" / "dry"
    code, js = run_json("--dry-run", "genes", "score", str(toy), "-g", "UMOD,NPHS1", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["dry_run"] and any("export-pmtiles" in c and "--zoom 13" in c for c in r["commands"])
    roi = _write_roi(env / "roi.geojson", roimod.circle(20, 20, 10), "r")   # background: its bounding box
    code, js = run_json("--dry-run", "genes", "enrich", str(toy), "--roi", roi, "-g", "UMOD", "-o", str(out))
    assert code == 0, js.get("message")
    assert js["result"]["dry_run"] and js["result"]["mode"] == "roi"
    assert any("export-pmtiles" in c for c in js["result"]["commands"])
    code, js = run_json("--dry-run", "genes", "enrich", str(toy), "--mask-gene", "UMOD", "--bbox", "0,0,50,40",
                        "--quantile", "0.97", "-o", str(out))
    assert code == 0, js                               # no false "no molecules read for the mask"
    assert js["result"]["dry_run"] and js["result"]["mode"] == "mask"
    assert any("export-pmtiles" in c for c in js["result"]["commands"])
    code, js = run_json("--dry-run", "genes", "count", str(toy), "-g", "UMOD", "-o", str(out))
    assert code == 0, js
    assert js["result"]["dry_run"]
    assert not (env / "res").exists() or not any((env / "res").iterdir())
