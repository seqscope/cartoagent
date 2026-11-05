"""Label support, lights, ref diff, rounds, stop rule, Label release, combine and plot presence (offline).

Ported from carto-ops tests/test_factor_catalog.py (catalog, diff, rounds, release, cli), the combine and stale
parts of tests/test_subfactor.py, and tests/test_echo_view.py without its pre-v1 words. Everything is synthetic:
term names (term_*), genes (g<i>), a hand-written Labels store, a pair_verdicts table and a lineage file.

- support: cited specific genes -> supported; cited top-only genes, no cited gene, a provisional confidence, a stale
  label, a cited gene outside the factor's genes, "unknown" and no label -> provisional, each with its reason; an
  approved name is judged on the pass that proposed it; children provisional with their lineage.
- lights: legacy codes and v1 presence labels; the headline is the best home tier; abroad sorted by enrichment, a
  P<b> bed names region b of region_peel; without a verdict table every light is grey and home / abroad null.
- ref diff: new, renamed (declared term, relabelled), unsupported, markers, conflicts; the Marker reference is never
  written.
- rounds / stop: first round, stale-only, changed, stable, budget, build or lineage change; rounds consecutive.
- release: refused with no round, while open, moved, stale, with another lineage; --allow-open records an open
  release; v2 bundle with sha256s and unresolved rows; never overwritten.
- combine: parent label with prev kept, dependents stale with their text kept, unlabelled dependents listed,
  refusals write nothing, a later pass clears stale; region_labels carries partition footprints.
- plot presence: screen counts by presence label, pair parsing, pre-v1 tables refused, no default baseline.
"""

import csv
import json
import os
import shutil

import pandas as pd
import pytest

from cartoagent import labels as L, names as N, tools
from cartoagent.annotate import markerref as M, nametable as NT
from cartoagent.commands._plot import presence as PR
from helpers.catalogs import make_single, model_genes, write_model_tables

BUILD = "b0001"
FIT = "sf0123456789"
HEAD = "term\tparent\tsynonyms\tpositive\tnegative\tstage_min\tstage_max\tlocation\tadjacent\tsources\n"
MARKERS = HEAD + "".join([
    "term_alpha\t\t\tg0\t\t\t\t\t\t\n",
    "term_beta\t\tterm_beta cells\tg1\t\t\t\t\t\t\n",
    "term_delta\t\t\tg3\tg13\t\t\t\t\t\n",
    "term_zeta\t\t\tg19\t\t\t\t\t\t\n"])
PAIRS = [(0, "T0", "GENUINE", 5.0, 0.6), (0, "P1", "GENUINE", 3.0, 0.2), (0, "P0", "MIDDLE", 2.5, 0.1),
         (1, "T1", "MIDDLE", 2.0, 0.3), (1, "P0", "ECHO-1", 2.1, 0.05), (2, "CF2", "INCONCLUSIVE", 1.0, 0.1),
         (2, "L2", "ECHO-2", 1.2, 0.2), (3, "T3", "AMBIENT-DECLARED", 1.0, 0.4)]


def refuses(fn, *want, exc=NT.NameTableError):
    with pytest.raises(exc) as e:
        fn()
    for w in want:
        assert w in str(e.value), (w, str(e.value))
    return str(e.value)


def ev(genes, term=None):
    """Label evidence as `annotate packets merge` writes it."""
    return " | ".join([f"genes: {', '.join(genes) if genes else 'none cited (provisional)'}"]
                      + ([f"term: {term}"] if term else []) + ["round 1"])


def tables():
    out = {str(p): dict(top=[[f"g{p}", 0.5], [f"g{p + 5}", 0.3]], specific=[[f"g{p}", 2.0], [f"g{p + 10}", 1.5]])
           for p in range(5)}
    out["5"] = dict(top=[["g15", 0.5]], specific=[["g15", 2.0]])
    return out


class World:
    """A Labels store (6 factors, region_tree 0-2, region_peel 0-1, domains 0-2) with passes 1-2 and two
    anatomy-gate checks, a Names table, a pair_verdicts table, a Marker reference and a lineage (S1 split factor
    4; domain 2 an unlabelled dependent)."""

    def __init__(self, d):
        self.d = d
        names = d / "names"
        names.mkdir(parents=True, exist_ok=True)
        self.sp = names / "syn.t1-f6.labels.json"
        L.init(self.sp, BUILD, {"factor": range(6), "region_tree": range(3), "region_peel": range(2),
                                "domain": range(3)})
        self.name = L.load(self.sp)["name"]
        L.merge(self.sp, {"factor": {"0": dict(label="term_beta cells", evidence=ev(["g0"]))}}, 1)
        L.merge(self.sp, {
            "factor": {"0": dict(label="term_alpha", confidence="proposed", evidence=ev(["g0", "g10"])),
                       "1": dict(label="term_beta cells", confidence="proposed", evidence=ev(["g6"])),
                       "2": dict(label="Gamma fresh", confidence="proposed", evidence=ev(["g2", "g12"])),
                       "3": dict(label="delta-like", confidence="proposed", evidence=ev(["g3", "g13"], "term_delta")),
                       "5": dict(label="something", confidence="provisional", evidence=ev([]))},
            "region_tree": {"0": "Region A", "1": "unknown"}, "region_peel": {"0": "Peel zero", "1": "Peel one"},
            "domain": {"0": "D zero"}}, 2)
        for p in (2, 3):                                  # the anatomy gate contradicted term_delta in two passes
            L.merge(self.sp, {"region_tree": {"0": dict(label="unknown", confidence="anatomy_gate:contradicted",
                                                        evidence="term=term_delta | absent in section 0")}}, p,
                    independent=True)
        N.write_table(pd.DataFrame([{"K": 0, "name": "term_alpha", "status": "approved"},
                                    {"K": 1, "name": "another name", "status": "draft"}]), names / "syn.t1-f6.tsv")
        self.pv = str(d / "pair_verdicts.tsv")
        pd.DataFrame(PAIRS, columns=["factor", "bed", "verdict", "enrichment", "residency"]).to_csv(
            self.pv, sep="\t", index=False)
        self.ref = str(d / "markers.tsv")
        (d / "markers.tsv").write_text(MARKERS)
        kids = [dict(id=f"S1.{j}", factor=j, share=0.5, top=[[f"g{j}", 0.4]], specific=[[f"g{j + 20}", 2.0]],
                     n_seeds=3, stable=True) for j in range(2)]
        self.lin = NT.lineage_path(self.sp)
        L._dump(self.lin, dict(name=self.name, build=BUILD, ops=[dict(
            op="S1", kind="subfactorize", pass_no=2, factors=[4], k=2, seeds=[1, 2, 3], fit_id=FIT, children=kids,
            stale={"domain": {"2": "x"}}, unlabelled={"domain": ["2"]})]))

    def status(self, verdicts=True, **kw):
        return NT.status_doc(self.sp, tables(), self.pv if verdicts else None, **kw)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path / "w")


