"""Integration tests on a real local Run directory (ADR 0010; design 06.md section 5.2, items 1-3, 5 and 7-10).

Marker `localdata`: skipped unless CARTOAGENT_TEST_RUN_DIR names a Run directory (fic/samples/<s>/ficture.params.json
and a cartl/ Catalog). Optional:
- CARTOAGENT_TEST_ROI: a GeoJSON ROI in µm (default: a 200 µm box at the centre of the Sample);
- CARTOAGENT_TEST_PUBLIC_COPY: the public copy reference (CartoStore id or s3:// Catalog URL) when the run's public copy
  is found only through a Runbook Alias `public:` (its id is not in the CartoStore index and it has no metainfo.yaml
  source).

The forms of item 7 (nested fic/fic) and 8 (fic/ with no cartl/ Catalog) are built in tmp_path from symlinks to the
run's fic/ folder; nothing in the Run directory is written. The tests share one CARTOAGENT_CACHE per module (the ROI
extracts are reused; a test where an empty cache matters gets its own) and run with CARTOAGENT_OFFLINE=1, except
the `network` ones (the public copy and the https route). The de region and sc mex comparisons of item 3 are in
tests/test_de_fic.py, the 200 µm box molecule comparison in tests/test_molecules.py.

Measured on Xenium bull2024 rep1 (20260615-sc and 20260516 runs, glom_2 ROI): 11,665 molecules on both Routes and
on the https route of the public copy, per-(gene, K) masses within 1e-9, composition fractions within 1e-8, markers
pseudobulks equal, draw factors 99.0-99.4 % of the pixels drawn by both identical (draw genes 100 %). In the 200 µm
centre box 2 of 7,278 molecules lie on the box edge on one Route only. About 20 s with the network tests."""

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import cli, tools
from cartoagent import dataset as D
from cartoagent import molecules as M
from cartoagent.errors import UserFixableError
from test_dataset import _skip_network  # noqa: F401  (autouse fixture: skips network tests offline)

pytestmark = pytest.mark.localdata

RB = "localdata-rb"


# ---------------------------------------------------------------- fixtures and helpers

@pytest.fixture(scope="module")
def run_root():
    return Path(os.environ["CARTOAGENT_TEST_RUN_DIR"]).absolute()


@pytest.fixture(scope="module")
def shared_cache(tmp_path_factory):
    return tmp_path_factory.mktemp("localdata-cache")


