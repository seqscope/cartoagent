"""cartoagent.annotate.markerref and `annotate markers-ref check` / `annotate packets [merge]`, offline.

Ported from carto-ops tests/test_catalog.py (synthetic term names term_*, genes g<i>), with an explicit `top`
everywhere (the carto-ops profile value is a stated code default here) and the annotview build replaced by a Labels
store, gene tables and a partition GeoJSON:

  - reference: a TSV and the same reference as JSON load to the same terms; one file with every error refuses
    naming each of them; a JSON stage [min, max] loads, and refuses beside stage_min
  - universe: a model.tsv header is skipped, a plain list and a model matrix load, a duplicate (also up to case)
    refuses
  - overlap: stats.hypergeom_tail equals scipy's survival function and a brute-force count; a term with more
    positive hits ranks first; a negative hit lowers the score; off-panel markers are dropped before K; a term with
    no marker on panel never hits; the stage flag marks, never drops; case-insensitive
  - packets: round 0 = factor packets, genes only; round 1 adds regions, domains, current labels, rejected terms,
    home / abroad with their lights ("not measured" without a verdict table); --kinds; refusals; deterministic
  - merge: cited genes keep the confidence, no cited gene leaves the name provisional, history and prev kept; a gene
    outside the evidence, another build or round, an unknown kind or id, a reserved confidence, a '|' and an approved
    factor refuse and write nothing; an independent check leaves the label (also on an approved factor); packets of
    another partition than the store holds refuse
  - CLI on a toy Catalog in a Runbook: markers-ref check, packets round 0 / 1 and packets merge (an approved factor
    refuses, --independent records a check; round 0 refuses --regions / --verdicts before reading them)
"""

import itertools
import json
import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sps

from cartoagent import labels as L, names as N, tools
from cartoagent.annotate import markerref as M
from cartoagent.stats import hypergeom_tail
from helpers.catalogs import make_single, model_genes, write_model_tables

GENES = [f"g{i}" for i in range(60)]
HEAD = "term\tparent\tsynonyms\tpositive\tnegative\tstage_min\tstage_max\tlocation\tadjacent\tsources\n"
TOP = 5


def refuses(fn, *want):
    with pytest.raises(M.MarkerRefError) as e:
        fn()
    for w in want:
        assert w in str(e.value), (w, str(e.value))
    return str(e.value)


def _write(p, txt):
    p.write_text(txt)
    return p


def reference_tsv(d):
    rows = ["term_a\t\tterm_alpha\tg0;g1;g2;g3\tg50\t2\t6\tcore\tterm_b\tsource one",
            "term_b\t\t\tg0;g40;g41\tg1\t\t\t\t\t",
            "term_c\tterm_a\t\tg2;G3;g30;zz_off\t\t5\t9\t\t\t",       # G3: case-insensitive; zz_off off panel
            "term_d\t\t\tg10;g11;g12\t\t\t\t\t\t",
            "term_off\t\t\tzz1;zz2\t\t\t\t\t\t"]                           # no marker on panel: untestable
    return _write(d / "ref.tsv", HEAD + "\n".join(rows) + "\n")


@pytest.fixture
def ref(tmp_path):
    return M.load_reference(str(reference_tsv(tmp_path)))


# ---------------------------------------------------------------- reference