def entry(doc, key):
    return next(e for e in doc["entries"] if e["key"] == key)


def listing(d):
    return sorted((r, f, open(os.path.join(r, f), "rb").read()) for r, _, fs in os.walk(d) for f in fs) \
        if os.path.isdir(d) else []


# ---------------------------------------------------------------- support / lights

def test_status(world, tmp_path):
    doc = world.status()
    b = BUILD
    assert [e["key"] for e in doc["entries"]] == [f"{b}:{i}" for i in range(6)] + [f"{FIT}:0", f"{FIT}:1"]
    assert set(doc["fits"]) == {b, FIT} and doc["fits"][FIT]["parents"] == [4]
    lights = {e["key"]: e["light"] for e in doc["entries"]}
    want = {f"{b}:0": "green", f"{b}:1": "amber", f"{b}:2": "amber", f"{b}:3": "red", f"{b}:4": "grey",
            f"{b}:5": "grey", f"{FIT}:0": "grey"}
    assert all(lights[k] == v for k, v in want.items()), lights
    p0 = entry(doc, f"{b}:0")
    assert p0["home"] == [dict(bed="T0", verdict="GENUINE", enrichment=5.0, residency=0.6, light="green",
                               tier="fine")], p0["home"]
    assert [a["bed"] for a in p0["abroad"]] == ["P1", "P0"] and p0["abroad"][0]["residency"] == 0.2
    assert p0["abroad"][0]["region"] == dict(layer="peel", id="1", label="Peel one") and p0["abroad"][1]["light"] == \
        "amber"
    assert [(h["tier"], h["light"]) for h in entry(doc, f"{b}:2")["home"]] == [("coarse", "amber"), ("large", "red")]
    st = {e["key"]: (e["support"], e["reasons"]) for e in doc["entries"]}
    assert st[f"{b}:0"] == ("supported", []) and p0["distinguishing"] == ["g0", "g10"], st
    assert st[f"{b}:2"][0] == st[f"{b}:3"][0] == "supported", st
    assert st[f"{b}:1"] == ("provisional", ["no cited gene is among its specific (distinguishing) genes"]), st
    assert st[f"{b}:5"] == ("provisional", ["confidence provisional", "no cited gene"]), st
    assert st[f"{b}:4"] == ("provisional", ["unnamed"]) and st[f"{FIT}:1"] == ("provisional", [NT.CHILD_REASON])
    assert entry(doc, f"{FIT}:1")["lineage"] == dict(op="S1", parents=[4], parent_fit=b, share=0.5, n_seeds=3,
                                                     stable=True)
    assert entry(doc, f"{b}:4")["lineage"] == [dict(op="S1", kind="subfactorize", fit_id=FIT,
                                                    children=[f"{FIT}:0", f"{FIT}:1"])]
    assert p0["prev"] == "term_beta cells" and entry(doc, f"{b}:3")["declared_term"] == "term_delta"
    # Label status beside support: the Names table row when it gives the same name, else draft
    ls = {e["key"]: e["label_status"] for e in doc["entries"]}
    assert (ls[f"{b}:0"], ls[f"{b}:1"], ls[f"{b}:2"], ls[f"{b}:4"]) == ("approved", "draft", "draft", None), ls
    assert doc["counts"]["support"] == {"provisional": 5, "supported": 3}, doc["counts"]
    item = dict(top=[["g1", 0.5]], specific=[["g1", 2.0]])
    assert NT.judge(dict(label="x", stale=True, evidence=ev(["g1"])), item)[1][0].startswith("stale")
    assert NT.judge(dict(label="x", evidence=ev(["g1", "g9"])), item)[1] == [
        "cited gene(s) ['g9'] are not among its top / specific genes"]
    assert NT.judge(dict(label="Unknown"), item)[:2] == ("provisional", ["unknown"])
    assert NT.cited_genes("note: genes: g1 | x") == [] and NT.cited_genes("genes: g1, g2 | term: t") == ["g1", "g2"]
    # an approved name is judged on the pass that proposed the same name
    appr = dict(label="x", confidence="approved", evidence="approved by A",
                history=[dict(label="x", confidence="proposed", evidence=ev(["g1"])),
                         dict(label="x", confidence="approved", evidence="approved by A")])
    assert NT.judge(appr, item)[0] == "supported"
    assert NT.judge(dict(appr, history=appr["history"][1:]), item)[1] == ["no cited gene"]
    # presence rule v1: a row carrying its v1 label is lit from it, never from the record code
    v1 = tmp_path / "pv1.tsv"
    pd.DataFrame([(0, "T0", "GENUINE", 5.0, 0.6, "genes only"), (0, "CF0", "NOTPROG-TAIL", 2.0, 0.1,
                                                                 "no qualifying core evidence")],
                 columns=["factor", "bed", "verdict", "enrichment", "residency", "presence_v1"]).to_csv(
        v1, sep="\t", index=False)
    h = entry(NT.status_doc(world.sp, tables(), str(v1)), f"{b}:0")["home"]
    assert [(r["tier"], r["light"], r["presence"]) for r in h] == [
        ("coarse", "red", "no qualifying core evidence"), ("fine", "amber", "genes only")], h
    assert NT.headline(h) == "amber"
    # without a verdict table: grey, home and abroad null
    d0 = world.status(verdicts=False)
    p0 = entry(d0, f"{b}:0")
    assert p0["abroad"] is None and p0["home"] is None and p0["light"] == "grey"
    assert "not measured" in d0["home_check"] and d0["counts"]["light"] == {"grey": 8}
    # refusals
    bad = pd.read_csv(world.pv, sep="\t")
    bad.loc[bad.bed == "T1", "verdict"] = "WHATEVER"
    bad.to_csv(tmp_path / "pv_bad.tsv", sep="\t", index=False)
    refuses(lambda: NT.status_doc(world.sp, tables(), str(tmp_path / "pv_bad.tsv")), "has no traffic light",
            exc=M.MarkerRefError)
    other = pd.concat([pd.read_csv(world.pv, sep="\t"), pd.DataFrame([dict(factor=9, bed="T9", verdict="GENUINE",
                                                                           enrichment=1, residency=1)])])
    other.to_csv(tmp_path / "pv_other.tsv", sep="\t", index=False)
    refuses(lambda: NT.status_doc(world.sp, tables(), str(tmp_path / "pv_other.tsv")), "another model",
            exc=M.MarkerRefError)
    L._dump(tmp_path / "lin_other.json", dict(name=world.name, build="zzz", ops=[]))
    refuses(lambda: world.status(lineage=tmp_path / "lin_other.json"), "build 'zzz'")
    refuses(lambda: world.status(lineage=tmp_path / "typo.json"), "no such lineage file")
    t = tables()
    t.pop("5")
    refuses(lambda: NT.status_doc(world.sp, t), "do not match", "missing ['5']")
    world.lin.unlink()                                   # no lineage beside the store: no op yet, no child
    assert not any(e["model"] == "child" for e in world.status()["entries"])


