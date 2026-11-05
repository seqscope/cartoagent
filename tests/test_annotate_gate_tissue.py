"""Tissue-domains runs as the regions of `annotate packets`, `annotate gate` and `names release`, and the last low
review findings of the region loop (offline).

A finished synthetic `tissue-domains run` (tests/helpers/tissue: one Sample of 24 tissues on 18 um hexagons, mocked
residue fits) is read in partition form by markerref.read_partition:
  - test_read_tissue_run: the regions are the run's stable Tissue regions with the ids, key and layer the review
    page records; the domains are the kept small program domains and the rescued large domains, each linked to the
    region holding it; hexagons, mix, outlines, region genes and (one section) no section ids; the folder and the
    config.json read the same; LAYER= renames; a run without the home stage refuses
  - test_cli_packets_gate_release: the CLI chain on a toy Catalog of the run's program model: `annotate packets`
    (round 1, --regions RUN, --verdicts from the run), the agent's proposals merged, `annotate gate check | run`
    (one-section mode: the absent structure's region becomes unknown, the others pass), `names release --regions
    RUN` (region_labels.json carries the run's footprints)
  - test_gate_two_sections: a two-section run gives each region the run's section ids; the gate needs a row per
    section and contradicts only a structure absent in every section; touching regions are found on the outlines
  - test_view_store_written_last_and_domain_union: `annotate view build` records the union of the domain ids of
    every --regions source, and writes the Labels store only after the page
  - test_bookmark_url, test_help_texts, test_report_check_draft_names_cli
"""

import json
import re
import shutil
from pathlib import Path

import pandas as pd
import pytest
import yaml

from cartoagent import cli, labels as L, tools
from cartoagent.annotate import gate as G, markerref as M, nametable as NT, view as VW
from cartoagent.errors import UserFixableError
from helpers import tissue as TH
from helpers.catalogs import make_single, write_model_tables

GENES = [f"g{g}" for g in range(TH.F)]
KEPT_FINE, RESCUED = (24, 25), 3                 # the strips' programs (fine tier) and one large program kept
HEAD = "term\tparent\tsynonyms\tpositive\tnegative\tstage_min\tstage_max\tlocation\tadjacent\tsources\n"
HEX_AREA = 3 ** 0.5 / 2 * TH.PITCH ** 2


@pytest.fixture(autouse=True)
def _restore_logging():
    import logging
    root = logging.getLogger()
    keep = (list(root.handlers), root.level)
    yield
    root.handlers[:] = keep[0]
    root.setLevel(keep[1])


def keep_programs(run, dst, fine=KEPT_FINE, large=(RESCUED,)):
    """A copy of a finished run whose home check kept `fine` programs in the fine tier and `large` programs in the
    large tier, with every large domain of a `large` program rescued (so the run has fine domains)."""
    import gzip
    shutil.copytree(run, dst)
    hv = pd.read_csv(dst / "home" / "home_verdicts.tsv", sep="\t")
    hv["kept"] = ((hv.tier == "fine") & hv.factor.isin(fine)) | ((hv.tier == "large") & hv.factor.isin(large))
    hv.to_csv(dst / "home" / "home_verdicts.tsv", sep="\t", index=False)
    lt = pd.read_csv(dst / "home" / "large_domains.tsv.gz", sep="\t")
    lt["rescued"] = lt.program.isin(large).astype(int)
    with gzip.open(dst / "home" / "large_domains.tsv.gz", "wt") as fh:
        lt.to_csv(fh, sep="\t", index=False)
    return dst


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    d = tmp_path_factory.mktemp("tissue_run")
    r = TH.finished_run(d)
    run = Path(r["run"])
    return dict(r, run=run, cfg=Path(r["cfg"]), kept=keep_programs(run, d / "kept"),
                kept2=keep_programs(run, d / "kept2", fine=(), large=(5,)))


@pytest.fixture(scope="module")
def two(tmp_path_factory):
    d = tmp_path_factory.mktemp("tissue_two")
    r = TH.finished_run(d, copies=2)
    return dict(r, run=Path(r["run"]))


def refuses(fn, *frags, kind=UserFixableError):
    with pytest.raises(kind) as e:
        fn()
    for f in frags:
        assert f in str(e.value), (f, str(e.value))
    return e.value