def test_reference(tmp_path, ref):
    T = {t["term"]: t for t in ref["terms"]}
    assert list(T) == ["term_a", "term_b", "term_c", "term_d", "term_off"]
    a = T["term_a"]
    assert a["positive"] == ["g0", "g1", "g2", "g3"] and a["negative"] == ["g50"] and a["synonyms"] == ["term_alpha"]
    assert a["stage"] == [2.0, 6.0] and a["location"] == "core" and a["adjacent"] == ["term_b"]
    assert a["sources"] == ["source one"]
    assert T["term_c"]["parent"] == "term_a" and T["term_b"]["stage"] is None and T["term_b"]["parent"] is None
    js = dict(terms=[dict(term=t["term"], parent=t["parent"], synonyms=t["synonyms"], positive=t["positive"],
                          negative=t["negative"], location=t["location"], adjacent=t["adjacent"], sources=t["sources"],
                          **({"stage": t["stage"]} if t["stage"] else {})) for t in ref["terms"]])
    rj = M.load_reference(str(_write(tmp_path / "ref.json", json.dumps(js))))
    assert rj["terms"] == ref["terms"], "JSON and TSV references differ"
    bad = HEAD.rstrip("\n") + "\textra\n" + "\n".join([
        "term_a\t\t\tg0\t\t\t\t\t\t\t",
        "\t\t\tg1\t\t\t\t\t\t\t",                       # empty term
        "term_a\t\t\tg2\t\t\t\t\t\t\t",                 # duplicate term
        "term_b\t\tTERM_A\tg3\t\t\t\t\t\t\t",           # synonym naming another term
        "term_c\tnope\t\tg4\t\t\t\t\t\t\t",             # unknown parent
        "term_d\tterm_e\t\tg5\t\t\t\t\t\t\t",           # cycle d -> e -> d
        "term_e\tterm_d\t\tg6\t\t\t\t\t\t\t",
        "term_f\t\t\t\t\t\t\t\t\t\t",                   # no positive marker
        "term_g\t\t\tg7;g8\tG8\t\t\t\t\t\t",            # both positive and negative
        "term_h\t\t\tg9\t\tearly\t\t\t\t\t",            # stage not a number
        "term_i\t\t\tg9\t\t7\t3\t\t\t\t",               # min > max
        "term_j\t\t\tg1, g2\t\t\t\t\t\t\t",             # a comma-separated cell
        "term_k\t\t\tg9\t\t\t\t\tnope_adj\t\t",         # adjacent naming no term
        "term_l\t\t\tg9\t\t\t\t\tTERM_L\t\t"])          # adjacent naming the term itself
    e = refuses(lambda: M.load_reference(str(_write(tmp_path / "bad.tsv", bad + "\n"))), "unknown field", "'extra'",
                "empty term", "comma or a space ['g1, g2']", "adjacent ['nope_adj'] name no term",
                "adjacent names the term itself", "already names term 'term_a'", "unknown parent 'nope'",
                "parent cycle", "no positive marker", "both positive and negative ['G8']", "'early' is not a number",
                "stage_min 7 > stage_max 3")
    assert e.count("already names") == 2, e
    refuses(lambda: M.load_reference(str(_write(tmp_path / "b.json", json.dumps(
        {"terms": [{"term": "x", "positive": ["g1"], "stage": [1]}]})))), "[min, max]")
    refuses(lambda: M.load_reference(str(_write(tmp_path / "b1.json", json.dumps(
        {"terms": [{"term": "x", "positive": ["g1"], "stage": [1, 4], "stage_min": 2}]})))), "both given")
    refuses(lambda: M.load_reference(str(_write(tmp_path / "b2.json", json.dumps({"terms": "x"})))),
            "JSON Marker reference")
    refuses(lambda: M.load_reference(str(_write(tmp_path / "b3.tsv", HEAD))), "no term")
    refuses(lambda: M.load_reference(str(tmp_path / "missing.tsv")), "not found")


def test_universe(tmp_path):
    model = _write(tmp_path / "model.tsv", "Feature\t0\t1\n" + "".join(f"{g}\t1.0\t2.0\n" for g in GENES))
    assert M.read_universe(model) == GENES
    assert M.read_universe(_write(tmp_path / "u.txt", "gene\ng1\ng2\n")) == ["g1", "g2"]
    assert M.read_universe(_write(tmp_path / "u2.txt", "g1\ng2\n")) == ["g1", "g2"]
    mm = pd.DataFrame(np.ones((3, 2)), index=pd.Index(["a", "b", "c"], name="gene"), columns=[0, 1])
    assert M.read_universe(mm) == ["a", "b", "c"] and M.read_universe(["x", "y"]) == ["x", "y"]
    refuses(lambda: M.read_universe(_write(tmp_path / "u3.txt", "g1\ng1\n")), "duplicate")
    refuses(lambda: M.read_universe(_write(tmp_path / "u4.txt", "g1\nG1\n")), "duplicate", "'g1' / 'G1'")
    refuses(lambda: M.read_universe(_write(tmp_path / "u5.txt", "gene\n")), "no gene")
    refuses(lambda: M.read_universe(["a", "A"]), "duplicate")


# ---------------------------------------------------------------- overlap

def test_hypergeom_tail_matches_scipy_and_brute_force():
    for N_, K, n in itertools.product((10, 37, 200, 5000), (0, 1, 4, 9), (0, 1, 5, 12)):
        if K > N_ or n > N_:
            continue
        for h in range(0, min(K, n) + 1):
            p, lp = hypergeom_tail(h, N_, K, n)
            want = 1.0 if h <= 0 else float(sps.hypergeom.sf(h - 1, N_, K, n))
            assert math.isclose(p, want, rel_tol=1e-9, abs_tol=1e-300), (N_, K, n, h, p, want)
            if want > 0:
                assert math.isclose(lp, -math.log10(want), rel_tol=1e-9, abs_tol=1e-12)
    for N_, K, n in ((8, 3, 4), (9, 4, 5), (7, 0, 3), (6, 6, 2)):          # brute force over every draw
        succ = set(range(K))
        draws = list(itertools.combinations(range(N_), n))
        for h in range(0, min(K, n) + 1):
            want = sum(len(succ & set(s)) >= h for s in draws) / len(draws)
            p, lp = hypergeom_tail(h, N_, K, n)
            assert abs(p - want) < 1e-12 and abs(lp - (-math.log10(want))) < 1e-9
    p, lp = hypergeom_tail(200, 20000, 200, 200)                           # far below double range
    want = sum(math.log10(v) for v in range(19801, 20001)) - sum(math.log10(v) for v in range(1, 201))
    assert p == 0.0 and abs(lp - want) < 1e-6 and lp > 400
    with pytest.raises(ValueError, match="need"):
        hypergeom_tail(1, 5, 6, 2)