# ---------------------------------------------------------------- ref diff

def test_ref_diff(world, tmp_path):
    doc = world.status()
    before = open(world.ref, "rb").read()
    d = NT.ref_diff(doc, world.ref)
    b = BUILD
    assert d["new"] == [dict(term="Gamma fresh", positive=["g2", "g12"], items=[f"{b}:2"],
                             sources=[f"label status {b}:2"])], d["new"]
    ren = {(r["item"], r["via"]): r for r in d["renamed"]}
    assert ren[(f"{b}:3", "declared term")]["term"] == "term_delta", d["renamed"]
    assert ren[(f"{b}:0", "relabelled")]["prev_term"] == "term_beta" and \
        ren[(f"{b}:0", "relabelled")]["term"] == "term_alpha" and len(d["renamed"]) == 2, d["renamed"]
    assert {u["item"] for u in d["unsupported"]} == {f"{b}:1", f"{b}:5"}, d["unsupported"]
    assert d["terms_unsupported"] == ["term_beta"], d["terms_unsupported"]
    assert d["markers"] == [dict(term="term_alpha", add_positive=["g10"], items=[f"{b}:0"])], d["markers"]
    assert d["conflicts"] == [dict(item=f"{b}:3", name="delta-like", term="term_delta", negative_cited=["g13"])]
    refuses(lambda: NT.write_proposal(world.ref, d), "is the Marker reference")
    # an -o folder where ref_diff.json would land on the Marker reference refuses before writing
    clash = tmp_path / "clash"
    clash.mkdir()
    jref = clash / "ref_diff.json"
    jref.write_text(json.dumps({"terms": [{"term": "term_alpha", "positive": ["g0"]}]}))
    jbefore = jref.read_bytes()
    d2 = NT.ref_diff(doc, str(jref))
    refuses(lambda: NT.write_status(clash, doc, d2), "is the Marker reference")
    assert jref.read_bytes() == jbefore and not (clash / "label_status.json").exists()
    assert open(world.ref, "rb").read() == before, "the Marker reference changed"
    paths = NT.write_status(tmp_path / "out", doc, d)
    assert sorted(p.name for p in paths) == ["label_status.json", "ref_diff.json"]


# ---------------------------------------------------------------- rounds / stop

def rounds(world):
    return NT.load_rounds(world.sp)[1]