def _write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


# ---------------------------------------------------------------- the run in partition form

def test_read_tissue_run(syn, tmp_path):
    kept = syn["kept"]
    P = M.read_partition(kept)
    S = VW.tissue_source(kept)                                  # what the review page reads and records
    assert P["layer"] == S["layer"] == "syn" and P["key"] == S["key"] and P["kind"] == "tissue run"
    assert sorted(P["regions"], key=int) == S["ids"] and len(P["regions"]) == 24       # one per synthetic tissue
    assert list(P["domains"]) == [d["id"] for d in S["doms"]]
    small = [d for d, e in P["domains"].items() if e["kind"] == "small"]
    resc = [d for d, e in P["domains"].items() if e["kind"] == "rescued"]
    assert small and resc and all(re.fullmatch(r"T\d{3}", d) for d in small)
    assert {P["domains"][d]["factor"] for d in small} == set(KEPT_FINE)
    assert all(d.startswith(f"L{RESCUED}.") and P["domains"][d]["factor"] == RESCUED for d in resc)
    pitch = TH.PITCH
    for rid, e in P["regions"].items():
        assert e["class_token"] == f"syn/{rid}" and e["sections"] is None and e["members"] == []
        assert e["hex"] > 0 and e["geom"].is_valid and abs(e["geom"].area - e["hex"] * HEX_AREA) < 0.01 * e["hex"] * \
            HEX_AREA
        assert e["comp"] and e["comp"][0][1] >= 0.3 and len(e["comp"]) <= M.COMP_TOP   # its own program leads
        assert e["genes"] and set(e["genes"]) <= set(GENES)
    tokens = {e["class_token"] for e in P["regions"].values()}
    for d, e in P["domains"].items():
        assert e["class_token"] in tokens and e["hex"] > 0 and e["geom"].area > 0
        rid = e["class_token"].split("/")[1]
        held = P["regions"][rid]["geom"].intersection(e["geom"]).area
        assert held > 0.5 * e["geom"].area, d                  # the region holding most of its hexagons
    # the config.json route reads the same run; LAYER= renames; genes=False skips the region genes
    C = M.read_partition(syn["cfg"], genes=False)
    assert C["key"] == M.read_partition(syn["run"])["key"] and C["layer"] == "syn"
    assert all(e["genes"] == [] for e in C["regions"].values())
    assert M.parse_regions_arg(str(kept)) == (None, str(kept))
    lay, path = M.parse_regions_arg(f"tis={kept}")
    assert lay == "tis" and M.read_partition(path, lay)["layer"] == "tis"
    assert M.read_partition(path, lay)["regions"]["0"]["class_token"] == "tis/0"
    # a GeoJSON named .json is still a partition; a run without home refuses (exit 4)
    gj = _write(tmp_path / "x.json", json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"title": "a"},
         "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}}]}))
    assert not M.is_tissue_run(gj) and M.read_partition(gj)["regions"]["a"]["hex"] is None
    # a tree-route run folder takes the run's name too (as its config.json does), not "tree"
    tr = tmp_path / "treerun"
    shutil.copytree(syn["run"], tr)
    rows = next((tr / "peel").glob("draw*/peel_syn_rows.npz"))
    (tr / "tree").mkdir()
    shutil.copy(rows, tr / "tree" / "tree_7_rows.npz")
    shutil.copy(rows.with_name("peel_syn_beds.tsv"), tr / "tree" / "tree_7_beds.tsv")
    (tr / "peel" / "STAGE.json").unlink()
    _write(tr / "tree" / "STAGE.json", json.dumps({"info": {"outcome": "chosen", "rows": "tree_7_rows.npz",
                                                            "beds": "tree_7_beds.tsv"}}))
    T = M.read_partition(tr, genes=False)
    assert T["layer"] == "syn" and sorted(T["regions"]) == sorted(C["regions"])
    nohome = tmp_path / "nohome"
    shutil.copytree(syn["run"], nohome)
    shutil.rmtree(nohome / "home")
    refuses(lambda: M.read_partition(nohome), "home stage has not run", kind=M.MarkerRefError)


# ---------------------------------------------------------------- CLI: packets -> merge -> gate -> release