def test_overlap(ref):
    hits = M.overlap(["g0", "g1", "g2", "G3"], ref, GENES, TOP)
    by = {h["term"]: h for h in hits}
    assert hits[0]["term"] == "term_a" and "term_off" not in by and "term_d" not in by, hits
    a = by["term_a"]
    assert a["h"] == 4 and a["K"] == 4 and a["n"] == 4 and a["N"] == 60 and a["genes"] == ["g0", "g1", "g2", "G3"]
    assert a["neg_genes"] == [] and a["p_neg"] == 1.0 and a["off_panel"] == 0 and a["in_window"] is None
    assert a["location"] == "core" and by["term_c"]["location"] == ""
    c = by["term_c"]
    assert c["K"] == 3 and c["off_panel"] == 1 and c["h"] == 2 and c["parent"] == "term_a", c
    b = by["term_b"]                                                       # g0 hits; g1 hits its negative marker
    assert b["h"] == 1 and b["neg_genes"] == ["g1"] and b["p_neg"] < 1, b
    pb = {h["term"]: h for h in M.overlap(["g0", "g9", "g8", "g7"], ref, GENES, TOP)}["term_b"]
    assert pb["h"] == 1 and pb["neg_genes"] == [] and b["score"] < pb["score"]
    p, lp = hypergeom_tail(4, 60, 4, 4)
    assert a["p_pos"] == float(f"{p:.4g}") and a["score"] == float(f"{lp:.4g}")
    cut = []
    assert M.overlap(["g0", "g1", "g2", "G3"], ref, GENES, 1, cut=cut) == hits[:1] and cut == [len(hits) - 1]
    w = {h["term"]: h["in_window"] for h in M.overlap(["g0", "g1", "g2", "g3"], ref, GENES, TOP, stage=8)}
    assert w == {"term_a": False, "term_c": True, "term_b": None}, w      # flagged, never dropped
    assert M.overlap(["zz1", "zz2"], ref, GENES, TOP) == []                # off the universe: cut first
    assert M.overlap(["g0", "g1", "g2", "g3"], ref, GENES, TOP) == M.overlap(["g3", "g2", "g1", "g0"], ref, GENES,
                                                                             TOP)
    assert M.untestable(ref, GENES) == ["term_off"]
    refuses(lambda: M.overlap(["g0"], ref, GENES, 0), "top")
    chk = M.check_reference(ref, GENES)
    assert chk["terms"] == 5 and chk["with_parent"] == 1 and chk["positive_off_panel"] == 3
    assert chk["untestable"] == ["term_off"]


# ---------------------------------------------------------------- packets (synthetic store and tables)

def tg(gs):
    return [[g, 0.1] for g in gs]


TABLES = {"0": dict(top=tg(["g0", "g1", "g2"]), specific=tg(["g3", "g0"])),
          "1": dict(top=tg(["g0", "g40"]), specific=tg(["g41", "g1"])),
          "2": dict(top=tg(["g10", "g11"]), specific=tg(["g12"])),
          "3": dict(top=tg(["g20"]), specific=[])}


def _box(x0, x1):
    return {"type": "Polygon", "coordinates": [[[x0, 0], [x1, 0], [x1, 1], [x0, 1], [x0, 0]]]}


def partition(d, name="tree.geojson", genes0="g1;g2;g3"):
    feats = [
        {"type": "Feature", "geometry": _box(0, 2), "properties": {
            "title": "DOM.0", "level": "class", "class_token": "0", "n_hex": 6, "sections": "0,1", "genes": genes0,
            "top_factors": "0:A:0.5|1:0.2"}},
        {"type": "Feature", "geometry": _box(3, 4), "properties": {
            "title": "DOM.1", "level": "class", "class_token": "1", "n_hex": 4, "sections": "1", "genes": "g10;g12",
            "top_factors": "2:0.6"}},
        {"type": "Feature", "geometry": _box(0, 1), "properties": {
            "title": "DOM.0/D001", "level": "domain", "domain_id": 1, "class_token": "0", "n_hex": 3,
            "sections": "0", "top_factors": "0:0.7"}},
        {"type": "Feature", "geometry": _box(3, 3.5), "properties": {
            "title": "DOM.1/D002", "level": "domain", "domain_id": 2, "class_token": "1", "n_hex": 2,
            "sections": "1", "kind": "rescued", "top_factors": "2:0.5|3:0.3"}}]
    return _write(d / name, json.dumps({"type": "FeatureCollection", "features": feats}))