def test_rounds_and_stop(world, tmp_path):
    sp = world.sp
    s0, p = NT.record_round(sp, 0)
    assert p == NT.rounds_path(sp) and p.name == "syn.t1-f6.rounds.json"
    assert s0["n_stale"] == 1 and s0["unlabelled"] == {"domain": ["2"]} and s0["max_pass"] == 2, s0
    assert s0["lineage"] == dict(path=str(world.lin.resolve()), ops=["S1"])
    d = NT.stop_decision(rounds(world), 5)
    assert not d["stop"] and "first round" in d["message"] and "1 stale" in d["message"], d
    NT.record_round(sp, 1)
    d = NT.stop_decision(rounds(world), 5)
    assert not d["stop"] and d["n_changed"] == 0 and d["n_stale"] == 1 and "stable" not in d["reasons"], d
    assert NT.stop_decision(rounds(world), 1)["reasons"] == ["budget"], "budget alone"
    refuses(lambda: NT.record_round(sp, 1), "the next round is 2")
    refuses(lambda: NT.record_round(sp, 3), "the next round is 2")
    fresh = tmp_path / "fresh" / "names" / "x.t1-f2.labels.json"
    L.init(fresh, "b9", {"factor": range(2)})
    refuses(lambda: NT.record_round(fresh, 1), "the next round is 0")
    refuses(lambda: NT.stop_decision(rounds(world), 0), "budget must be")
    refuses(lambda: NT.stop_decision(dict(rounds=[]), 3), "no round recorded")
    L.merge(sp, {"domain": {"2": "D two"}}, 3)
    NT.record_round(sp, 2)
    d = NT.stop_decision(rounds(world), 5)
    assert not d["stop"] and d["changed"] == {"domain": ["2"]} and d["n_stale"] == 0, d
    NT.record_round(sp, 3)
    d = NT.stop_decision(rounds(world), 5)
    assert d["stop"] and d["reasons"] == ["stable"] and d["message"].startswith("stop: stable"), d
    assert NT.stop_decision(rounds(world), 3)["reasons"] == ["stable", "budget"]
    R = rounds(world)["rounds"]
    moved = [R[-2], dict(R[-1], build="other")]
    assert "build changed" in NT.stop_decision(moved, 9)["message"] and not NT.stop_decision(moved, 9)["stop"]
    unseen = [R[-2], dict(R[-1], lineage=None)]
    assert "lineage changed" in NT.stop_decision(unseen, 9)["message"] and not NT.stop_decision(unseen, 9)["stop"]
    # a ledger of another store refuses
    L._dump(NT.rounds_path(fresh), dict(name="someone else", rounds=[]))
    refuses(lambda: NT.load_rounds(fresh), "not the rounds ledger")


# ---------------------------------------------------------------- release

def copy_names(world, dst):
    shutil.copytree(world.sp.parent, dst / "names")
    return dst / "names" / world.sp.name


def test_release(world, tmp_path):
    sp, pv, ref = world.sp, world.pv, world.ref
    for n in range(2):
        NT.record_round(sp, n)
    L.merge(sp, {"domain": {"2": "D two"}}, 3)
    # a copy in the state after round 1 plus a change: the rule says continue
    o2 = copy_names(world, tmp_path / "open")
    NT.record_round(o2, 2)
    out2 = tmp_path / "open_out"
    s0 = listing(out2)
    refuses(lambda: NT.release(o2, out2, 1, 5, tables(), pv, ref=ref), "release refused", "continue")
    assert listing(out2) == s0, "a refused release wrote"
    o3 = tmp_path / "no_rounds" / "names" / sp.name
    o3.parent.mkdir(parents=True)
    shutil.copy(sp, o3)
    refuses(lambda: NT.release(o3, out2, 1, 5, tables(), allow_open=True), "no round recorded")
    L._dump(tmp_path / "other_lin.json", json.loads(world.lin.read_text()))   # the same ops, another file
    refuses(lambda: NT.release(o2, out2, 1, 5, tables(), lineage=tmp_path / "other_lin.json", allow_open=True),
            "lineage differ from round 2")
    called = []

    def lazy():
        called.append(1)
        return tables()
    refuses(lambda: NT.release(o2, out2, 1, 5, lazy, pv), "release refused")
    assert not called, "gene tables were read before the refusals"
    r = NT.release(o2, out2, 1, 5, lazy, pv, ref=ref, allow_open=True)
    prov = json.loads((out2 / "release_v1" / "provenance.json").read_text())
    assert prov["parameters"]["allow_open"] and not prov["stop"]["stop"] and r["open"], prov["stop"]
    assert prov["what"] == "Label release" and called
    # the main store: labels move after the last round -> refused
    NT.record_round(sp, 2)
    NT.record_round(sp, 3)
    out = tmp_path / "rel"
    L.merge(sp, {"region_tree": {"2": "Region C"}}, 4)
    s1 = listing(out)
    refuses(lambda: NT.release(sp, out, 1, 5, tables(), pv), "labels changed since round 3",
            "record a round first")
    assert listing(out) == s1
    NT.record_round(sp, 4)
    refuses(lambda: NT.release(sp, out, 1, 5, tables(), pv), "the stop rule says continue")
    NT.record_round(sp, 5)
    s1 = listing(out)                                    # stable now; a stale mark keeps the label text
    NT.mark_stale(sp, {"region_tree": {"2": "test"}}, "test op")
    refuses(lambda: NT.release(sp, out, 2, 5, tables(), pv), "stale differ from round 5", "record a round first")
    assert listing(out) == s1, "a refused release wrote"
    L.merge(sp, {"region_tree": {"2": "Region C"}}, 5)     # re-tagged with the same text: the round-5 state again
    dry = NT.release(sp, out, 2, 5, tables(), pv, ref=ref, dry_run=True)
    assert dry["dry_run"] and listing(out) == s1
    r = NT.release(sp, out, 2, 5, tables(), pv, ref=ref, sources={"genes": "test tables"})
    p = out / "release_v2"
    assert r["path"] == str(p)
    assert sorted(os.listdir(p)) == sorted([sp.name, "syn.t1-f6.tsv", world.lin.name, "label_status.json",
                                            "provenance.json", "ref_diff.json", "region_labels.json",
                                            "unresolved.tsv"]), os.listdir(p)
    prov = json.loads((p / "provenance.json").read_text())
    assert prov["stop"]["reasons"] == ["stable", "budget"] and len(prov["rounds"]) == 6 and prov["version"] == 2
    for role, f in (("store", sp), ("names_table", N.store_path(sp).with_name("syn.t1-f6.tsv")), ("verdicts", pv),
                    ("marker_reference", ref), ("lineage", world.lin), ("rounds", NT.rounds_path(sp))):
        assert prov["inputs"][role]["sha256"] == L.file_sha(f), role
    assert prov["sources"] == {"genes": "test tables"}
    assert json.loads((p / sp.name).read_text()) == json.loads(sp.read_text())
    rl = json.loads((p / "region_labels.json").read_text())
    assert rl["layers"]["tree"]["2"]["label"] == "Region C" and rl["layers"]["tree"]["2"]["hex"] is None
    assert rl["domains"]["2"]["label"] == "D two" and rl["layers"]["peel"]["0"]["label"] == "Peel zero"
    rows = list(csv.reader(open(p / "unresolved.tsv"), delimiter="\t"))
    assert rows[0] == ["kind", "id", "name", "reason"], rows[0]
    got = {(r_[0], r_[1].split(":")[-1], r_[3].split(":")[0].split(" ")[0]) for r_ in rows[1:]}
    for want in [("factor", "1", "no"), ("factor", "3", "home"), ("factor", "4", "unnamed"),
                 ("factor", "5", "confidence"), ("factor", "2", "home"),     # a red tier under an amber headline
                 ("region_tree", "1", "unknown"), ("child", "0", "child"), ("term", "term_delta", "contradicted")]:
        assert want in got, (want, sorted(got))
    assert not any(r_[0] == "region_tree" and r_[1] == "2" for r_ in rows), "a labelled region listed"
    assert not any("unlabelled dependent" in r_[3] for r_ in rows), "domain 2 is labelled now"
    assert r["gate"] == {"domains": 3, "untagged": 1}
    assert json.loads((p / "label_status.json").read_text())["build"] == BUILD
    refuses(lambda: NT.release(sp, out, 2, 5, tables(), pv), "release_v2", "never overwritten")
    refuses(lambda: NT.release(sp, out, 0, 5, tables(), pv), "version must be")