@pytest.fixture(autouse=True)
def _env(request, monkeypatch, shared_cache):
    """Module cache; offline unless the test is marked `network`; punkst required."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(shared_cache))
    if request.node.get_closest_marker("network"):
        if D.offline():
            pytest.skip("network test: CARTOAGENT_OFFLINE is set")
    else:
        monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    monkeypatch.delenv("CARTOAGENT_LAMBDA", raising=False)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    D._read_metainfo.cache_clear()
    tools.configure()
    if tools.find_binary("punkst") is None:
        pytest.skip("punkst not installed")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """An isolated Workspace (personal/) for Runbook Aliases; the cache stays the module's. The tools found in the
    real checkout are pinned first (CARTOAGENT_<TOOL>), since the fake checkout has no extern/."""
    for tool in tools.KNOWN_TOOLS:
        found = tools.find_binary(tool)
        if found:
            monkeypatch.setenv(f"CARTOAGENT_{tool.upper()}", found)
    home, ws = tmp_path / "checkout", tmp_path / "ws"
    (home / "runbooks").mkdir(parents=True)
    (ws / "personal").mkdir(parents=True)
    (ws / "groups").mkdir()
    monkeypatch.setenv("CARTOAGENT_HOME", str(home))
    monkeypatch.setenv("CARTOAGENT_WORKSPACE", str(ws))
    monkeypatch.delenv("CARTOAGENT_PRIVATE", raising=False)
    return ws


def _runbook(ws, datasets):
    folder = ws / "personal" / RB
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "runbook.yaml").write_text(yaml.safe_dump({"name": RB, "title": RB, "datasets": datasets}))
    return folder


def _public_copy_hint():
    return (os.environ.get("CARTOAGENT_TEST_PUBLIC_COPY") or "").strip() or None


def _open_with_public_copy(root, ws):
    """(Dataset, CLI args naming it): the run itself, or through an Alias {local, public} when
    CARTOAGENT_TEST_PUBLIC_COPY is set."""
    hint = _public_copy_hint()
    if hint is None:
        return D.open_dataset(str(root)), ["-d", str(root)]
    _runbook(ws, {"run": {"local": str(root), "public": hint}})
    return D.open_dataset("run", runbook=RB), ["-d", "run", "--runbook", RB]


@pytest.fixture(scope="module")
def roi_path(tmp_path_factory, run_root):
    p = os.environ.get("CARTOAGENT_TEST_ROI")
    if p:
        return Path(p)
    import shapely.geometry as sg
    x0, y0, x1, y1 = D.open_dataset(str(run_root)).bbox()
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    out = tmp_path_factory.mktemp("roi") / "box.geojson"
    out.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "box"},
         "geometry": sg.mapping(sg.box(cx - 100, cy - 100, cx + 100, cy + 100))}]}))
    return out


def _single_molecule_decodes(ds):
    from cartoagent import fic as ficmod
    out = []
    for lid in ds.layer_ids():
        if lid.endswith("-cell") or ds.entry(lid).get("local_only"):
            continue
        p = ds.pixel_decode(lid, record=False)
        if p is not None and ficmod.is_single_molecule(p):
            out.append(lid)
    return out


def _lda(ds):
    """The last single-molecule decode of an LDA model (else of any model): the Layer most tests use."""
    lays = _single_molecule_decodes(ds)
    lda = [lid for lid in lays if ds.entry(lid).get("kind") == "lda"]
    return (lda or lays)[-1]


def _edge_allowance(n):
    """Molecules that may fall on one side of an ROI edge only, out of n: tile-op snaps a GeoJSON region to a
    0.1 µm grid on the fic route, and PMTiles coordinates are quantized (molecules.py docstring)."""
    return max(5.0, 1e-3 * n)


def _masses(df, lid):
    rows = []
    for i in (1, 2, 3):
        k, p = f"{lid}_K{i}", f"{lid}_P{i}"
        m = df[k].to_numpy() >= 0
        rows.append(pd.DataFrame({"gene": df["gene"].astype(str).to_numpy()[m], "K": df[k].to_numpy()[m],
                                  "w": df["count"].to_numpy(float)[m] * df[p].to_numpy(float)[m]}))
    return pd.concat(rows).groupby(["gene", "K"])["w"].sum()


def _pair(p, q, tol=0.03):
    """One-to-one molecule pairs of two tables (same gene, within tol µm): (p rows, q rows, unpaired p, unpaired q)."""
    cats = pd.Index(p["gene"].astype(str).unique()).union(pd.Index(q["gene"].astype(str).unique()))
    gp = pd.Categorical(p["gene"].astype(str), categories=cats).codes
    gq = pd.Categorical(q["gene"].astype(str), categories=cats).codes
    i, j = M.nn_match(p["x"], p["y"], gp, q["x"], q["y"], gq, tol)
    return (p.iloc[i].reset_index(drop=True), q.iloc[j].reset_index(drop=True),
            len(p) - len(i), len(q) - len(j))


def _assert_masses_equal(a, b, lays, rtol):
    pa, pb, ua, ub = _pair(a, b)
    assert ua + ub <= _edge_allowance(len(a)), (ua, ub)
    assert (pa["count"].to_numpy() == pb["count"].to_numpy()).all()
    assert np.abs(pa[["x", "y"]].to_numpy(float) - pb[["x", "y"]].to_numpy(float)).max() <= 0.03
    for lid in lays:
        j = pd.concat([_masses(pa, lid).rename("a"), _masses(pb, lid).rename("b")], axis=1).fillna(0.0)
        rel = (j.a - j.b).abs() / j.max(axis=1).clip(lower=1e-12)
        assert rel.max() <= rtol, (lid, rel.max())


def _cli(argv):
    code, payload = cli.invoke(["--json", *argv])
    return code, payload


def _png(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


# ---------------------------------------------------------------- item 1: the -d forms and the public copy

def test_every_form_opens_the_same_dataset(run_root):
    """<run>, <run>/fic, <run>/cartl, <run>/cartl/samples/<s> and its catalog.yaml give the same Dataset in Access
    mode local-run, with the fic Sample set; the fic Sample name is accepted as --sample."""
    first = D.open_dataset(str(run_root))
    assert first.access["mode"] == "local-run" and first.access["fic"] and first.fic_sample
    cat = Path(first.catalog_url)
    forms = [run_root, run_root / "fic", run_root / "cartl", cat.parent, cat]
    for f in forms:
        ds = D.open_dataset(str(f))
        assert (ds.id, ds.sample, ds.catalog_url, ds.fic_sample) == \
            (first.id, first.sample, first.catalog_url, first.fic_sample), f
        assert ds.access["mode"] == "local-run" and ds.access["catalog_local"] and ds.run_root == run_root
    assert D.open_dataset(str(run_root), sample=first.fic_sample).sample == first.sample
    code, payload = _cli(["info", "-d", str(run_root)])
    assert code == 0, payload
    res = payload["result"]
    assert res["mode"] == "local-run" and "fic" in res["capabilities"]["routes"]


@pytest.mark.network
def test_public_copy_checks_pass(run_root, workspace):
    """The run's public copy (metainfo source, CartoStore index or the Alias `public:` of CARTOAGENT_TEST_PUBLIC_COPY)
    has the run's id and passes every check; the browser then launches from the public copy."""
    ds, _ = _open_with_public_copy(run_root, workspace)
    public_copy = ds.public_copy()
    if public_copy is None and _public_copy_hint() is None:
        pytest.skip(f"no public copy found ({ds.access['public_copy_problem']}); set CARTOAGENT_TEST_PUBLIC_COPY")
    assert public_copy is not None, ds.access["public_copy_problem"]
    assert public_copy["id"] == ds.id and D.is_remote(public_copy["catalog_url"])
    for name in ("id", "models", "bbox"):
        assert public_copy["checks"][name]["ok"] is True, (name, public_copy["checks"][name])
    assert public_copy["checks"]["sha256"]["ok"] in (True, None)
    assert ds.access["browser"] and ds.access["launch_from"] == "public_copy"
    assert "model_values" not in public_copy["checks"]   # model tables are compared only when the browser is asked
    assert ds.capabilities()["browser"] == "public_copy"