def verdicts_tsv(d, extra=(), name="pair_verdicts.tsv"):
    rows = [(0, "T0", "GENUINE", 3.0, 0.4), (0, "P3", "ECHO-2", 1.5, 0.05), (0, "L1", "MIDDLE", 2.5, 0.1),
            (1, "CF1", "INCONCLUSIVE", 2.0, 0.2), (2, "T2", "AMBIENT-DECLARED", "", "")] + list(extra)
    p = d / name
    pd.DataFrame(rows, columns=["factor", "bed", "verdict", "enrichment", "residency"]).to_csv(p, sep="\t",
                                                                                              index=False)
    return str(p)


GATE_CHECK = {"pass": 2, "label": "term_a", "confidence": "anatomy_gate:contradicted",
              "evidence": "term=term_a | sections=0,1 | absent in section(s) 0 (term_a), 1 (term_a) | anatomy 0"}


@pytest.fixture
def store(tmp_path):
    """A Labels store (factor ids 0-3) at tmp/names/syn.t1-f4.labels.json, build b0001."""
    sp = tmp_path / "names" / "syn.t1-f4.labels.json"
    L.init(sp, "b0001", {"factor": ["0", "1", "2", "3"]}, name="syn")
    return sp


def test_partition(tmp_path):
    P = M.read_partition(partition(tmp_path))
    assert P["layer"] == "tree" and sorted(P["regions"]) == ["0", "1"] and sorted(P["domains"]) == ["1", "2"]
    r0 = P["regions"]["0"]
    assert r0["comp"] == [[0, 0.5], [1, 0.2]] and r0["genes"] == ["g1", "g2", "g3"] and r0["sections"] == ["0", "1"]
    assert P["domains"]["2"]["factor"] == 2 and P["domains"]["2"]["kind"] == "rescued"
    assert M.parse_regions_arg("x=" + str(tmp_path / "tree.geojson"))[0] == "x"
    # a class without top_factors: its member domains' mix, weighted by hexagons
    doc = json.loads((tmp_path / "tree.geojson").read_text())
    doc["features"][0]["properties"].pop("top_factors")
    doc["features"][0]["properties"]["member_domains"] = "D001"
    P2 = M.read_partition(_write(tmp_path / "t2.geojson", json.dumps(doc)))
    assert P2["regions"]["0"]["comp"] == [[0, 0.7]] and "weighted" in P2["regions"]["0"]["comp_note"]
    doc["features"][1]["properties"]["class_token"] = "0"
    refuses(lambda: M.read_partition(_write(tmp_path / "dup.geojson", json.dumps(doc))), "region id '0' twice")
    plain = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": _box(0, 1), "properties": {"title": "glom 1"}}]}
    P3 = M.read_partition(_write(tmp_path / "glom.rois.geojson", json.dumps(plain)))
    assert P3["layer"] == "glom" and list(P3["regions"]) == ["glom 1"] and P3["domains"] == {}