# ---------------------------------------------------------------- combine and stale

def _box(x0, x1):
    return {"type": "Polygon", "coordinates": [[[x0, 0], [x1, 0], [x1, 1], [x0, 1], [x0, 0]]]}


def _feat(x0, x1, **props):
    return {"type": "Feature", "geometry": _box(x0, x1), "properties": props}


def partitions(d):
    tree = [_feat(0, 2, title="C0", level="class", class_token="0", n_hex=10, sections="0", top_factors="0:0.67|1:0.33"),
            _feat(3, 5, title="C1", level="class", class_token="1", n_hex=10, sections="1", top_factors="2:0.67|1:0.33"),
            _feat(0, 1, title="C0/D0", level="domain", domain_id=0, class_token="0", n_hex=4, top_factors="1:0.8"),
            _feat(3, 4, title="C1/D1", level="domain", domain_id=1, class_token="1", n_hex=4, kind="rescued",
                  top_factors="1:0.6"),
            _feat(1, 2, title="C0/D2", level="domain", domain_id=2, class_token="0", n_hex=4, top_factors="0:0.9"),
            _feat(4, 5, title="C1/D3", level="domain", domain_id=3, class_token="1", n_hex=4, top_factors="2:0.9")]
    alt = [_feat(0, 1, title="5", top_factors="0:0.9|1:0.1"), _feat(1, 2, title="6", top_factors="1:1.0"),
           _feat(2, 3, title="7", top_factors="2:1.0")]
    paths = []
    for name, feats in (("tree", tree), ("alt", alt)):
        p = d / f"{name}.geojson"
        p.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
        paths.append(p)
    return [M.read_partition(p) for p in paths]


@pytest.fixture
def cworld(tmp_path):
    sp = tmp_path / "names" / "syn.t1-f4.labels.json"
    L.init(sp, BUILD, {"factor": range(4)})
    parts = partitions(tmp_path)
    M.register_partitions(sp, L.load(sp), parts)
    L.merge(sp, {"factor": {"0": "P zero", "1": "P one", "2": "P two"}, "domain": {"0": "D zero", "2": "D two"},
                 "region_tree": {"0": "R zero"},
                 "region_alt": {"5": "R five", "6": {"label": "R six", "evidence": "genes: g1 | term: term_x | round 1"},
                                "7": "R seven"}}, 1)
    return sp, parts


def snap(sp):
    lp = NT.lineage_path(sp)
    return sp.read_bytes(), lp.read_bytes() if lp.is_file() else None


