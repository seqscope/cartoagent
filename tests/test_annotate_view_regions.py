"""`cartoagent annotate view build --regions` (region mode), `annotate view handoff | handoff-done` and the region
parts of the served page, offline.

Synthetic inputs only: the tissue-domains run of tests/helpers/tissue.py (one Sample, mocked residue fits; 24 tissues,
two thin strips of programs 24 and 25), a copy of it whose home stage marks programs kept (so it has fine domains),
and `domains partition` outputs written through the CLI from load_hexes-shaped frames (patched loader, toy Catalog)
on the run's own hexagons. Ported from the earlier analysis code:

  - test_build (tissue run): one region per tissue, each led by its own program in the factor mix, positive region
    genes holding the tissue's own genes, the right sections; RESIDUE / unstable beds are not regions; fine domains are
    the kept thin units (small) and the rescued large domain of a kept large program (rescued), never a non-rescued
    large domain or an unkept program's unit; home verdicts attached to the factors; no NaN in the page
  - test_build (partition): the partition's classes are the regions (class tokens, as `annotate packets` names them),
    its domains the fine domains, hexagon counts from the assignments; the store records both kinds
  - test_layers: several layers (tissue run, two partitions) kept in order on one frame; bed rounds from the beds
    file's `round` column; the alluvial ordering checked (bad orderings refuse before anything is written); a source
    on another lattice refuses
  - test_page: one inline script (node --check), no external URL, the region data block, the wompwomp credit, and
    the alluvial crossing score (aluCross, cut out of the script) equal to a brute-force pair count
and adds: region notes through the served page and `names merge`, the CartoScope hand-off (POST, CLI, done), the
refusals (layer names, missing assignments, a run without home, packets of another build, a partition whose labelled
ids are gone) and the CLI wiring with provenance.
"""

import base64
import gzip
import http.client
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from helpers import tissue as TP
from cartoagent import cli, labels as L, roi as roimod, tools
from cartoagent.annotate import view as VW
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_single
from helpers.frames import patch_loaders

BUILD = "feedfacecafebeef"
NAME = "syn.t18-f26"
GATES = ["--smooth", "1", "--min-hex", "20", "--alpha", "90", "--link-factor", "1.6"]
KEPT_FINE, RESCUED = (24, 25), 3


# ---------------------------------------------------------------- fixtures

@pytest.fixture(autouse=True)
def _restore_logging():
    import logging
    root = logging.getLogger()
    keep = (list(root.handlers), root.level)
    yield
    root.handlers[:] = keep[0]
    root.setLevel(keep[1])


def _hex_frame(xy, P, model="t12-f3"):
    """A load_hexes frame (roi x y topK topP 0..K-1) of the given hexagons and posteriors."""
    P = np.asarray(P, float)
    df = pd.DataFrame({"roi": "all", "x": xy[:, 0], "y": xy[:, 1], "topK": P.argmax(1).astype(int), "topP": P.max(1)})
    for k in range(P.shape[1]):
        df[k] = P[:, k]
    df.attrs.update({"model": model, "source": "fake"})
    return df