def test_packets(tmp_path, ref, store):
    part = M.read_partition(partition(tmp_path))
    st = L.load(store)
    pk, summ = M.build_packets(st, TABLES, ref, GENES, 0, TOP)
    assert set(pk["items"]) == {"factor"} and pk["build"] == "b0001" and pk["round"] == 0
    assert pk["universe"]["n"] == 60 and pk["marker_reference"]["terms"] == 5
    f0 = pk["items"]["factor"]["0"]
    assert f0["evidence_genes"] == ["g0", "g1", "g2", "g3"] and f0["hits"][0]["term"] == "term_a", f0
    for it in pk["items"]["factor"].values():
        assert not {"label", "home", "abroad", "regions"} & set(it), sorted(it)
    assert summ["untestable"] == ["term_off"] and summ["items"] == {"factor": 4}
    again, _ = M.build_packets(st, TABLES, ref, GENES, 0, TOP)
    assert json.dumps(again, sort_keys=True) == json.dumps(pk, sort_keys=True), "packets are not deterministic"
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES[:30], 0, TOP), "not in the universe", "g40")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, 0, TOP, parts=[part]), "round 0")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, 0, TOP, kinds=["region"]), "round 0: factor only")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, 1, TOP, kinds=["regions"]), "choose from")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, 1, TOP, kinds=["domain"]), "need a partition")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, -1, TOP), "round")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, 1, TOP, verdicts=verdicts_tsv(
        tmp_path, [(9, "T9", "GENUINE", 1, 1)], "v9.tsv")), "[9]", "another model")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, 1, TOP, verdicts=verdicts_tsv(
        tmp_path, [(1, "P2", "MAYBE", 1, 1)], "vm.tsv")), "'MAYBE'", "no traffic light")
    assert all(M.light(old) == M.light(new) == "red" for old, new in M.NOT_PROGRAM.items())
    assert [M.light(v) for v in ("GENUINE", "MIDDLE", "INCONCLUSIVE", "ECHO-3", "AMBIENT-DECLARED", "EYES")] == \
        ["green", "amber", "amber", "red", "red", "red"]
    assert [M.light(v) for v in ("program supported", "genes only", "no qualifying core evidence",
                                 "unassessable")] == ["green", "amber", "red", "grey"]
    refuses(lambda: M.light("genes only: Tnfsf11"), "no traffic light")
    v1t = tmp_path / "pv_v1.tsv"
    v1t.write_text("factor\tbed\tverdict\tpresence_v1\tenrichment\tresidency\n0\tT0\tGENUINE\tgenes only\t9\t0.5\n"
                   "0\tP3\tNOTPROG-TAIL\tno qualifying core evidence\t2\t0.1\n0\tL1\tGENUINE\tprogram supported\t3\t0.2\n")
    ha = M.home_abroad(str(v1t), [0, 1])[0]
    assert [(e["bed"], e["verdict"], e["presence"], e["light"]) for e in ha["home"]] == \
        [("T0", "GENUINE", "genes only", "amber")]
    assert [(e["bed"], e["light"]) for e in ha["abroad"]] == [("L1", "green"), ("P3", "red")]
    assert M.row_light({"verdict": "GENUINE"}) == "green"
    # round 1: labels, a gate rejection, regions, domains, home / abroad
    M.register_partitions(store, st, [part])
    L.merge(store, {"factor": {"0": {"label": "name zero", "confidence": "high"}},
                    "region_tree": {"0": {"label": "term_a"}}}, 1)
    L.merge(store, {"region_tree": {"0": GATE_CHECK}}, 2, independent=True)
    L.merge(store, {"region_tree": {"0": {"label": "unknown", "confidence": "anatomy_gate"}}}, 2)
    st = L.load(store)
    vt = verdicts_tsv(tmp_path)
    pk1, _ = M.build_packets(st, TABLES, ref, GENES, 1, TOP, parts=[part], verdicts=vt)
    assert set(pk1["items"]) == {"factor", "region_tree", "domain"}, list(pk1["items"])
    unk = {"label": "unknown", "confidence": "anatomy_gate"}
    r0 = pk1["items"]["region_tree"]["0"]
    assert r0["label"] == unk and r0["rejected"] == [{"term": "term_a", "pass": 2}], r0
    assert pk1["items"]["region_tree"]["1"]["rejected"] == [] and pk1["items"]["domain"]["1"]["rejected"] == []
    assert pk1["items"]["factor"]["0"]["regions"] == [["tree", "0", 0.5, unk]]
    assert pk1["items"]["factor"]["2"]["regions"] == [["tree", "1", 0.6, None]]
    assert pk1["items"]["factor"]["3"]["regions"] == []
    assert pk1["items"]["factor"]["0"]["label"] == {"label": "name zero", "confidence": "high"}
    assert pk1["items"]["factor"]["1"]["label"] is None
    p0 = pk1["items"]["factor"]["0"]
    assert [(e["bed"], e["light"]) for e in p0["home"]] == [("T0", "green")]
    assert [(e["bed"], e["verdict"], e["light"]) for e in p0["abroad"]] == [("L1", "MIDDLE", "amber"),
                                                                           ("P3", "ECHO-2", "red")]
    assert pk1["items"]["factor"]["1"]["home"][0]["light"] == "amber"
    p2 = pk1["items"]["factor"]["2"]["home"][0]
    assert p2["light"] == "red" and p2["enrichment"] is None
    assert r0["comp"][0] == [0, 0.5, {"label": "name zero", "confidence": "high"}] and r0["comp"][1][2] is None
    assert r0["hits"][0]["term"] == "term_a" and r0["hits"][0]["genes"] == ["g1", "g2", "g3"]
    assert r0["evidence_genes"][:3] == ["g1", "g2", "g3"] and "g41" in r0["evidence_genes"] and r0["domains"] == ["1"]
    dm = pk1["items"]["domain"]["2"]
    assert dm["factor"] == 2 and dm["evidence_genes"] == ["g10", "g11", "g12"] and dm["region"] == {"tree": "1"}
    assert dm["kind"] == "rescued"
    no_v, _ = M.build_packets(st, TABLES, ref, GENES, 1, TOP, parts=[part])
    assert no_v["items"]["factor"]["0"]["home"].startswith("not measured")
    tags, _ = M.build_packets(st, TABLES, ref, GENES, 1, TOP, parts=[part], verdicts=vt, kinds=["region", "domain"])
    names, _ = M.build_packets(st, TABLES, ref, GENES, 1, TOP, parts=[part], verdicts=vt, kinds=["factor"])
    assert set(tags["items"]) == {"region_tree", "domain"} and set(names["items"]) == {"factor"}
    assert names["settings"]["kinds"] == ["factor"] and names["items"]["factor"] == pk1["items"]["factor"]
    # another partition for the same layer: the store refuses it
    other = M.read_partition(partition(tmp_path, "tree2.geojson", genes0="g1;g2"), "tree")
    refuses(lambda: M.build_packets(st, TABLES, ref, GENES, 1, TOP, parts=[other]), "the regions changed")