def test_combine(cworld):
    sp, parts = cworld
    before = L.load(sp)["labels"]
    dry = NT.combine(sp, [2, 0], "P combined", 2, parts=parts, note="one tissue", dry_run=True)
    assert not dry["written"] and not NT.lineage_path(sp).exists() and L.load(sp)["labels"] == before
    rec = NT.combine(sp, [2, 0], "P combined", 2, parts=parts, note="one tissue", by="user")
    after = L.load(sp)["labels"]
    for p, old in (("0", "P zero"), ("2", "P two")):
        e = after["factor"][p]
        assert e["label"] == "P combined" and e["prev"] == old and e["confidence"] == NT.COMBINED, e
        assert "factors [0, 2]" in e["evidence"] and "note: one tissue" in e["evidence"], e
    assert after["factor"]["1"] == before["factor"]["1"]
    stale = {(k, i) for k, v in rec["stale"].items() for i in v}
    assert stale == {("domain", "2"), ("domain", "3"), ("region_tree", "0"), ("region_tree", "1"),
                     ("region_alt", "5"), ("region_alt", "7")}, stale
    assert "holds domain 2 (factor 0)" in rec["stale"]["region_tree"]["0"], rec["stale"]
    assert rec["unlabelled"] == {"domain": ["3"], "region_tree": ["1"]}, rec["unlabelled"]
    e = after["region_tree"]["0"]
    assert e["label"] == "R zero" and e["stale"] and "combine C1" in e["stale_reason"], e
    assert e["history"] == before["region_tree"]["0"]["history"], "a stale mark is not a pass"
    assert after["region_alt"]["6"] == before["region_alt"]["6"], "region 6 lists no combined factor"
    lin = json.loads(NT.lineage_path(sp).read_text())
    assert [o["op"] for o in lin["ops"]] == ["C1"] and lin["ops"][0]["previous"] == {"0": "P zero", "2": "P two"}
    rep = NT.stale_report(L.load(sp), lin)
    assert {k: sorted(v) for k, v in rep["labels"].items()} == {"domain": ["2"], "region_alt": ["5", "7"],
                                                                 "region_tree": ["0"]}, rep
    assert rep["unlabelled"] == {"domain": ["3"], "region_tree": ["1"]}
    # the combined factors and the stale state reach the status, the rounds and the stop rule
    t = {str(i): dict(top=[[f"g{i}", 0.5]], specific=[[f"g{i}", 2.0]]) for i in range(4)}
    doc = NT.status_doc(sp, t)
    f0 = entry(doc, f"{BUILD}:0")
    assert f0["support"] == "provisional" and f0["lineage"][0]["op"] == "C1" and f0["lineage"][0]["label"] == \
        "P combined"
    assert NT.snapshot(sp)["n_stale"] == 6
    # refusals write nothing
    s0 = snap(sp)
    refuses(lambda: NT.combine(sp, [0, 1], "x", 3, parts=parts), "already combined in ['C1']")
    refuses(lambda: NT.combine(sp, [1], "x", 3, parts=parts), "at least 2")
    refuses(lambda: NT.combine(sp, [1, 3], " ", 3, parts=parts), "non-empty parent label")
    refuses(lambda: NT.combine(sp, [1, 3], "x", 3, parts=parts, note="y | term: term_x"), "'|' separates")
    refuses(lambda: NT.combine(sp, [1, 3], "x", 2, parts=parts), "does not increase")
    refuses(lambda: NT.combine(sp, [1, 9], "x", 3, parts=parts), "not factors of the store")
    refuses(lambda: NT.combine(sp, [1, 3], "x", 3, parts=parts[:1]), "give each with --regions", "'alt'")
    assert snap(sp) == s0, "a refused combine wrote"
    # --min-share: a region listing the factor below it (and holding none of its domains) is not a dependent
    d = NT.dependents(parts, [1], min_share=0.5)
    assert "5" not in d["region_alt"] and "6" in d["region_alt"] and "0" in d["region_tree"], d
    # a later pass that labels a stale item clears it
    L.merge(sp, {"region_tree": {"0": "R zero, re-tagged"}}, 3)
    assert "region_tree" not in NT.stale_report(L.load(sp), lin)["labels"]
    L.merge(sp, {"domain": {"3": "D three"}}, 4)                # an unlabelled dependent labelled: no longer open
    assert "domain" not in NT.stale_report(L.load(sp), lin)["unlabelled"]
    # region_labels carries the partitions' footprint
    rl = NT.region_labels(L.load(sp), parts)
    assert rl["layers"]["tree"]["0"]["hex"] == 10 and rl["layers"]["tree"]["0"]["sections"] == ["0"]
    assert rl["domains"]["1"]["kind"] == "rescued" and rl["domains"]["2"]["stale"]
    assert NT.region_labels(L.load(sp))["layers"]["alt"]["5"]["hex"] is None


# ---------------------------------------------------------------- CLI on a toy Catalog in a Runbook

@pytest.fixture
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    folder = make_single(tmp_path / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(48), seed=1)
    rb = tmp_path / "rb"
    (rb / "names").mkdir(parents=True)
    (rb / "runbook.yaml").write_text(f"name: rb\ndatasets:\n  toy: {folder}\n")
    ref = tmp_path / "ref.tsv"
    ref.write_text(HEAD + "term_x\t\t\tG000;G006;G012;G018\t\t\t\t\t\t\n")
    return tmp_path, folder, rb, ref