@pytest.fixture
def toy(syn, tmp_path, monkeypatch):
    """A Runbook whose Alias syn is a toy Catalog of the run's program model (26 programs over g0..g75)."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    folder = make_single(tmp_path / "data" / "single")
    write_model_tables(folder, TH.FINE, K=TH.KF, genes=GENES, seed=1)
    rb = tmp_path / "rb"
    (rb / "names").mkdir(parents=True)
    (rb / "runbook.yaml").write_text(f"name: rb\ndatasets:\n  syn: {folder}\n")
    ref = _write(tmp_path / "ref.tsv", HEAD + "\n".join([
        "Cortex\t\t\tg0;g1;g2;g3\t\t\t\t\t\t",
        "Medulla\t\t\tg4;g5;g6\t\t\t\t\t\t",
        "Strip\t\t\tg60;g61;g62\t\t\t\t\t\t"]) + "\n")
    return dict(folder=folder, rb=rb, ref=ref, sp=rb / "names" / f"syn.{TH.FINE}.labels.json", tmp=tmp_path)


def test_cli_packets_gate_release(syn, toy, run_json):
    run, sp, ref, tmp = syn["kept"], toy["sp"], toy["ref"], toy["tmp"]
    pv = run / "home" / "pair_verdicts.tsv"
    pk_path = tmp / "res" / "packets_r1.json"
    code, js = run_json("annotate", "packets", str(sp), "--ref", str(ref), "--round", "1", "--regions", str(run),
                        "--verdicts", str(pv), "-o", str(pk_path))
    assert code == 0, js
    pk = json.loads(pk_path.read_text())
    assert set(pk["items"]) == {"factor", "region_syn", "domain"}
    assert pk["partitions"]["syn"]["key"] == M.read_partition(run, genes=False)["key"]
    reg = pk["items"]["region_syn"]
    assert len(reg) == 24 and all(it["query"] == "its own genes" for it in reg.values())
    dom = pk["items"]["domain"]
    some = next(d for d, it in dom.items() if it["kind"] == "small")
    assert dom[some]["region"] == {"syn": dom[some]["region"]["syn"]} and dom[some]["factor"] in KEPT_FINE
    assert some in reg[dom[some]["region"]["syn"]]["domains"]          # the region lists its domains
    assert isinstance(pk["items"]["factor"]["0"]["home"], list)         # lights from the run's pair_verdicts
    st = L.load(sp)
    assert st["partitions"]["syn"] == pk["partitions"]["syn"]["key"]
    assert L.valid_ids(st)["region_syn"] == set(reg) and L.valid_ids(st)["domain"] == set(dom)

    props = tmp / "props.json"
    props.write_text(json.dumps({"name": pk["name"], "build": pk["build"], "round": 1, "proposals": {
        "region_syn": {"0": {"label": "Medulla", "genes": reg["0"]["evidence_genes"][:1], "term": "Medulla"},
                       "1": {"label": "Cortex", "genes": reg["1"]["evidence_genes"][:1]}},
        "domain": {some: {"label": "Strip", "genes": dom[some]["evidence_genes"][:1]}}}}))
    code, js = run_json("annotate", "packets", "merge", str(sp), "--proposals", str(props), "--packets",
                        str(pk_path), "--pass", "1")
    assert code == 0, js

    anat = _write(tmp / "anatomy.tsv", "section\tpresent\tabsent\n" "S1\tCortex\tMedulla\n")
    code, js = run_json("annotate", "gate", "check", str(sp), "--anatomy", str(anat), "--ref", str(ref),
                        "--regions", str(run))
    assert code == 0, js
    assert js["result"]["section_mode"] == "one section" and js["result"]["regions"] == len(reg) + len(dom)
    two_rows = _write(tmp / "anatomy2.tsv", "section\tabsent\nS1\tMedulla\nS2\t\n")
    code, js = run_json("annotate", "gate", "check", "--anatomy", str(two_rows), "--ref", str(ref),
                        "--regions", str(run))
    assert code == 4 and "the Sample is one section" in js["message"]
    code, js = run_json("annotate", "gate", "run", str(sp), "--anatomy", str(anat), "--ref", str(ref),
                        "--regions", str(run), "--pass", "2", "-o", str(tmp / "res" / "gate.json"))
    assert code == 0, js
    status = {(it["kind"], it["id"]): it["status"] for it in js["result"]["items"]}
    assert status[("region_syn", "0")] == "contradicted"
    assert status[("region_syn", "1")] == "not_contradicted" and status[("domain", some)] == "not_contradicted"
    cur = L.load(sp)["labels"]
    assert cur["region_syn"]["0"]["label"] == G.UNKNOWN and cur["region_syn"]["1"]["label"] == "Cortex"

    NT.record_round(sp, 0)
    code, js = run_json("names", "release", str(sp), "--version", "1", "--budget", "3", "--regions", str(run),
                        "--packets", str(pk_path), "--allow-open", "-o", str(tmp / "rel"))
    assert code == 0, js
    rl = json.loads((tmp / "rel" / "release_v1" / "region_labels.json").read_text())
    assert rl["partitions"]["syn"]["key"] == pk["partitions"]["syn"]["key"]
    r0 = rl["layers"]["syn"]["0"]
    assert r0["label"] == G.UNKNOWN and r0["hex"] == reg["0"]["hex"] and r0["sections"] is None
    assert rl["domains"][some]["label"] == "Strip" and rl["domains"][some]["kind"] == "small"
    assert rl["domains"][some]["factor"] in KEPT_FINE and rl["domains"][some]["hex"] > 0


# ---------------------------------------------------------------- two Tissue sections

def test_gate_two_sections(two, tmp_path):
    P = M.read_partition(two["run"], genes=False)
    assert len(P["regions"]) == 24
    assert all(e["sections"] == ["0", "1"] for e in P["regions"].values())   # each tissue lies in both copies
    ref = M.load_reference(_write(tmp_path / "ref.tsv", HEAD + "Cortex\t\t\tg0\t\t\t\t\t\t\n"
                                  "Medulla\t\t\tg4\t\t\t\t\t\t\n"))
    sp = tmp_path / "names" / f"syn.{TH.FINE}.labels.json"
    L.init(sp, "feedfacecafebeef", {"factor": [str(k) for k in range(TH.KF)]}, name=f"syn.{TH.FINE}")
    M.register_partitions(sp, L.load(sp), [P])
    L.merge(sp, {"region_syn": {"0": "Medulla", "1": "Cortex"}}, 1)
    one_row = _write(tmp_path / "a1.tsv", "section\tabsent\n0\tMedulla\n")
    refuses(lambda: G.check(one_row, ref, parts=[P]), "sections ['1'] hold regions but have no anatomy row",
            kind=G.GateError)
    part = _write(tmp_path / "a2.tsv", "section\tabsent\n0\tMedulla\n1\t\n")
    rep = G.run(sp, part, ref, 2, parts=[P], dry_run=True)
    it = {i["id"]: i for i in rep["items"]}
    assert it["0"]["status"] == "not_contradicted" and any("only" in w for w in it["0"]["warnings"])
    both = _write(tmp_path / "a3.tsv", "section\tabsent\n0\tMedulla\n1\tMedulla\n")
    rep = G.run(sp, both, ref, 2, parts=[P])
    assert {i["id"]: i["status"] for i in rep["items"]}["0"] == "contradicted"
    assert L.load(sp)["labels"]["region_syn"]["0"]["label"] == G.UNKNOWN
    secmap, _, mode = G.assign_sections([P], G.load_anatomy(both, ref))
    assert mode == "partition"
    touch = G.contacts(P["regions"], secmap, "region_syn", TH.PITCH)
    assert touch and all(a in touch[b] for a, bs in touch.items() for b in bs)
    far = G.contacts(P["regions"], secmap, "region_syn", 0.0)
    assert sum(map(len, far.values())) <= sum(map(len, touch.values()))
    for a, bs in touch.items():                                  # touching = outlines within one pitch
        for b in bs:
            assert P["regions"][a]["geom"].distance(P["regions"][b]["geom"]) <= TH.PITCH


# ---------------------------------------------------------------- annotate view build: domains and write order

def test_view_store_written_last_and_domain_union(syn, tmp_path):
    sp = tmp_path / "names" / f"syn.{TH.FINE}.labels.json"
    L.init(sp, "feedfacecafebeef", {"factor": [str(k) for k in range(TH.KF)]}, name=f"syn.{TH.FINE}")
    a, b = M.read_partition(syn["kept"], genes=False), M.read_partition(syn["kept2"], genes=False)
    assert a["domains"] and b["domains"] and set(a["domains"]) != set(b["domains"])
    specs = [f"a={syn['kept']}", f"b={syn['kept2']}"]
    out = tmp_path / "view"
    (out / (VW.PAGE_NAME + ".tmp")).mkdir(parents=True)            # the page cannot be written
    before = sp.read_bytes()
    with pytest.raises(OSError):
        VW.build(sp, out, regions=specs)
    assert sp.read_bytes() == before, "the Labels store was written before the page"
    shutil.rmtree(out)
    res = VW.build(sp, out, regions=specs)
    assert res["store_registered"] and (out / VW.PAGE_NAME).is_file()
    st = L.load(sp)
    union = set(a["domains"]) | set(b["domains"])
    assert L.valid_ids(st)["domain"] == union                       # every source's domains, not the first only
    assert set(st["partitions"]) == {"a", "b"}
    res = VW.build(sp, out, regions=specs)
    assert not res["store_registered"]                              # nothing changed: nothing written


# ---------------------------------------------------------------- small findings

@pytest.mark.parametrize("url,ok", [
    ("https://main.cartoscope.app/viewer?bookmark=abc", True),
    ("https://test.cartoscope.app/dataset?bookmark=abc", True),
    ("https://cartoscope.app/x", True),
    ("https://main.carto-scope.org/x?bookmark=1", True),
    ("https://evilcartoscope.app/x?bookmark=1", False),
    ("https://main.cartoscope.app.evil.com/x", False),
    ("https://cartoscope.app@evil.com/x", False),
    ("http://main.cartoscope.app/x", False),
    ("https://main.cartoscope.app/", False),
    ("https://main.cartoscope.app/x y", False),
])
def test_bookmark_url(url, ok):
    assert bool(VW.BOOKMARK_RE.fullmatch(url)) is ok


def _help(capsys, *argv):
    with pytest.raises(SystemExit) as e:
        cli.main([*argv, "--help"])
    assert e.value.code == 0
    return " ".join(capsys.readouterr().out.split())


def test_help_texts(capsys):
    top = _help(capsys, "annotate")
    view = re.search(r"view (.*?)(?= options:|$)", top).group(1)
    assert "region mode with --regions" in view and "`cartoscope stage`" in view
    build = _help(capsys, "annotate", "view", "build")
    assert "an alluvial-ordering tool such as wompwomp" in build
    serve = _help(capsys, "annotate", "view", "serve")
    assert "POST /handoff.json" in serve and "PUT /notes.json" in serve
    for argv in (("annotate", "packets"), ("annotate", "gate", "run"), ("annotate", "gate", "check"),
                 ("names", "release")):
        h = _help(capsys, *argv)
        assert "TISSUE_RUN" in h and "tissue-domains run" in h, argv


def test_report_check_draft_names_cli(tmp_path, run_json):
    """`report check` warns when an image drawn with draft names (params.names_note) lacks 'draft names' in its
    caption, and stops warning once the caption says so."""
    from PIL import Image
    res = tmp_path / "results"
    res.mkdir()
    Image.new("RGB", (4, 4)).save(res / "m.png")
    prov = _write(res / "m.plot.provenance.json", json.dumps({"argv": ["cartoagent", "draw", "factors"],
                                                              "params": {"names_note": "draft names"}}))
    spec = {"title": "t", "base": ".", "items": [{"id": "maps", "kind": "image", "title": "Maps",
                                                  "path": "results/m.png", "provenance": "results/m.plot.provenance.json",
                                                  "caption": "Programs in the field."}]}
    sp = _write(tmp_path / "report.yaml", yaml.safe_dump(spec))
    code, js = run_json("report", "check", str(sp))
    assert code == 0, js
    assert any("drawn with draft names" in w for w in js["result"]["warnings"]), js["result"]["warnings"]
    code, js = run_json("report", "check", str(sp), "--strict")
    assert code == 4
    spec["items"][0]["caption"] = "Programs in the field (draft names)."
    sp.write_text(yaml.safe_dump(spec))
    code, js = run_json("report", "check", str(sp))
    assert code == 0 and not any("draft names" in w for w in js["result"]["warnings"])
    assert prov.is_file()