def _prop(items, rnd=0, build="b0001"):
    return {"name": "syn", "build": build, "round": rnd, "proposals": items}


def test_merge(tmp_path, ref, store):
    part = M.read_partition(partition(tmp_path))
    st = L.load(store)
    p0, _ = M.build_packets(st, TABLES, ref, GENES, 0, TOP)
    good = _prop({"factor": {"0": {"label": "tissue a program", "genes": ["G3", "g0"], "term": "term_a",
                                   "confidence": "medium", "sources": ["reference"], "note": "top hit"},
                             "2": {"label": "unknown"}}})
    cov, prov = M.merge(store, p0, good, 1)
    assert prov == {"factor": ["2"]} and cov["factor"] == "2 / 4", (cov, prov)
    lab = L.load(store)["labels"]
    f0 = lab["factor"]["0"]
    assert f0["label"] == "tissue a program" and f0["confidence"] == "medium" and f0["pass"] == 1
    assert f0["evidence"].startswith("genes: g3, g0 | term: term_a | sources: reference | note: top hit | round 0")
    assert lab["factor"]["2"]["confidence"] == "provisional" and "none cited" in lab["factor"]["2"]["evidence"]
    before = store.read_text()
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x", "genes": ["g2"]}}}), 2),
            "factor 1", "['g2']", "not in its evidence_genes")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x"}}}, build="b9"), 2), "build 'b9'")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x"}}}, rnd=1), 2), "round 1")
    refuses(lambda: M.merge(store, p0, _prop({"region_tree": {"0": {"label": "x"}}}), 2), "region_tree",
            "no packet")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"9": {"label": "x"}}}), 2), "factor 9", "no packet")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x", "why": "y"}}}), 2), "fields")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": " "}}}), 2), "empty")
    refuses(lambda: M.merge(store, p0, _prop({}), 2), "no proposal")
    with pytest.raises(Exception, match="pass"):
        M.merge(store, p0, _prop({"factor": {"1": {"label": "x"}}}), 1)              # pass does not increase
    for conf in ("approved", "stale", "combined", "anatomy_gate:contradicted"):
        refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x", "genes": ["g0"],
                                                                   "confidence": conf}}}), 2),
                f"confidence {conf!r} is reserved")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x", "genes": ["g0"],
                                                               "note": "y | term: term_b"}}}), 2), "'|' in ['note']")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x", "genes": ["g0"], "term": "a|b",
                                                               "sources": ["s | term: term_b"]}}}), 2),
            "['term', 'sources']")
    refuses(lambda: M.merge(store, p0, _prop({"factor": {"1": {"label": "x", "genes": ["g0"]}}}), 2,
                            approved={"1"}), "approved by the user")
    assert store.read_text() == before, "a refused merge wrote the store"
    stale = dict(p0, build="old")
    refuses(lambda: M.merge(store, stale, dict(_prop({"factor": {"1": {"label": "x"}}}), build="old"), 2),
            "write the packets again")
    # round 1: a region name citing a gene of its listed factor; a rename keeps prev and history
    M.register_partitions(store, L.load(store), [part])
    p1, _ = M.build_packets(L.load(store), TABLES, ref, GENES, 1, TOP, parts=[part])
    r1 = _prop({"region_tree": {"0": {"label": "region zero", "genes": ["g41", "g2"]}},
                "factor": {"0": {"label": "tissue a program, revised", "genes": ["g1"]}},
                "domain": {"2": {"label": "domain two", "genes": ["g12"], "term": "term_d"}}}, rnd=1)
    M.merge(store, p1, r1, 2)
    lab = L.load(store)["labels"]
    assert lab["region_tree"]["0"]["label"] == "region zero" and lab["region_tree"]["0"]["confidence"] == "proposed"
    assert lab["domain"]["2"]["label"] == "domain two" and "term: term_d" in lab["domain"]["2"]["evidence"]
    f0 = lab["factor"]["0"]
    assert f0["prev"] == "tissue a program" and [h["pass"] for h in f0["history"]] == [1, 2], f0
    M.merge(store, p1, _prop({"factor": {"0": {"label": "another reading", "genes": ["g0"]}}}, rnd=1), 3,
            independent=True)
    f0 = L.load(store)["labels"]["factor"]["0"]
    assert f0["label"] == "tissue a program, revised" and f0["checks"][0]["label"] == "another reading"
    # an independent check on an approved factor is allowed: it goes to checks, the label stays
    M.merge(store, p1, _prop({"factor": {"0": {"label": "a third reading", "genes": ["g0"]}}}, rnd=1), 4,
            independent=True, approved={"0"})
    f0 = L.load(store)["labels"]["factor"]["0"]
    assert f0["label"] == "tissue a program, revised" and f0["checks"][-1]["label"] == "a third reading"
    # packets of another partition of the layer than the store holds refuse
    moved = json.loads(json.dumps(p1))
    moved["partitions"]["tree"]["key"] = "another-key"
    before = store.read_text()
    refuses(lambda: M.merge(store, moved, _prop({"factor": {"0": {"label": "x", "genes": ["g0"]}}}, rnd=1), 5),
            "the regions changed", "write the packets again")
    assert store.read_text() == before
    # a partition whose labelled ids are gone refuses before anything is written
    doc = json.loads((tmp_path / "tree.geojson").read_text())
    doc["features"] = doc["features"][1:]
    gone = M.read_partition(_write(tmp_path / "gone.geojson", json.dumps(doc)), "tree")
    before = store.read_text()
    refuses(lambda: M.register_partitions(store, L.load(store), [gone]), "labelled ids ['0']")
    assert store.read_text() == before