def test_cli(toy, run_json):
    tmp, folder, rb, ref = toy
    sp = rb / "names" / "toy.t12-f6.labels.json"
    pk_path = tmp / "res" / "packets_r0.json"
    code, js = run_json("annotate", "packets", str(sp), "--ref", str(ref), "--round", "0", "-o", str(pk_path))
    assert code == 0, js
    pk = json.loads(pk_path.read_text())
    spec0 = [g for g, _ in pk["items"]["factor"]["0"]["specific"]]
    props = tmp / "props.json"
    props.write_text(json.dumps({"name": pk["name"], "build": pk["build"], "round": 0,
                                 "proposals": {"factor": {"0": {"label": "term x cells", "genes": spec0[:1],
                                                                "term": "term_x"},
                                                          "1": {"label": "unknown"}}}}))
    code, js = run_json("annotate", "packets", "merge", str(sp), "--proposals", str(props), "--packets",
                        str(pk_path), "--pass", "1")
    assert code == 0, js
    # status from the Catalog (the store's Runbook Alias) and from the packets give the same support
    code, js = run_json("annotate", "status", str(sp), "--ref", str(ref), "-o", str(tmp / "st"))
    assert code == 0, js
    sup = {e["key"].split(":")[-1]: e["support"] for e in js["result"]["entries"]}
    assert sup["0"] == "supported" and sup["1"] == "provisional", sup
    assert (tmp / "st" / "label_status.json").is_file() and (tmp / "st" / "ref_diff.json").is_file()
    assert (tmp / "st" / "label_status.provenance.json").is_file()
    assert js["result"]["home_check"].startswith("not measured")
    code, js2 = run_json("annotate", "status", str(sp), "--packets", str(pk_path), "-o", str(tmp / "st2"))
    assert code == 0 and [e["support"] for e in js2["result"]["entries"]] == \
        [e["support"] for e in js["result"]["entries"]], js2
    # an explicit Dataset (-d) and a verdict table: lights beside support
    pvt = tmp / "pv.tsv"
    pd.DataFrame([(0, "T0", "GENUINE", 5.0, 0.6), (1, "T1", "NOTPROG-TAIL", 2.0, 0.1)],
                 columns=["factor", "bed", "verdict", "enrichment", "residency"]).to_csv(pvt, sep="\t", index=False)
    code, js3 = run_json("annotate", "status", str(sp), "-d", str(folder), "--verdicts", str(pvt), "-o",
                         str(tmp / "st3"))
    assert code == 0, js3
    lt = {e["key"].split(":")[-1]: (e["support"], e["light"]) for e in js3["result"]["entries"]}
    assert lt["0"] == ("supported", "green") and lt["1"] == ("provisional", "red") and lt["2"][1] == "grey", lt
    assert js3["result"]["home_check"] == "pair_verdicts table"
    code, js = run_json("annotate", "round", str(sp), "--round", "0")
    assert code == 0 and js["result"]["round"] == 0, js
    code, js = run_json("annotate", "round", str(sp), "--round", "2")
    assert code == 4 and "the next round is 1" in js["message"]
    code, js = run_json("annotate", "stop", str(sp), "--budget", "4", "--fail-if-continue")
    assert code == 4 and "first round" in js["message"] and js["result"]["stop"] is False, js
    code, js = run_json("annotate", "stop", str(sp), "--budget", "4")
    assert code == 0 and js["result"]["stop"] is False
    code, js = run_json("names", "release", str(sp), "--version", "1", "--budget", "4", "-o", str(tmp / "rel"))
    assert code == 4 and "release refused" in js["message"] and not (tmp / "rel").exists()
    code, js = run_json("names", "release", str(sp), "--version", "1", "--budget", "4", "--allow-open",
                        "--packets", str(pk_path), "--ref", str(ref), "-o", str(tmp / "rel"))
    assert code == 0 and js["result"]["open"] and (tmp / "rel" / "release_v1" / "ref_diff.json").is_file(), js
    assert any(g["key"] == "persist_passes" and g["class"] == "INHERITED" for g in js["result"]["gates"])
    prov = json.loads((tmp / "rel" / "release_v1" / "provenance.json").read_text())
    assert prov["inputs"]["packets"]["sha256"] == L.file_sha(pk_path)
    assert prov["gates"] == js["result"]["gates"]                  # the gate values are part of the release record
    assert any(g["key"] == "persist_passes" and g["class"] == "INHERITED" for g in prov["gates"])
    code, js = run_json("annotate", "combine", str(sp), "-k", "2,3", "--label", "parent", "--pass", "2",
                        "--dry-run")
    assert code == 0 and js["result"]["dry_run"] and js["result"]["op"] == "C1"
    assert not NT.lineage_path(sp).exists()
    code, js = run_json("annotate", "combine", str(sp), "-k", "0,3", "--label", "parent", "--pass", "2")
    assert code == 0 and L.current(L.load(sp))["0"] == "parent" and NT.lineage_path(sp).is_file(), js
    code, js = run_json("annotate", "round", str(sp), "--round", "1")
    code, js = run_json("annotate", "stop", str(sp), "--budget", "4")
    assert "lineage changed" in js["result"]["message"], js


# ---------------------------------------------------------------- plot presence (carto-ops echo_view)

COLS = ["factor", "bed", "enrichment", "verdict", "rung1_all", "rung2_genes", "payload"]
ROWS = [
    ["120", "T103", "29.388", "NOTPROG-BORROWED", "0.008",
     "Foxj1:fail(0.3x,0.5xraw,0.006/hex,n=2);Kiss1r:NOT_MEASURED(0.4x,0.6xraw,0.003/hex,n=1);Pifo:NOT_MEASURED",
     "borrowed carriers Pltp(owner F13 0.15), Rnaset2a(owner F89 0.08), Rbp1(owner F55 0.19)"],
    ["103", "T103", "117.2", "GENUINE", "0.81", "Dct:pass(80.1x,95.0xraw,0.912/hex,n=812)", ""],
    ["5", "T103", "3.1", "MIDDLE", "0.4", "", ""],
    ["6", "T103", "2.5", "INCONCLUSIVE", "", "", "no testable core gene"],
    ["7", "T103", "1.5", "GENUINE", "", "", ""],            # not enriched: outside the screen
    ["8", "T103", "4.0", "AMBIENT-DECLARED", "", "", ""],
]
V1 = [["no qualifying core evidence", "", "Foxj1:fail@1.62;Kiss1r:NOT_MEASURED@3;Pifo:NOT_MEASURED@3"],
      ["program supported", "Dct", "Dct:pass@2.1"], ["genes only", "Tnfsf11,Ccl19", ""], ["unassessable", "", ""],
      ["program supported", "", ""], ["AMBIENT-DECLARED", "", ""]]