# ---------------------------------------------------------------- item 2: molecules in the ROI on both Routes

def test_roi_molecules_routes_agree(run_root, roi_path):
    """In the ROI: the fic route reads raw coordinates; it and the local PMTiles route hold the same molecules
    (paired within 0.03 µm, same gene and count), with per-(gene, K) masses equal within 1e-9 for every
    single-molecule decode; the provenance record names the concrete route and the fic files read."""
    ds = D.open_dataset(str(run_root))
    lays = _single_molecule_decodes(ds)
    assert lays, "no single-molecule decode in the Run directory"
    a = M.load_molecules(ds, rois=[roi_path], layers=lays, source="fic")
    rec = ds.provenance_record(route=a.attrs["route"])
    b = M.load_molecules(ds, rois=[roi_path], layers=lays, source="pmtiles")
    assert a.attrs["route"] == "fic" and a.attrs["coord_mode"] == "raw"
    assert b.attrs["route"] == "pmtiles" and b.attrs["coord_mode"] == "pmtiles"
    assert len(a) > 0 and abs(len(a) - len(b)) <= _edge_allowance(len(a)), (len(a), len(b))
    _assert_masses_equal(a, b, lays, 1e-9)
    assert rec["route"] == "fic" and rec["input_kind"] == "local-run"
    assert any(f.endswith(".tiled") or ".tiled." in f for f in rec["fic_files"]), rec["fic_files"]
    assert M.choose_source(ds, lays) == "fic"


@pytest.mark.network
def test_roi_molecules_agree_with_the_https_route(run_root, roi_path, workspace):
    """The same ROI read from the public copy over https (its PMTiles) equals the fic route."""
    ds, _ = _open_with_public_copy(run_root, workspace)
    public_copy = ds.public_copy()
    if public_copy is None:
        pytest.skip(f"no public copy ({ds.access['public_copy_problem']}); set CARTOAGENT_TEST_PUBLIC_COPY")
    tds = ds._open_public_copy(public_copy["catalog_url"])
    assert tds.access["mode"] == "remote" and not tds.access["fic"]
    lays = [lid for lid in _single_molecule_decodes(ds) if lid in tds.layer_ids()]
    assert lays
    a = M.load_molecules(ds, rois=[roi_path], layers=lays, source="fic")
    b = M.load_molecules(tds, rois=[roi_path], layers=lays, source="auto")
    assert b.attrs["route"] == "pmtiles"
    _assert_masses_equal(a, b, lays, 1e-9)


# ---------------------------------------------------------------- item 3: summaries agree across Routes