def _partition(tmp, frame, prefix, cos_cut):
    """`cartoagent domains partition` on a patched load_hexes (toy Catalog) -> PREFIX.geojson + assignments."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("CARTOAGENT_CACHE", str(tmp / "cache"))
        mp.delenv("CARTOAGENT_RUNBOOK", raising=False)
        patch_loaders(mp, hexes=frame)
        cat = make_single(tmp / "toy")
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", "domains", "partition", str(cat), "-m", "t12-f3", *GATES, "--cos-cut", str(cos_cut),
                      "-o", str(prefix)])
        assert e.value.code == 0
    tools.configure()
    return Path(f"{prefix}.geojson")


@pytest.fixture(scope="module")
def syn(tissue_run_one, tmp_path_factory):
    """The finished synthetic run (shared, read only), a copy with kept programs and a rescued domain, and two
    partitions of its hexagons (a fine and a coarse class cut). The copy sits in a new folder beside links to the
    shared run's other files: a run finds its hexagons relative to the folder of its config."""
    d = tmp_path_factory.mktemp("regions")
    run, cfgp = Path(tissue_run_one["run"]), tissue_run_one["cfg"]
    for f in Path(tissue_run_one["d"]).iterdir():
        if f.name != run.name:
            (d / f.name).symlink_to(f)
    kept = d / "kept"                              # the copy: programs kept, program RESCUED's large domains rescued
    shutil.copytree(run, kept)
    hv = pd.read_csv(kept / "home" / "home_verdicts.tsv", sep="\t")
    hv["kept"] = hv.factor.isin(KEPT_FINE) | ((hv.tier == "large") & (hv.factor == RESCUED))
    hv.loc[hv.factor.isin(KEPT_FINE), "presence"] = "program supported"
    hv.to_csv(kept / "home" / "home_verdicts.tsv", sep="\t", index=False)
    lt = pd.read_csv(kept / "home" / "large_domains.tsv.gz", sep="\t")
    lt["rescued"] = (lt.program == RESCUED).astype(int)
    with gzip.open(kept / "home" / "large_domains.tsv.gz", "wt") as fh:
        lt.to_csv(fh, sep="\t", index=False)
    co = np.load(run / "coarse" / "coarse_inputs.npz")
    frame = _hex_frame(co["xy"], co["P"])
    grp = np.zeros_like(co["P"])                   # a coarser model view: half of each row's mass on its group of 4
    grp[np.arange(len(grp)), (co["P"].argmax(1) // 4) * 4] = 1.0
    parts = d / "parts"
    parts.mkdir()
    fine = _partition(d, frame, parts / "fine", 0.95)
    coarse = _partition(d, _hex_frame(co["xy"], 0.5 * co["P"] + 0.5 * grp), parts / "coarse", 0.5)
    rows = np.load(next((run / "peel").glob("draw*/peel_syn_rows.npz")))
    beds = pd.read_csv(next((run / "peel").glob("draw*/peel_syn_beds.tsv")), sep="\t")
    S = TP.section_design(np.random.default_rng(11))
    return dict(d=d, cfg=cfgp, run=run, kept=kept, fine=fine, coarse=coarse, xy=co["xy"], P=co["P"], rows=rows,
                beds=beds, S=S)


def _store(path, k=26):
    L.init(path, BUILD, {"factor": [str(i) for i in range(k)]}, name=NAME)
    return path


@pytest.fixture
def store(tmp_path):
    return _store(tmp_path / "names" / f"{NAME}.labels.json")


def _region_data(page):
    html = Path(page).read_text(encoding="utf-8")
    m = re.search(r'<script type="application/json" id="region-data">(.*?)</script>', html, re.S)
    assert m, "no region data block"
    return json.loads(m.group(1)), html


def _dec(b64, t):
    return np.frombuffer(base64.b64decode(b64), t)


# ---------------------------------------------------------------- test_build: the tissue run

def test_build_tissue_run(syn, store, tmp_path):
    res = VW.build(store, tmp_path / "view", regions=[str(syn["kept"])])
    doc, html = _region_data(res["page"])
    blob = re.search(r'id="region-data">(.*?)</script>', html, re.S).group(1)
    assert "NaN" not in blob and "Infinity" not in blob
    assert doc["layer_order"] == ["syn"] and res["regions"] == {"syn": 24}
    tis = np.asarray(syn["S"]["tis"])
    lay = _dec(doc["layers"]["syn"], "<i4")
    ids = doc["ids"]["syn"]
    bed = syn["rows"]["bed"]
    stable = set(syn["beds"].bed[(syn["beds"].stable == 1) & (syn["beds"].n_hex > 0)].astype(int))
    assert sorted(map(int, ids)) == sorted(stable)
    R = doc["regions"]["syn"]
    assert len(R) == 24
    for r, e in R.items():
        b = int(ids[int(r)])
        m = bed == b
        assert e["hex"] == int(m.sum()) and (lay[m] == int(r)).all(), (r, b)
        assert e["sections"] == [0]
        t = int(np.bincount(tis[m]).argmax())                      # one tissue per bed, its program leads the mix
        assert e["comp"][0][0] == t and e["comp"][0][1] > 0.5, (r, e["comp"][:2])
        assert e["programs"][0][0] == t
        assert e["genes"] and all(s > 0 for _, s in e["genes"]), e["genes"][:3]
        own = {f"g{g}" for g in np.flatnonzero(syn["S"]["base"][t] > syn["S"]["base"][t].min() * 1.5)}
        assert own <= {g for g, _ in e["genes"][:12]}, (t, sorted(own), e["genes"][:12])
    # fine domains: the kept thin units (small, programs 24 and 25), the rescued large domain of program RESCUED
    fds = doc["fine_domains"]
    kinds = sorted((f["kind"], f["program"]) for f in fds)
    assert [k for k in kinds if k[0] == "small"] == [("small", 24), ("small", 25)], kinds
    assert {k for k in kinds if k[0] == "rescued"} == {("rescued", RESCUED)}, kinds
    fd = _dec(doc["fd"], "<i4")
    strip = np.asarray(syn["S"]["strip"])
    small = [f for f in fds if f["kind"] == "small"]
    for f in small:
        j = fds.index(f)
        assert f["hex"] == int((fd == j).sum()) == int((strip == f["program"] - 24).sum()), f
        assert f["shape"] == "thin" and f["region"]["syn"] >= 0
    resc = [fds.index(f) for f in fds if f["kind"] == "rescued"]
    assert all(((tis[fd == j] == RESCUED) & (strip[fd == j] < 0)).all() for j in resc), "rescued = its tissue, minus strips"
    for j in resc:
        assert j in R[str(fds[j]["region"]["syn"])]["fine_domains"]
    # lights: the run's home verdicts on the factors
    assert doc["factors"]["24"]["home"]["fine"]["kept"] is True
    assert doc["factors"]["24"]["home"]["fine"]["presence"] == "program supported"
    assert doc["kept"] == {"fine": [24, 25], "large": [RESCUED]}
    assert doc["calibration"].startswith("UNDERPOWERED")
    assert doc["rounds"]["syn"]["rounds"] == sorted(set(syn["beds"]["round"].astype(int)))
    # the store now knows the region and domain ids, with the layer's partition key
    st = L.load(store)
    assert sorted(st["ids"]["region_syn"], key=int) == sorted(ids, key=int)
    assert sorted(st["ids"]["domain"]) == sorted(f["id"] for f in fds)
    assert st["partitions"]["syn"] == L.partition_key(next(Path(syn["kept"], "peel").glob("draw*/peel_syn_rows.npz")))
    assert res["store_registered"] and res["fine_domains"] == len(fds)
    # the frame arrays the hand-off reads
    meta = json.loads((tmp_path / "view" / "view.json").read_text())
    assert meta["regions"]["ids"]["syn"] == ids and (tmp_path / "view" / VW.REGIONS_NPZ).is_file()
    # a rebuild leaves the store as it is
    assert VW.build(store, tmp_path / "view", regions=[str(syn["kept"])])["store_registered"] is False


def test_build_config_route_and_refusals(syn, store, tmp_path):
    """The config route checks the stages (the unmodified run passes); the copy has no fine domains kept."""
    res = VW.build(store, tmp_path / "v", regions=[f"tissue={syn['cfg']}"])
    doc, _ = _region_data(res["page"])
    assert doc["layer_order"] == ["tissue"] and doc["fine_domains"] == []    # nothing kept in the original run
    assert "kept" in doc and doc["region_genes_source"]["tissue"].startswith("sqrt share")
    bad = tmp_path / "nohome"
    shutil.copytree(syn["run"], bad, ignore=shutil.ignore_patterns("home"))
    with pytest.raises(UserFixableError, match="home stage has not run"):
        VW.build(store, tmp_path / "v2", regions=[str(bad)])
    for spec, want in ((f"12={syn['fine']}", "digits only"), (f"a b={syn['fine']}", "letters, digits"),
                       (str(tmp_path / "none.geojson"), "not found")):
        with pytest.raises(UserFixableError, match=want):
            VW.build(store, tmp_path / "v3", regions=[spec])
    with pytest.raises(UserFixableError, match="given twice"):
        VW.build(store, tmp_path / "v3", regions=[str(syn["fine"]), f"fine={syn['coarse']}"])
    lone = tmp_path / "lone.geojson"
    shutil.copy(syn["fine"], lone)
    with pytest.raises(UserFixableError, match="assignments"):
        VW.build(store, tmp_path / "v3", regions=[str(lone)])
    with pytest.raises(UserFixableError, match="go with --regions"):
        VW.build(store, tmp_path / "v3", verdicts=lone, packets=lone)
    small = _store(tmp_path / "small.labels.json", k=3)
    with pytest.raises(UserFixableError, match="another Model"):
        VW.build(small, tmp_path / "v3", regions=[str(syn["fine"])])
    assert not (tmp_path / "v3").exists(), "a refused build wrote its folder"


# ---------------------------------------------------------------- test_build: a partition

def test_build_partition(syn, store, tmp_path):
    res = VW.build(store, tmp_path / "view", regions=[str(syn["fine"])])
    doc, _ = _region_data(res["page"])
    geo = roimod.load_rois(syn["fine"])
    classes = {r.props["class_token"]: r for r in geo if r.props["level"] == "class"}
    domains = {r.props["domain_id"]: r for r in geo if r.props["level"] == "domain"}
    assert doc["ids"]["fine"] == sorted(classes)
    asg = pd.read_csv(str(syn["fine"]).replace(".geojson", ".assignments.tsv.gz"), sep="\t", dtype={"class": str})
    lay = _dec(doc["layers"]["fine"], "<i4")
    for i, tok in enumerate(doc["ids"]["fine"]):
        m = (asg["class"] == tok).to_numpy()
        assert (lay[m] == i).all() and doc["regions"]["fine"][str(i)]["hex"] == int(m.sum()), tok
    # comp = mean posterior: the class's own top factor leads
    P = asg[[c for c in asg.columns if c.startswith("p") and c[1:].isdigit()]].to_numpy()
    for i, tok in enumerate(doc["ids"]["fine"]):
        m = (asg["class"] == tok).to_numpy()
        assert doc["regions"]["fine"][str(i)]["comp"][0][0] == int(P[m].mean(0).argmax())
    # fine domains = the partition's domains
    assert sorted(int(f["id"]) for f in doc["fine_domains"]) == sorted(domains)
    fd = _dec(doc["fd"], "<i4")
    for j, f in enumerate(doc["fine_domains"]):
        assert f["hex"] == int((asg["domain"] == int(f["id"])).sum()) == int((fd == j).sum())
        assert doc["ids"]["fine"][f["region"]["fine"]] == domains[int(f["id"])].props["class_token"]
    assert doc["region_genes_source"]["fine"].startswith("not measured")
    st = L.load(store)
    assert sorted(st["ids"]["region_fine"]) == sorted(classes) and st["partitions"]["fine"] == L.partition_key(syn["fine"])
    assert sorted(st["ids"]["domain"], key=int) == sorted(map(str, domains), key=int)


def test_packets_and_store_labels(syn, store, tmp_path):
    """--packets gives the factor genes, the region hits and rejected terms; store labels and history reach the page;
    packets of another build refuse; a partition whose labelled ids are gone refuses."""
    VW.build(store, tmp_path / "v0", regions=[str(syn["fine"])])
    st = L.load(store)
    c01 = st["ids"]["region_fine"][0]
    L.merge(store, {"region_fine": {c01: {"label": "term_a", "confidence": "proposed", "evidence": "g1, g2"}},
                    "factor": {"3": "Program three"}}, 1, by="tester")
    pk = {"name": NAME, "build": BUILD, "round": 1, "items": {
        "factor": {"3": {"top": [["g7", 0.2], ["g8", 0.1]], "specific": [["g9", 4.1]],
                         "hits": [{"term": "term_a", "score": 3.2, "genes": ["g9"]}],
                         "home": [{"bed": "T3", "verdict": "GENUINE", "presence": "genes only", "light": "amber"}]}},
        "region_fine": {c01: {"genes": ["g1", "g2"], "hits": [{"term": "term_b", "score": 1.5, "genes": ["g1"]}],
                              "rejected": [{"term": "term_c", "pass": 2}]}}}}
    pp = tmp_path / "packets.json"
    pp.write_text(json.dumps(pk))
    res = VW.build(store, tmp_path / "v1", regions=[str(syn["fine"])], packets=pp)
    doc, _ = _region_data(res["page"])
    f3 = doc["factors"]["3"]
    assert f3["specific"] == [["g9", 4.1]] and f3["top"][0] == ["g7", 0.2] and f3["hits"][0]["term"] == "term_a"
    assert f3["home"] == {"fine": {"verdict": "GENUINE", "kept": None, "hex": None, "presence": "genes only"}}
    r0 = doc["regions"]["fine"]["0"]
    assert r0["genes"] == [["g1", None], ["g2", None]] and r0["hits"][0]["term"] == "term_b"
    assert r0["rejected"] == [{"term": "term_c", "pass": 2}]
    assert doc["labels"]["region_fine"][c01]["label"] == "term_a"
    assert doc["labels"]["region_fine"][c01]["history"][0]["by"] == "tester"
    assert doc["labels"]["factor"]["3"]["label"] == "Program three"
    assert res["inputs"]["packets_sha256"]
    pp.write_text(json.dumps(dict(pk, build="0" * 16)))
    with pytest.raises(UserFixableError, match="build"):
        VW.build(store, tmp_path / "v2", regions=[str(syn["fine"])], packets=pp)
    # layer `fine` holds labels of the fine cut: another partition under its name refuses before any write
    with pytest.raises(UserFixableError, match="holds labels of partition"):
        VW.build(store, tmp_path / "v3", regions=[f"fine={syn['coarse']}"])
    assert not (tmp_path / "v3").exists()


# ---------------------------------------------------------------- test_layers

def test_layers_order_and_lattice(syn, store, tmp_path):
    specs = [str(syn["kept"]), str(syn["fine"]), str(syn["coarse"])]
    res = VW.build(store, tmp_path / "view", regions=specs)
    doc, _ = _region_data(res["page"])
    assert doc["layer_order"] == ["syn", "fine", "coarse"] == list(doc["layers"])
    assert len(doc["ids"]["coarse"]) < len(doc["ids"]["fine"])
    assert all(set(f["region"]) == {"syn", "fine", "coarse"} for f in doc["fine_domains"])
    assert doc["domain_source"] == "syn"                       # domains from the first source that has them
    st = L.load(store)
    assert {"region_syn", "region_fine", "region_coarse", "domain"} <= set(st["ids"])
    # every layer on the same frame rows: the partition layers agree with their own assignments row by row
    asg = pd.read_csv(str(syn["coarse"]).replace(".geojson", ".assignments.tsv.gz"), sep="\t", dtype={"class": str})
    lay = _dec(doc["layers"]["coarse"], "<i4")
    ids = doc["ids"]["coarse"]
    from scipy.spatial import cKDTree
    _, row = cKDTree(np.column_stack([_dec(doc["x"], "<f4"), _dec(doc["y"], "<f4")])).query(asg[["x", "y"]].to_numpy())
    got = np.array([ids[v] if v >= 0 else "-" for v in lay[row]])
    want = asg["class"].astype(str).to_numpy()
    assert (got[want != "-"] == want[want != "-"]).all()
    # orderings: a good one is embedded as region indices; bad ones refuse before anything is written
    good = {"layers": ["syn", "fine", "coarse"], "method": "test",
            "order": {"coarse": list(reversed(ids)), "syn": [int(i) for i in doc["ids"]["syn"]][::-1]}}
    op = tmp_path / "order.json"
    op.write_text(json.dumps(good))
    doc2, _ = _region_data(VW.build(store, tmp_path / "v2", regions=specs, allu_order=op)["page"])
    assert doc2["order"]["layers"] == good["layers"] and doc2["order"]["method"] == "test"
    assert doc2["order"]["order"]["coarse"] == list(range(len(ids)))[::-1]
    for bad, want in (({"layers": ["fine"], "order": {}}, "at least 2"),
                      ({"layers": ["fine", "nope"], "order": {}}, "not in this build"),
                      ({"layers": ["syn", "fine"], "order": {"fine": [ids[0], ids[0]]}}, "repeated"),
                      ({"layers": ["syn", "fine"], "order": {"fine": ["C99"]}}, "unknown region ids"),
                      ({"layers": ["syn", "fine"], "order": {"coarse": []}}, "not in `layers`"),
                      ({"layers": ["coarse", "syn"], "order": {}}, "layer order"),
                      ({"order": {}}, "layers")):
        op.write_text(json.dumps(bad))
        with pytest.raises(UserFixableError, match=re.escape(want)):
            VW.build(store, tmp_path / "v3", regions=specs, allu_order=op)
    assert not (tmp_path / "v3").exists()
    # a source on another lattice (the partition's hexagons shifted by a third of a pitch) refuses
    sh = tmp_path / "shift"
    sh.mkdir()
    a = pd.read_csv(str(syn["coarse"]).replace(".geojson", ".assignments.tsv.gz"), sep="\t", dtype={"class": str})
    a["x"] = a["x"] + 6.0
    shutil.copy(syn["coarse"], sh / "coarse.geojson")
    with gzip.open(sh / "coarse.assignments.tsv.gz", "wt") as fh:
        a.to_csv(fh, sep="\t", index=False)
    with pytest.raises(UserFixableError, match="another hexagon lattice"):
        VW.build(store, tmp_path / "v4", regions=[str(syn["kept"]), f"shifted={sh / 'coarse.geojson'}"])


# ---------------------------------------------------------------- notes, hand-off, serve

def _req(port, method, path, body=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if data is not None:
        headers["Content-Length"] = str(len(data))
    c.request(method, path, body=data, headers=headers)
    r = c.getresponse()
    out = r.status, r.read()
    c.close()
    return out


def test_region_notes_and_handoff_served(syn, store, tmp_path):
    view = tmp_path / "view"
    VW.build(store, view, regions=[str(syn["kept"]), str(syn["fine"])])
    meta = json.loads((view / "view.json").read_text())
    rid = meta["regions"]["ids"]["syn"][0]
    srv = VW.serve(view, port=0, log_fn=lambda m: None)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        notes = {"name": NAME, "build": BUILD, "notes": {
            "region_syn": {rid: {"label": "term_a", "comment": "cortex-like", "t": "2026-11-05T10:00:00Z"}},
            "domain": {"T001": {"label": "strip", "comment": "", "t": "2026-11-05T10:00:00Z"}}}}
        assert _req(port, "PUT", "/notes.json", notes)[0] == 200
        bad = {"name": NAME, "build": BUILD, "notes": {"region_syn": {"9999": {"label": "x", "t": "2026-11-05T10:00"}}}}
        assert _req(port, "PUT", "/notes.json", bad)[0] == 400
        code, body = _req(port, "POST", "/handoff.json", {"layer": "syn", "region": rid})
        assert code == 200, body
        e = json.loads(body)
        assert e["status"] == "queued" and e["id"] == f"syn.{rid}" and e["hexagons"] > 0
        assert _req(port, "POST", "/handoff.json", {"layer": "syn", "region": "nope"})[0] == 400
        assert _req(port, "POST", "/handoff.json", {"layer": "syn", "region": rid}, host="evil.example:80")[0] == 403
        assert _req(port, "POST", "/other.json", {"layer": "syn", "region": rid})[0] == 404
        assert _req(port, "POST", "/handoff.json", b"x" * (VW.HANDOFF_POST_MAX + 1))[0] == 413
        code, body = _req(port, "GET", "/handoff.json")
        assert code == 200 and f"syn.{rid}" in json.loads(body)["queue"]
    finally:
        srv.shutdown()
        srv.server_close()
    # the outline is a CartoScope ROI over exactly the region's hexagons (Catalog coordinates)
    roi = roimod.load_roi(view / e["file"])
    z = np.load(view / VW.REGIONS_NPZ)
    r = meta["regions"]["ids"]["syn"].index(rid)
    m = z["layer_syn"] == r
    inside = roimod.contains_xy(roi, z["x"], z["y"])
    assert inside[m].mean() > 0.99 and inside[~m].mean() < 0.01
    # names merge turns the region notes into a pass
    cov = L.merge(store, view / "notes.json", 1, by="reviewer")
    assert cov["region_syn"].startswith("1 / ") and L.load(store)["labels"]["domain"]["T001"]["label"] == "strip"
    # handoff-done: a Bookmark URL only; a rebuild keeps the queue and the page shows it
    with pytest.raises(UserFixableError, match="Bookmark URL"):
        VW.handoff_done(view, f"syn.{rid}", "https://example.org/x")
    done = VW.handoff_done(view, f"syn.{rid}", "https://main.cartoscope.app/viewer?bookmark=abc")
    assert done["status"] == "done"
    assert VW.handoff(view, "syn", rid)["status"] == "done"        # a re-send keeps the recorded Bookmark
    doc, _ = _region_data(VW.build(store, view, regions=[str(syn["kept"]), str(syn["fine"])])["page"])
    assert doc["handoff"]["queue"][f"syn.{rid}"]["bookmark"].endswith("bookmark=abc")
    with pytest.raises(UserFixableError, match="not in the hand-off queue"):
        VW.handoff_done(view, "syn.nope", "https://main.cartoscope.app/viewer?bookmark=abc")


def test_cli_wiring(syn, store, tmp_path, run_json, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    view = tmp_path / "view"
    code, js = run_json("annotate", "view", "build", str(store), "--regions", str(syn["kept"]),
                        "--regions", f"cut={syn['coarse']}", "-o", str(view))
    assert code == 0, js
    res = js["result"]
    assert res["regions"]["syn"] == 24 and set(res["regions"]) == {"syn", "cut"}
    prov = json.loads(Path(res["provenance"]).read_text())
    assert prov["inputs"]["regions.cut.geojson_sha256"] and prov["inputs"]["regions.syn.rows_sha256"]
    assert prov["notes"]["store_registered"] is True
    rid = json.loads((view / "view.json").read_text())["regions"]["ids"]["cut"][0]
    code, js = run_json("annotate", "view", "handoff", str(view), "--layer", "cut", "--region", rid)
    assert code == 0 and js["result"]["status"] == "queued", js
    assert Path(view / js["result"]["file"]).is_file()
    code, js = run_json("annotate", "view", "handoff-done", str(view), "--id", f"cut.{rid}", "--bookmark", "nope")
    assert code == 4, js
    code, js = run_json("annotate", "view", "handoff", str(view), "--layer", "zzz", "--region", rid)
    assert code == 4, js


# ---------------------------------------------------------------- test_page (region parts)

def test_page(syn, store, tmp_path):
    res = VW.build(store, tmp_path / "view", regions=[str(syn["kept"]), str(syn["coarse"])])
    html = Path(res["page"]).read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1 and "<script src" not in html, "one inline script, no external script"
    assert not re.search(r"""(src|href)=["']https?://""", html) and not re.findall(r"https?://", VW.TEMPLATE.read_text())
    js = scripts[0]
    assert js.count("localStorage") == 2, "localStorage used outside lsGet / lsSet"
    for w in ('id="region-data"', 'id="rpanel"'):
        assert w in html, w
    for w in ("handoff.json", '"POST"', "region_", "saveKind", "history", "checks", "lamp(", "aluCross"):
        assert w in js, w
    assert "arXiv:2509.03761" in html and "wompwomp" in html and "MIT" in html, "wompwomp credit missing"
    node = shutil.which("node")
    if not node:
        pytest.skip("node not on PATH: syntax check and harness skipped")
    p = tmp_path / "check.js"
    p.write_text(js)
    r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    # the alluvial's weighted crossing score (Fenwick sweep) against a brute-force pair count, ties included
    cross = re.search(r"^function aluCross\(nc,order,combos\)\{\n.*?\n  return L;\}\n", js, re.M | re.S)
    assert cross, "aluCross not found in the page script"
    rng = np.random.default_rng(3)
    cases = []
    for _ in range(25):
        J, ncls = int(rng.integers(2, 5)), [int(v) for v in rng.integers(1, 7, 4)]
        combos = [[[int(rng.integers(0, ncls[j])) for j in range(J)], int(rng.integers(1, 50))]
                  for _ in range(int(rng.integers(1, 40)))]
        order = [[int(c) for c in rng.permutation(ncls[j])] for j in range(J)]
        pos = [{c: q for q, c in enumerate(o)} for o in order]
        brute = sum(combos[x][1] * combos[y][1] for j in range(J - 1) for x in range(len(combos))
                    for y in range(x + 1, len(combos))
                    if (pos[j][combos[x][0][j]] - pos[j][combos[y][0][j]])
                    * (pos[j + 1][combos[x][0][j + 1]] - pos[j + 1][combos[y][0][j + 1]]) < 0)
        cases.append(dict(J=J, order=order, combos=combos, brute=brute))
    p = tmp_path / "cross.js"
    p.write_text(cross.group(0) + f"\nvar C={json.dumps(cases)};\n"
                 "console.log(JSON.stringify(C.map(function(c){return aluCross(c.J,c.order,c.combos);})));\n")
    r = subprocess.run([node, str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got == [c["brute"] for c in cases]
    assert any(c["brute"] for c in cases) and any(not c["brute"] for c in cases)
    # the lights: the page's lamp() agrees with markerref's LIGHTS (green ok, amber warn, red bad)
    from cartoagent.annotate import markerref as MR
    lamp = re.search(r"^function lamp\(v\)\{.*?;\}\n", js, re.M | re.S)
    assert lamp, "lamp not found"
    p = tmp_path / "lamp.js"
    want = {"green": "ok", "amber": "warn", "red": "bad", "grey": ""}
    p.write_text(lamp.group(0) + f"\nvar V={json.dumps(list(MR.LIGHTS))};\n"
                 "console.log(JSON.stringify(V.map(lamp)));\n")
    r = subprocess.run([node, str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [want[MR.LIGHTS[v]] for v in MR.LIGHTS]
    os.remove(p)