def _tsv(p, cols, rows):
    with open(p, "w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(cols)
        w.writerows(rows)
    return p


@pytest.fixture
def pv(tmp_path):
    pre = _tsv(tmp_path / "pv.tsv", COLS, ROWS)
    v1 = _tsv(tmp_path / "pv1.tsv", COLS + ["presence_v1", "evidence_genes", "v1_genes"],
              [r + x for r, x in zip(ROWS, V1)])
    return pre, v1


def test_presence(pv):
    pre, v1 = pv
    rows = PR.read(pre)
    for bad in (lambda: PR.screen(rows, 2.0), lambda: PR.pair(rows, "F120", "T103")):   # pre-v1: never mapped
        with pytest.raises(PR.PresenceError) as e:
            bad()
        assert "presence_v1" in str(e.value)
    r1 = PR.read(v1)
    s1 = PR.screen(r1, 2.0)
    assert [s1[k] for k in PR.LABELS + ("other", "total")] == [1, 1, 1, 1, 1, 5], s1
    assert PR.pair(r1, 120, "T103")["word"] == "no qualifying core evidence"
    assert PR.pair(r1, 5, "T103")["word"] == "genes only: Tnfsf11, Ccl19"
    assert PR.pair(r1, 103, "T103")["lines"] == {"Dct": 2.1} and PR.pair(r1, 120, "T103")["lines"]["Foxj1"] == 1.62
    assert PR.label({"presence_v1": "genes only", "evidence_genes": "Tnfsf11"}, genes=False) == "genes only"
    q = PR.pair(r1, "F120", "T103")
    assert q["genes"][0][:3] == ("Foxj1", "fail", 0.3) and q["genes"][2][:2] == ("Pifo", "NOT_MEASURED")
    assert abs(q["owned"] - 0.008) < 1e-9
    assert q["carriers"] == [("Pltp", 13, 0.15), ("Rnaset2a", 89, 0.08), ("Rbp1", 55, 0.19)]
    assert PR.pair(r1, 103, "T103")["genes"][0][2] == 80.1
    assert PR.carriers("nothing localized (core scatter 0.2-1.0x comp, floor-fail)") == []
    for bad in (lambda: PR.pair(r1, 999, "T103"), lambda: PR.genes("Foxj1:fail(0.3x)"),
                lambda: PR.lines("Foxj1@x"), lambda: PR.parse_pair("T103")):
        with pytest.raises(PR.PresenceError):
            bad()
    assert PR.parse_pair("T103:F120") == ("T103", "120")


def test_cli_presence(pv, tmp_path, run_json):
    pre, v1 = pv
    code, js = run_json("plot", "presence", str(v1), "-o", str(tmp_path / "fig" / "p"))
    assert code == 4 and "presence.enrich_min" in js["message"], js          # no default baseline
    code, js = run_json("plot", "presence", str(v1), "--enrich", "2", "--pair", "T103:120", "--pair", "T103:5",
                        "-o", str(tmp_path / "fig" / "p"))
    assert code == 0, js
    r = js["result"]
    assert r["screen"]["total"] == 5 and [p["word"] for p in r["pairs"]] == ["no qualifying core evidence",
                                                                             "genes only: Tnfsf11, Ccl19"]
    for suf in ("screen.png", "screen.pdf", "screen.tsv", "screen.caption.md", "screen.message.md",
                "screen.plot.provenance.json", "pair.png", "pair.caption.md", "pair.message.md"):
        assert (tmp_path / "fig" / f"p.presence.{suf}").is_file(), suf
    rows = list(csv.reader(open(tmp_path / "fig" / "p.presence.screen.tsv"), delimiter="\t"))
    assert rows[1] == ["program supported", "green", "1"], rows
    assert "1 of 5 (20%) program supported" in (tmp_path / "fig" / "p.presence.screen.message.md").read_text()
    cap = (tmp_path / "fig" / "p.presence.pair.caption.md").read_text()
    assert "vermilion fail" in cap and "vermillion" not in cap
    # a Parameter file gives the baseline; --pair alone draws only the pairs
    pf = tmp_path / "params.yaml"
    pf.write_text("presence:\n  enrich_min:\n    value: 2.0\n    class: INHERITED\n    source: test\n")
    code, js = run_json("plot", "presence", str(v1), "--params", str(pf), "-o", str(tmp_path / "fig" / "q"))
    assert code == 0 and js["result"]["screen"]["total"] == 5
    code, js = run_json("plot", "presence", str(v1), "--pair", "T103:103", "-o", str(tmp_path / "fig" / "r"))
    assert code == 0 and "screen" not in js["result"] and (tmp_path / "fig" / "r.presence.pair.png").is_file()
    code, js = run_json("plot", "presence", str(pre), "--enrich", "2", "-o", str(tmp_path / "fig" / "s"))
    assert code == 4 and "presence_v1" in js["message"]