def test_composition_probdot_equals_molecule_tables(run_root, roi_path, tmp_path):
    """composition in the ROI: punkst prob-dot marginals (fic) = the fic molecule table (--from-molecules), per
    label (fractions within the TSV's 6 significant digits, 2e-6; the same totals). The local PMTiles route agrees
    up to the molecules on the ROI edge (see _edge_allowance): measured 0 in the glom_2 ROI, 2 of 7,278 in the
    200 µm centre box of the 20260615-sc run."""
    ds = D.open_dataset(str(run_root))
    lays = ",".join(_single_molecule_decodes(ds))
    tabs = {}
    for name, extra in (("probdot", ["--source", "fic"]), ("table", ["--source", "fic", "--from-molecules"]),
                        ("pmtiles", ["--source", "pmtiles"])):
        code, payload = _cli(["composition", "-d", str(run_root), "-r", str(roi_path), "--layers", lays, *extra,
                              "-o", str(tmp_path / name)])
        assert code == 0, payload
        assert payload["result"]["route"] == ("pmtiles" if name == "pmtiles" else "fic")
        assert ("prob-dot" in str(payload["result"].get("method"))) == (name == "probdot"), payload["result"]
        tabs[name] = pd.read_csv(tmp_path / f"{name}.composition.tsv", sep="\t")
    key = ["roi", "layer", "K"]
    ref = tabs["probdot"].set_index(key).sort_index()
    n = float(ref["total_count"].max())
    for name in ("table", "pmtiles"):
        other = tabs[name].set_index(key).sort_index()
        assert list(other.index) == list(ref.index)
        e = 0.0 if name == "table" else _edge_allowance(n)
        assert (other["total_count"] - ref["total_count"]).abs().max() <= e, name
        assert np.allclose(other["fraction"], ref["fraction"], rtol=0, atol=2e-6 + 2 * e / n), name
        assert np.allclose(other["mass"], ref["mass"], rtol=1e-5, atol=1e-3 + e), name
        assert np.allclose(other["coverage"], ref["coverage"], rtol=0, atol=2e-5 + 2 * e / n), name


def test_markers_pseudobulk_agrees_across_routes(run_root, roi_path):
    """markers' pseudobulk of the ROI (a decode Layer and a '-cell' Layer) is the same on both Routes, up to the
    molecules on the ROI edge: no gene x label entry moves by more than _edge_allowance, nor the whole table by
    more than twice it (measured: identical in glom_2; 2 molecules in the centre box)."""
    from cartoagent import layers as L
    from cartoagent import roi as roimod
    from cartoagent.commands import markers as MK
    ds = D.open_dataset(str(run_root))
    roi = roimod.load_rois(roi_path)[0]
    lids = [_lda(ds)] + [f"{c}-cell" for c in ds.cell_models[:1]]
    for lid in lids:
        ly = L.resolve(ds, lid)
        pf = MK.pseudobulk(ds, ly, roi=roi, source="fic")
        pp = MK.pseudobulk(ds, ly, roi=roi, source="pmtiles")
        assert pf.attrs["route"] == "fic" and pp.attrs["route"] == "pmtiles"
        genes = pf.index.union(pp.index)
        a = pf.reindex(index=genes, fill_value=0.0)
        b = pp.reindex(index=genes, columns=a.columns, fill_value=0.0)
        tot = float(a.to_numpy().sum())
        assert tot > 0
        e = _edge_allowance(tot)
        diff = np.abs(a.to_numpy(float) - b.to_numpy(float))
        assert diff.max() <= e + 1e-6 and diff.sum() <= 2 * e + 1e-6, (lid, diff.max(), diff.sum())


def test_hexagons_from_results_equal_export_polygon(run_root, roi_path):
    """load_hexes: the run's results table (fic) and pmpoint export-polygon on the hex PMTiles give the same theta
    (1e-4) for the hexagons whose centres match (within 1 µm); >= 90 % of the fic hexagons find a match."""
    from scipy.spatial import cKDTree
    ds = D.open_dataset(str(run_root))
    mid = ds.entry(_lda(ds))["id"]
    if ds.hex_results(mid, record=False) is None or ds.hex_pmtiles(mid) is None:
        pytest.skip(f"{mid}: no results table or no hex PMTiles")
    h1 = M.load_hexes(ds, rois=[roi_path], model=mid, source="fic")
    h2 = M.load_hexes(ds, rois=[roi_path], model=mid, source="pmtiles")
    assert h1.attrs["route"] == "fic" and h2.attrs["route"] == "pmtiles" and len(h1)
    d, i = cKDTree(h2[["x", "y"]].to_numpy(float)).query(h1[["x", "y"]].to_numpy(float))
    ok = d < 1.0
    assert ok.mean() >= 0.9, ok.mean()
    ks = [c for c in h1.columns if isinstance(c, (int, np.integer))]
    assert ks and np.allclose(h1.loc[ok, ks].to_numpy(float), h2.iloc[i[ok]][ks].to_numpy(float), atol=1e-4)