def test_gene_tables():
    genes = model_genes(12)
    mat = pd.DataFrame(np.full((12, 3), 1.0), index=pd.Index(genes, name="gene"), columns=[0, 1, 2])
    for i in range(12):
        mat.iloc[i, i % 3] += 50 + i
    de = pd.DataFrame({"gene": ["G003", "G000", "G006"], "factor": [0, 0, 0], "Chi2": [5.0, 9.0, 1.0],
                       "FoldChange": [3.0, 2.0, 0.5]})
    t, src = M.gene_tables(mat, de, 2)
    assert [g for g, _ in t["0"]["top"]] == ["G009", "G006"] and [g for g, _ in t["0"]["specific"]] == ["G000", "G003"]
    assert t["1"]["specific"] == [] and src.startswith("published DE")
    t2, src2 = M.gene_tables(mat, None, 3)
    assert src2.startswith("computed") and all(len(v["top"]) == 3 for v in t2.values())
    assert set(g for g, _ in t2["2"]["specific"]) <= {g for i, g in enumerate(genes) if i % 3 == 2}
    with pytest.raises(M.MarkerRefError):
        M.gene_tables(mat, de, 0)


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
    ref = _write(tmp_path / "ref.tsv", HEAD + "\n".join([
        "term_x\t\t\tG000;G006;G012;G018\t\t\t\t\t\t",          # factor 0's marker block
        "term_y\t\t\tG001;G007;G013\tG000\t\t\t\t\t",            # factor 1's
        "term_off\t\t\tZZ1\t\t\t\t\t\t"]) + "\n")
    return tmp_path, folder, rb, ref


def test_cli_markers_ref_check(toy, run_json):
    tmp, folder, rb, ref = toy
    code, js = run_json("annotate", "markers-ref", "check", str(ref), "-d", str(folder), "-m", "t12-f6")
    assert code == 0, js
    r = js["result"]
    assert r["terms"] == 3 and r["universe"] == 48 and r["untestable"] == ["term_off"] and r["positive_off_panel"] == 1
    code, js = run_json("annotate", "markers-ref", "check", str(ref))
    assert code == 0 and "universe" not in js["result"]
    bad = _write(tmp / "bad.tsv", HEAD + "term_z\t\t\t\t\t\t\t\t\t\n")
    code, js = run_json("annotate", "markers-ref", "check", str(bad))
    assert code == 4 and "no positive marker" in js["message"]