def _drawn_agreement(pa, pb):
    """(drawn px a, drawn px b, share of the pixels drawn by both that are identical)."""
    assert pa.shape == pb.shape
    da, db = pa.sum(axis=2) > 0, pb.sum(axis=2) > 0
    both = da & db
    same = (pa == pb).all(axis=2) & both
    return int(da.sum()), int(db.sum()), float(same.sum()) / max(int(both.sum()), 1)


def test_draw_factors_and_genes_agree_across_routes(run_root, roi_path, tmp_path):
    """draw factors (a decode Layer: its .bin on fic, the genes PMTiles on pmtiles) and draw genes (the tiled
    molecules vs the gene PMTiles) render the ROI on both Routes; >= 98 % of the pixels drawn by both are identical
    and the drawn pixel counts differ by <= 2 %."""
    ds = D.open_dataset(str(run_root))
    lid = _lda(ds)
    tiled = pd.read_csv(f"{ds.tiled_prefix(record=False)}.features.tsv", sep="\t", header=None)
    tiled = tiled.sort_values(1, ascending=False)            # the most abundant genes on both gene lists
    panel = [g for g in tiled[0].astype(str) if g in set(ds.genes()["gene"].astype(str))]
    genes = ",".join(panel[:3])
    for what, extra in (("factors", ["--layers", lid]), ("genes", ["--genes", genes])):
        imgs = {}
        for src in ("fic", "pmtiles"):
            out = tmp_path / f"{what}.{src}"
            code, payload = _cli(["draw", what, "-d", str(run_root), "-r", str(roi_path), "--pad", "10",
                                  "--source", src, "-o", str(out), *extra])
            assert code == 0, payload
            pngs = sorted(tmp_path.glob(f"{what}.{src}.*.png"))
            assert pngs, f"no PNG for draw {what} --source {src}"
            imgs[src] = _png(pngs[0])
            prov = json.loads(next(tmp_path.glob(f"{what}.{src}.*provenance.json")).read_text())
            assert prov["inputs"]["dataset"]["route"] == src, prov["inputs"]["dataset"]
        na, nb, same = _drawn_agreement(imgs["fic"], imgs["pmtiles"])
        assert na > 0 and abs(na - nb) <= 0.02 * max(na, nb), (what, na, nb)
        assert same >= 0.98, (what, same)


# ---------------------------------------------------------------- item 5: CartoScope through the public copy

@pytest.mark.network
def test_cartoscope_launches_the_public_copy(run_root, roi_path, workspace, tmp_path):
    """`cartoscope url` gives the public copy's Launch URL; `cartoscope stage` stages the ROI with the public copy's
    catalogId and records the public copy; `script review-session` builds against the public copy."""
    ds, dargs = _open_with_public_copy(run_root, workspace)
    public_copy = ds.public_copy()
    if public_copy is None:
        pytest.skip(f"no public copy ({ds.access['public_copy_problem']}); set CARTOAGENT_TEST_PUBLIC_COPY")
    code, payload = _cli(["cartoscope", "url", *dargs])
    assert code == 0, payload
    res = payload["result"]
    assert res["launch_from"] == "public_copy" and res["access_mode"] == "local-run"
    assert res["url"].endswith(public_copy["cartoscope_uri"]) and res["public_copy"]["id"] == public_copy["id"]
    mv = res["public_copy"]["checks"]["model_values"]     # every shared model, value by value
    assert mv["ok"] is True and set(public_copy["checks"]["models"]["common"]) <= set(mv["models"])
    assert all(r["ok"] for r in mv["models"].values()), mv["problems"]
    stage = tmp_path / "stage"
    code, payload = _cli(["cartoscope", "stage", *dargs, "-r", str(roi_path), "-o", str(stage)])
    assert code == 0, payload
    res = payload["result"]
    assert res["launch_from"] == "public_copy" and res["catalog_id"] == public_copy["id"]
    assert res["public_copy"]["id"] == public_copy["id"]
    prov = json.loads(next(stage.glob("*.provenance.json")).read_text())
    rec = prov["inputs"]["dataset"]
    assert rec["input_kind"] == "local-run" and rec["public_copy"]["id"] == public_copy["id"]
    model = public_copy["checks"]["models"]["common"][0]
    first = sorted(p.stem for p in (stage / "per_roi").glob("*.geojson"))[0].split("_", 1)[1]
    code, payload = _cli(["cartoscope", "script", "review-session", *dargs, "--rois", str(stage),
                          "--layers-under", f"factor:{model}", "--first-roi", first,
                          "-o", str(tmp_path / "session.js")])
    assert code == 0, payload
    assert payload["result"]["launch_from"] == "public_copy" and (tmp_path / "session.js").is_file()


# ---------------------------------------------------------------- item 7: nested fic/fic

def _nested(tmp_path, run_root):
    c = tmp_path / "nested"
    (c / "fic").mkdir(parents=True)
    (c / "fic" / "fic").symlink_to(run_root / "fic", target_is_directory=True)
    return c


def test_nested_fic_needs_the_inner_folder(run_root, tmp_path, monkeypatch):
    """-d <dir> whose FICTURE2 output is <dir>/fic/fic exits 4 with the hint; -d <dir>/fic (fic/ with no cartl/
    Catalog) offline and without a public copy exits 4 naming the ways to supply a public Catalog."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "empty-cache"))
    c = _nested(tmp_path, run_root)
    code, payload = _cli(["info", "-d", str(c)])
    assert code == 4 and f"pass -d {c}/fic" in payload["message"], payload
    code, payload = _cli(["info", "-d", str(c / "fic")])
    assert code == 4 and "public:" in payload["message"] and "metainfo.yaml" in payload["message"], payload


@pytest.mark.network
def test_nested_fic_opens_with_a_public_alias(run_root, tmp_path, workspace):
    """-d <dir>/fic opens as local-fic when paired with the public copy (Alias public:, or found by id): the public copy
    is the Catalog of record and the fic route reads the run."""
    ref = D.open_dataset(str(run_root))
    public_copy = _open_with_public_copy(run_root, workspace)[0].public_copy()
    if public_copy is None:
        pytest.skip("no public copy; set CARTOAGENT_TEST_PUBLIC_COPY")
    c = _nested(tmp_path, run_root)
    _runbook(workspace, {"nested": {"local": str(c / "fic"), "public": public_copy["catalog_url"]}})
    ds = D.open_dataset("nested", runbook=RB)
    assert ds.access["mode"] == "local-fic" and ds.access["fic"] and ds.fic_sample == ref.fic_sample
    assert ds.catalog_url == public_copy["catalog_url"] and ds.access["launch_from"] == "public_copy"
    assert M.choose_source(ds, [_lda(ref)]) == "fic"


# ---------------------------------------------------------------- item 8: fic/ without a cartl/ Catalog

def _fic_only(tmp_path, run_root):
    d = tmp_path / "ficonly"
    d.mkdir()
    (d / "fic").symlink_to(run_root / "fic", target_is_directory=True)
    return d


def test_fic_only_without_a_public_copy_exits_4(run_root, tmp_path, monkeypatch):
    """fic/ alone, offline with an empty cache (no index, no public copy): exit 4 naming Alias public:, metainfo
    source.catalog and the CartoStore id; no Catalog is synthesized."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "empty-cache"))
    d = _fic_only(tmp_path, run_root)
    code, payload = _cli(["composition", "-d", str(d), "--bbox", "0,0,10,10", "-o", str(tmp_path / "x")])
    assert code == 4, payload
    msg = payload["message"]
    assert "public:" in msg and "source.catalog" in msg and "CartoStore" in msg and "synthesized" in msg