def test_cli_packets_and_merge(toy, run_json):
    tmp, folder, rb, ref = toy
    sp = rb / "names" / "toy.t12-f6.labels.json"
    out0 = tmp / "res" / "packets_r0.json"
    code, js = run_json("annotate", "packets", str(sp), "--ref", str(ref), "--round", "0", "--top", "2",
                        "-o", str(out0))
    assert code == 0, js
    pk = json.loads(out0.read_text())
    assert set(pk["items"]) == {"factor"} and len(pk["items"]["factor"]) == 6 and pk["settings"]["top"] == 2
    assert all(len(it["hits"]) <= 2 for it in pk["items"]["factor"].values())
    assert pk["items"]["factor"]["0"]["hits"][0]["term"] == "term_x"
    assert js["result"]["untestable"] == ["term_off"]
    gates = {g["key"]: g for g in js["result"]["gates"]}
    assert gates["top_terms"]["origin"] == "flag" and gates["gene_count"]["class"] == "INHERITED"
    assert (tmp / "res" / "packets_r0.provenance.json").is_file()
    st = L.load(sp)
    assert st["build"] == pk["build"] and L.valid_ids(st)["factor"] == {str(k) for k in range(6)}
    ev0 = pk["items"]["factor"]["0"]["evidence_genes"]
    props = tmp / "props.json"
    props.write_text(json.dumps({"name": pk["name"], "build": pk["build"], "round": 0, "packets": "res/packets_r0.json",
                                 "proposals": {"factor": {"0": {"label": "term x cells", "genes": ev0[:2],
                                                                "term": "term_x"},
                                                          "1": {"label": "unknown"}}}}))
    code, js = run_json("annotate", "packets", "merge", str(sp), "--proposals", str(props), "--pass", "1",
                        "--by", "agent A")
    assert code == 0, js
    assert js["result"]["provisional"] == {"factor": ["1"]} and js["result"]["coverage"]["factor"] == "2 / 6"
    assert L.current(L.load(sp)) == {"0": "term x cells", "1": "unknown"}
    # a factor the user approved in the Names table refuses
    N.write_table(pd.DataFrame([{"K": 0, "name": "term x cells", "status": "approved"}]),
                  rb / "names" / "toy.t12-f6.tsv")
    props.write_text(json.dumps({"name": pk["name"], "build": pk["build"], "round": 0,
                                 "proposals": {"factor": {"0": {"label": "other", "genes": ev0[:1]}}}}))
    before = sp.read_text()
    code, js = run_json("annotate", "packets", "merge", str(sp), "--proposals", str(props), "--packets", str(out0),
                        "--pass", "2")
    assert code == 4 and "approved by the user" in js["message"] and sp.read_text() == before
    # an independent check on the approved factor is recorded under checks; its label stays
    code, js = run_json("annotate", "packets", "merge", str(sp), "--proposals", str(props), "--packets", str(out0),
                        "--pass", "2", "--independent")
    assert code == 0, js
    f0 = L.load(sp)["labels"]["factor"]["0"]
    assert f0["label"] == "term x cells" and f0["checks"][-1]["label"] == "other", f0
    code, js = run_json("annotate", "packets", "merge", str(sp), "--proposals", str(props), "--pass", "3",
                        "--round", "1")
    assert code == 2
    # round 0 refuses --regions / --verdicts before reading them (the files do not exist)
    for extra in (["--regions", str(tmp / "missing.geojson")], ["--verdicts", str(tmp / "missing.tsv")]):
        code, js = run_json("annotate", "packets", str(sp), "--ref", str(ref), "--round", "0", *extra,
                            "-o", str(tmp / "res" / "never.json"))
        assert code == 4 and "round 0 names labels from genes only" in js["message"], js
    # round 1 with a partition: regions and domains enter the store's ids
    feats = [{"type": "Feature", "geometry": _box(0, 50), "properties": {
        "title": "DOM.C01", "level": "class", "class_token": "C01", "member_domains": "D001", "n_hex": 10}},
        {"type": "Feature", "geometry": _box(0, 50), "properties": {
            "title": "DOM.C01/D001", "level": "domain", "domain_id": 1, "class_token": "C01", "n_hex": 10,
            "top_factors": "1:Program1:0.6|0:0.3"}}]
    part = _write(tmp / "kid.geojson", json.dumps({"type": "FeatureCollection", "features": feats}))
    out1 = tmp / "res" / "packets_r1.json"
    code, js = run_json("annotate", "packets", str(sp), "--ref", str(ref), "--round", "1", "--regions",
                        f"dom={part}", "-o", str(out1))
    assert code == 0, js
    pk1 = json.loads(out1.read_text())
    assert set(pk1["items"]) == {"factor", "region_dom", "domain"}
    assert pk1["items"]["region_dom"]["C01"]["comp"][0][0] == 1 and pk1["items"]["domain"]["1"]["factor"] == 1
    assert pk1["items"]["factor"]["0"]["label"]["label"] == "term x cells"
    st = L.load(sp)
    assert L.valid_ids(st)["region_dom"] == {"C01"} and L.valid_ids(st)["domain"] == {"1"}
    assert st["partitions"]["dom"] == L.partition_key(part)