@pytest.mark.network
def test_fic_only_pairs_with_the_public_copy(run_root, roi_path, tmp_path, workspace):
    """fic/ alone with the public copy (index id, or the Alias public: of CARTOAGENT_TEST_PUBLIC_COPY): Access mode
    local-fic, the public copy's Catalog of record, the fic route by default, and the same ROI molecules as the full
    run."""
    full = D.open_dataset(str(run_root))
    d = _fic_only(tmp_path, run_root)
    hint = _public_copy_hint()
    if hint:
        _runbook(workspace, {"ficonly": {"local": str(d), "public": hint}})
        ds = D.open_dataset("ficonly", runbook=RB)
    else:
        try:
            ds = D.open_dataset(str(d))
        except UserFixableError as e:
            pytest.skip(f"public copy not found by id ({e}); set CARTOAGENT_TEST_PUBLIC_COPY")
    assert ds.access["mode"] == "local-fic" and not ds.access["catalog_local"] and D.is_remote(ds.catalog_url)
    lays = [_lda(full)]
    a = M.load_molecules(ds, rois=[roi_path], layers=lays)
    b = M.load_molecules(full, rois=[roi_path], layers=lays, source="fic")
    assert a.attrs["route"] == "fic" and len(a) == len(b)
    assert ds.provenance_record(route="fic")["input_kind"] == "local-fic"


# ---------------------------------------------------------------- item 9: no public copy -> no browser, fic still read

def test_no_public_copy_no_browser_but_fic(run_root, roi_path, tmp_path, monkeypatch):
    """Offline with an empty cache and no Alias, the public copy lookup misses: `cartoscope url` exits 4 listing the
    headless equivalents; the molecules still come through fic."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "empty-cache"))
    ds = D.open_dataset(str(run_root))
    assert ds.public_copy() is None and ds.access["public_copy_problem"]
    assert ds.capabilities()["browser"] is False
    code, payload = _cli(["cartoscope", "url", "-d", str(run_root)])
    assert code == 4, payload
    res = payload["result"]
    assert res["access_mode"] == "local-run" and res["public_copy_problem"] and res["headless"], res
    lid = _lda(ds)
    df = M.load_molecules(ds, rois=[roi_path], layers=[lid])
    assert df.attrs["route"] == "fic" and len(df) > 0


# ---------------------------------------------------------------- item 10: negatives

def test_lambda_never_takes_fic(run_root, roi_path, tmp_path, monkeypatch):
    """Through the Lambda handler on the Run directory: --source fic exits 4 naming Lambda; auto reads PMTiles."""
    from cartoagent import lambda_handler
    monkeypatch.setattr(lambda_handler, "WORKDIR", str(tmp_path / "work"))
    monkeypatch.chdir(tmp_path)
    lid = _lda(D.open_dataset(str(run_root)))
    base = ["composition", "-d", str(run_root), "-r", str(roi_path), "--layers", lid]
    out = lambda_handler.handler({"argv": [*base, "--source", "fic", "-o", str(tmp_path / "l1")]})
    assert out["exit_code"] == 4 and "Lambda" in out["message"], out
    out = lambda_handler.handler({"argv": [*base, "-o", str(tmp_path / "l2")]})
    assert out["exit_code"] == 0 and out["result"]["route"] == "pmtiles", out
    assert "CARTOAGENT_LAMBDA" not in os.environ


@pytest.mark.network
def test_fic_refused_on_the_remote_public_copy_and_mixed_routes(run_root, roi_path, tmp_path, workspace):
    """--source fic on the remote public copy exits 4; compare-models --spatial between the run and its public copy
    exits 4 with --source fic (the public copy side has no fic route) and uses PMTiles on both sides with auto."""
    ds, _ = _open_with_public_copy(run_root, workspace)
    public_copy = ds.public_copy()
    if public_copy is None:
        pytest.skip("no public copy; set CARTOAGENT_TEST_PUBLIC_COPY")
    lid = _lda(ds)
    code, payload = _cli(["composition", "-d", public_copy["catalog_url"], "-r", str(roi_path), "--layers", lid,
                          "--source", "fic", "-o", str(tmp_path / "remote")])
    assert code == 4 and "remote" in payload["message"], payload
    spec_a, spec_b = f"{run_root}:{lid}", f"{public_copy['catalog_url']}:{lid}"
    code, payload = _cli(["compare-models", "--a", spec_a, "--b", spec_b, "--spatial", "-r", str(roi_path),
                          "--source", "fic", "--no-plot", "-o", str(tmp_path / "cm-fic")])
    assert code == 4, payload
    code, payload = _cli(["compare-models", "--a", spec_a, "--b", spec_b, "--spatial", "-r", str(roi_path),
                          "--no-plot", "-o", str(tmp_path / "cm-auto")])
    assert code == 0 and payload["result"]["route"] == "pmtiles", payload
