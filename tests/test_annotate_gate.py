"""cartoagent.annotate.gate and `annotate gate check | run`, offline, on synthetic Labels stores.

Ported from carto-ops tests/test_anatomy_gate.py (test_anatomy, test_gate, test_cli; test_no_profile dropped: the
persist value is a stated default here). Synthetic term names (term_*), genes (g<i>), a partition GeoJSON of boxes
on two Tissue sections and a Labels store made here:

  - anatomy: a TSV and the same file as JSON load to the same sections, structures resolved through synonyms; one
    file with every error refuses naming each of them; a section holding a region without a row and a row for an
    unknown section refuse; a sections file may name a section that holds no region; one-section mode
  - verdict: a child of an absent term is contradicted -> "unknown" (prev and history kept) with an independent
    check `anatomy_gate:contradicted`; a present term passes as not contradicted; a declared `term:` is used when the
    label is free text; not identified is no evidence; not in field warns and never fails; a region over two
    sections absent in one only passes with a warning; a stage outside the term's window warns; "unknown" is
    skipped; a label naming no term is unresolved and gets no check; a domain label is judged over its own sections
    with no adjacency; factor labels are not gated
  - adjacency (polygons within --touch-um that share a section): touching an expected neighbour passes; an expected
    neighbour carried only by regions it does not touch warns; no carrier is untestable; reference adjacency reads
    both ways; an adjacent name the reference does not know refuses, only with the adjacency check on
  - persistent: one RECOMMEND line at two passes; a region re-proposed as a sibling term that fails again gets its
    own region line
  - dry run and refusals write no label; a changed partition refuses; two dry runs write identical reports; the CLI
"""

import json

import pytest

from cartoagent import labels as L
from cartoagent.annotate import gate as G, markerref as M

CAT_HEAD = "term\tparent\tsynonyms\tpositive\tnegative\tstage_min\tstage_max\tlocation\tadjacent\tsources\n"
ANAT_HEAD = "section\tplane\tstage\tpresent\tabsent\tnot_in_field\tnot_identified\tadjacent\trois\tnote\n"
# region -> (section, x columns); each column is a 1 µm wide box, y 0..3: columns 1 apart touch, 3 apart do not
REGIONS = {0: (0, (0, 1)), 1: (0, (2, 3)), 2: (0, (4, 5)), 4: (0, (8, 9)), 3: (0, (12, 13)), 6: (0, (16, 17)),
           7: (1, (110, 111)), 8: (1, (114, 115)), 5: (1, (104, 105))}
SEC1_R3 = (100, 103)                                    # region 3 also covers these columns of section 1
TOUCH = 0.5


def refuses(fn, *want):
    with pytest.raises(G.GateError) as e:
        fn()
    for w in want:
        assert w in str(e.value), (w, str(e.value))
    return str(e.value)


def _write(p, txt):
    p.write_text(txt)
    return p


def reference_tsv(d):
    rows = ["term_a\t\t\tg0\t\t\t\t\t\t",
            "term_a1\tterm_a\tterm_a_one\tg1\t\t\t\t\t\t",
            "term_a2\tterm_a\t\tg7\t\t\t\t\t\t",
            "term_b\t\t\tg2\t\t\t\t\t\t",
            "term_c\t\t\tg3\t\t\t\t\t\t",
            "term_d\t\t\tg4\t\t\t\t\tterm_b\t",
            "term_e\t\t\tg5\t\t2\t4\t\tterm_b\t",
            "term_f\t\t\tg6\t\t\t\t\t\t"]
    return _write(d / "ref.tsv", CAT_HEAD + "\n".join(rows) + "\n")


def anatomy_tsv(d, rows=None, name="anat.tsv"):
    rows = rows or ["0\ttransverse\t3\tterm_b\tterm_a\tterm_c\tterm_e\tterm_b|term_d\troi_0.geojson\tsynthetic",
                    "1\ttransverse\t6\tterm_a\t\t\t\tterm_a|term_f\t\t"]
    return _write(d / name, ANAT_HEAD + "\n".join(rows) + "\n")


def _box(c0, c1):
    return [[[c0 - 0.5, -0.5], [c1 + 0.5, -0.5], [c1 + 0.5, 2.5], [c0 - 0.5, 2.5], [c0 - 0.5, -0.5]]]


def partition(d, name="tree.geojson", sections=True, shift=0.0):
    """A two-level partition: 9 regions (class features) on two sections, 2 domains (one per section)."""
    feats = []
    for r, (s, cols) in sorted(REGIONS.items()):
        polys = [_box(cols[0] + shift, cols[-1] + shift)]
        secs = [str(s)]
        if r == 3:
            polys.append(_box(*SEC1_R3))
            secs.append("1")
        props = {"title": f"DOM.{r}", "level": "class", "class_token": str(r), "n_hex": 6}
        if sections:
            props["sections"] = ",".join(secs)
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "MultiPolygon", "coordinates": polys}})
    for i, (s, cols) in enumerate(((0, (0, 1)), (1, (110, 111)))):
        props = {"title": f"DOM.x/D{i:03d}", "level": "domain", "domain_id": i, "top_factors": "0:0.5"}
        if sections:
            props["sections"] = str(s)
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "Polygon", "coordinates": _box(*cols)}})
    return _write(d / name, json.dumps({"type": "FeatureCollection", "features": feats}))


def sections_geojson(d, ids=("0", "1", "2"), name="sections.geojson"):
    spans = {"0": (-1, 20), "1": (99, 120), "2": (199, 210)}
    feats = [{"type": "Feature", "properties": {"title": f"S{s}", "section": s},
              "geometry": {"type": "Polygon", "coordinates": _box(*spans[s])}} for s in ids]
    return _write(d / name, json.dumps({"type": "FeatureCollection", "features": feats}))


def make_store(d, part_path):
    sp = d / "names" / "syn.t1-f2.labels.json"
    st = L.init(sp, "b0001", {"factor": ["0", "1"]}, name="syn")
    M.register_partitions(sp, st, [M.read_partition(part_path, "tree")])
    return sp


def label_round(sp, labels, pass_no):
    L.merge(sp, labels, pass_no)


@pytest.fixture
def ref(tmp_path):
    return M.load_reference(str(reference_tsv(tmp_path)))


# ---------------------------------------------------------------- anatomy

def test_anatomy(tmp_path, ref):
    a = G.load_anatomy(anatomy_tsv(tmp_path), ref)
    s0, s1 = a["sections"]["0"], a["sections"]["1"]
    assert list(a["sections"]) == ["0", "1"] and s0["stage"] == 3.0 and s0["plane"] == "transverse"
    assert s0["present"] == ["term_b"] and s0["absent"] == ["term_a"] and s0["not_in_field"] == ["term_c"]
    assert s0["not_identified"] == ["term_e"] and s0["adjacent"] == [["term_b", "term_d"]]
    assert s0["rois"] == ["roi_0.geojson"]
    assert s1["present"] == ["term_a"] and s1["adjacent"] == [["term_a", "term_f"]] and s1["absent"] == []
    js = {"sections": [dict(section=0, plane="transverse", stage=3, present=["TERM_B"], absent=["term_a"],
                            not_in_field=["term_c"], not_identified=["term_e"], adjacent=[["term_b", "term_d"]],
                            rois=["roi_0.geojson"], note="synthetic"),
                       dict(section="1", plane="transverse", stage=6, present=["term_a"],
                            adjacent=["term_a|term_f"])]}
    aj = G.load_anatomy(_write(tmp_path / "anat.json", json.dumps(js)), ref)
    assert aj["sections"] == a["sections"], "JSON and TSV anatomy files differ"
    syn = G.load_anatomy(anatomy_tsv(tmp_path, ["S01\t\t\t\tterm_a_one\t\t\t\t\t"], "syn.tsv"), ref)
    assert syn["sections"]["S01"]["absent"] == ["term_a1"]                # a synonym resolves; text section ids
    bad = ANAT_HEAD.rstrip("\n") + "\textra\n" + "\n".join([
        "0\t\t\t\t\t\t\t\t\t\t",
        "\tcoronal\t\t\t\t\t\t\t\t\t",                                    # no section id
        "1.5\t\t\t\t\t\t\t\t\t\t",                                        # fine as a text id
        "0\t\t\t\t\t\t\t\t\t\t",                                          # a section twice
        "2\t\tearly\t\t\t\t\t\t\t\t",                                     # stage not a number
        "3\t\t\tterm_zz\t\t\t\t\t\t\t",                                   # not a reference term
        "4\t\t\tterm_b\tterm_b\t\t\t\t\t\t",                              # present and absent
        "5\t\t\tterm_a_one\tterm_a\t\t\t\t\t\t",                          # child present, parent absent
        "6\t\t\t\t\t\t\tterm_b\t\t\t",                                    # adjacency not a pair
        "7\t\t\t\t\t\t\tterm_b|TERM_B\t\t\t"])                            # a pair naming one term
    refuses(lambda: G.load_anatomy(_write(tmp_path / "bad.tsv", bad + "\n"), ref), "unknown field", "'extra'",
            "section '' is not a section id", "(section 0): listed twice", "'early' is not a number",
            "'term_zz' is not a Marker reference term", "'term_b' is both present and absent",
            "'term_a' is absent but its child 'term_a1' is present", "['term_b'] are not pairs", "names one term")
    refuses(lambda: G.load_anatomy(_write(tmp_path / "b.json", json.dumps({"sections": "x"})), ref),
            "JSON Anatomy reference")
    refuses(lambda: G.load_anatomy(_write(tmp_path / "b.tsv", ANAT_HEAD), ref), "no section")


def test_sections(tmp_path, ref):
    part = M.read_partition(partition(tmp_path), "tree")
    anat = G.load_anatomy(anatomy_tsv(tmp_path), ref)
    secmap, known, mode = G.assign_sections([part], anat)
    assert mode == "partition" and secmap[("region_tree", "3")] == ["0", "1"] and known == {"0", "1"}
    only0 = G.load_anatomy(anatomy_tsv(tmp_path, ["0\t\t\t\t\t\t\t\t\t"], "only0.tsv"), ref)
    refuses(lambda: G.check_sections(only0, {"0", "1"}, known), "sections ['1'] hold regions but have no anatomy row")
    extra = G.load_anatomy(anatomy_tsv(tmp_path, ["0\t\t\t\t\t\t\t\t\t", "1\t\t\t\t\t\t\t\t\t",
                                                  "7\t\t\t\t\t\t\t\t\t"], "extra.tsv"), ref)
    refuses(lambda: G.check_sections(extra, {"0", "1"}, known), "anatomy sections ['7'] are not sections")
    # a sections file: sections by overlap; a section with no region may have a row
    bare = M.read_partition(partition(tmp_path, "bare.geojson", sections=False), "tree")
    with2 = G.load_anatomy(anatomy_tsv(tmp_path, ["0\t\t\t\t\t\t\t\t\t", "1\t\t\t\t\t\t\t\t\t",
                                                  "2\t\t\t\t\t\t\t\t\t"], "with2.tsv"), ref)
    sm, kn, mode = G.assign_sections([bare], with2, sections_geojson(tmp_path))
    assert mode == "sections file" and sm[("region_tree", "3")] == ["0", "1"] and sm[("domain", "1")] == ["1"]
    G.check_sections(with2, {s for v in sm.values() for s in v}, kn)
    refuses(lambda: G.assign_sections([bare], with2, sections_geojson(tmp_path, ("0",), "s0.geojson")),
            "overlap no Tissue section")
    # no section ids anywhere: the Sample is one section, and the anatomy has one row
    one = G.load_anatomy(anatomy_tsv(tmp_path, ["S01\t\t\t\t\t\t\t\t\t"], "one.tsv"), ref)
    sm, kn, mode = G.assign_sections([bare], one)
    assert mode == "one section" and set(map(tuple, sm.values())) == {("S01",)} and kn == {"S01"}
    refuses(lambda: G.assign_sections([bare], anat), "the Sample is one section")
    doc = json.loads((tmp_path / "tree.geojson").read_text())
    doc["features"][0]["properties"].pop("sections")
    mixed = M.read_partition(_write(tmp_path / "mixed.geojson", json.dumps(doc)), "tree")
    refuses(lambda: G.assign_sections([mixed], anat), "carry no sections property")


# ---------------------------------------------------------------- the gate

def test_gate(tmp_path, ref):
    anat_path = anatomy_tsv(tmp_path)
    part_path = partition(tmp_path)
    part = M.read_partition(part_path, "tree")
    sp = make_store(tmp_path, part_path)
    label_round(sp, {"region_tree": {"0": "term_a1", "1": "term_b",
                                     "2": {"label": "region two", "evidence": "genes: g4 | term: term_d | round 1"},
                                     "3": "TERM_A", "4": "term_e", "5": "term_e", "6": "term_c", "7": "unknown",
                                     "8": "free text label"},
                     "factor": {"0": "term_a"}, "domain": {"0": "term_a", "1": "term_a"}}, 1)
    before = sp.read_text()
    out = tmp_path / "gate_dry.json"
    rep = G.run(sp, anat_path, ref, 2, parts=[part], out=out, adjacency=True, touch_um=TOUCH, dry_run=True)
    assert sp.read_text() == before, "a dry run wrote the store"
    first = out.read_text()
    G.run(sp, anat_path, ref, 2, parts=[part], out=out, adjacency=True, touch_um=TOUCH, dry_run=True)
    assert out.read_text() == first, "the report is not deterministic"
    by = {it["id"]: it for it in rep["items"] if it["kind"] == "region_tree"}
    dom = {it["id"]: it for it in rep["items"] if it["kind"] == "domain"}
    assert rep["counts"]["contradicted"] == 2 and rep["counts"]["not_contradicted"] == 7
    assert rep["counts"]["unresolved"] == 1 and rep["counts"]["skipped"] == {"unknown": 1, "not gated": 1}
    assert dom["0"]["status"] == "contradicted" and dom["0"]["sections"] == ["0"]
    assert dom["1"]["status"] == "not_contradicted" and "adjacency" not in dom["1"]
    assert "7" not in by and by["8"]["status"] == "unresolved" and by["8"]["term"] is None
    r0 = by["0"]
    assert r0["status"] == "contradicted" and r0["contradicted"] == [["0", "term_a"]] and r0["term_from"] == "label"
    assert by["1"]["status"] == "not_contradicted" and by["1"]["present"] == ["0"]
    assert by["1"]["reason"].startswith("listed present")
    r2 = by["2"]
    assert r2["term"] == "term_d" and r2["term_from"] == "declared term" and r2["status"] == "not_contradicted"
    r3 = by["3"]                                                           # absent in section 0, present in 1
    assert r3["term"] == "term_a" and r3["status"] == "not_contradicted" and r3["sections"] == ["0", "1"]
    assert any("absent in section(s) ['0'] only" in w for w in r3["warnings"]), r3["warnings"]
    r4 = by["4"]                                                           # not identified: no evidence
    assert r4["status"] == "not_contradicted" and r4["reason"] == "not described in its section(s)"
    assert r4["warnings"] == ["adjacency: touches no region carrying ['term_b'] (carriers ['1'])"], r4["warnings"]
    assert any("stage 6 outside 'term_e'" in w for w in by["5"]["warnings"]), by["5"]["warnings"]
    r6 = by["6"]
    assert r6["status"] == "not_contradicted" and r6["not_in_field"] == [["0", "term_c"]]
    assert r6["warnings"] == ["not in field in section(s) 0 (term_c)"]
    adj = {i: by[i]["adjacency"]["verdict"] for i in by if "adjacency" in by[i]}
    assert adj == {"1": "touches", "2": "touches", "3": "untestable", "4": "no expected neighbour touches",
                   "5": "no expected neighbour touches"}, adj
    assert by["1"]["adjacency"]["expected"] == ["term_d", "term_e"] and by["2"]["adjacency"]["expected"] == ["term_b"]
    odd = dict(ref, terms=[dict(t, adjacent=["term_zz"]) if t["term"] == "term_f" else t for t in ref["terms"]])
    refuses(lambda: G.run(sp, anat_path, odd, 2, parts=[part], adjacency=True, touch_um=TOUCH, dry_run=True),
            "'term_f' lists adjacent 'term_zz'")
    G.run(sp, anat_path, odd, 2, parts=[part], dry_run=True)              # read only with the adjacency check
    refuses(lambda: G.run(sp, anat_path, ref, 2, parts=[part], adjacency=True, dry_run=True), "touch distance")
    assert rep["recommendations"] == [] and rep["dry_run"] is True
    # the real pass: contradicted -> unknown, checks recorded
    rep = G.run(sp, anat_path, ref, 2, parts=[part])
    lab = L.load(sp)["labels"]["region_tree"]
    e0 = lab["0"]
    assert e0["label"] == "unknown" and e0["prev"] == "term_a1" and e0["pass"] == 2
    assert e0["confidence"] == "anatomy_gate"
    assert [h["label"] for h in e0["history"]] == ["term_a1", "unknown"]
    assert [{k: c[k] for k in ("pass", "label", "confidence", "evidence")} for c in e0["checks"]] == [
        {"pass": 2, "label": "term_a1", "confidence": "anatomy_gate:contradicted",
         "evidence": f"term=term_a1 | sections=0 | absent in section(s) 0 (term_a) | anatomy "
                     f"{rep['anatomy']['sha256'][:12]}"}]
    assert lab["1"]["label"] == "term_b" and lab["1"]["checks"][0]["confidence"] == "anatomy_gate:not_contradicted"
    assert lab["3"]["label"] == "TERM_A" and "checks" not in lab["8"] and "checks" not in lab["7"]
    assert L.load(sp)["labels"]["factor"]["0"]["label"] == "term_a"     # factor labels are not gated
    D = L.load(sp)["labels"]["domain"]
    assert D["0"]["label"] == "unknown" and D["0"]["prev"] == "term_a" and D["1"]["label"] == "term_a"
    # persistent: re-proposed through a synonym and contradicted again
    label_round(sp, {"region_tree": {"0": "term_a_one"}}, 3)
    rep = G.run(sp, anat_path, ref, 4, parts=[part])
    rec = rep["recommendations"]
    assert len(rec) == 1 and "term 'term_a1'" in rec[0] and "in 2 passes [2, 4]" in rec[0]
    assert "nothing was changed" in rec[0]
    assert rep["persistent"] == [{"by": "term", "term": "term_a1", "passes": [2, 4], "items": ["region_tree:0"]}]
    assert G.run(sp, anat_path, ref, 5, parts=[part], persist=3)["recommendations"] == []
    # re-proposed as a sibling (term_a2: its parent term_a is still absent): the region gets its own line
    label_round(sp, {"region_tree": {"0": "term_a2"}}, 6)
    rep = G.run(sp, anat_path, ref, 7, parts=[part])
    rec = rep["recommendations"]
    assert rep["persistent"][1] == {"by": "region", "item": "region_tree:0", "terms": ["term_a1", "term_a2"],
                                    "passes": [2, 4, 7]} and len(rep["persistent"]) == 2, rep["persistent"]
    assert len(rec) == 2 and "region region_tree:0" in rec[1] and "under terms ['term_a1', 'term_a2']" in rec[1]
    # refusals write nothing
    before = sp.read_text()
    refuses(lambda: G.run(sp, anat_path, ref, 0, parts=[part]), "pass")
    refuses(lambda: G.run(sp, anat_path, ref, 9, parts=[part], persist=0), "persist")
    refuses(lambda: G.run(sp, anat_path, ref, 7, parts=[part]), "does not increase")
    refuses(lambda: G.run(sp, anat_path, ref, 9, parts=[]), "but no partition")
    doms_only = M.read_partition(part_path, "other")
    refuses(lambda: G.run(sp, anat_path, ref, 9, parts=[doms_only]), "no partition of layer 'tree'")
    st = json.loads(before)
    st["labels"]["region_tree"]["1"]["checks"].append({"pass": 9, "label": "x",
                                                       "confidence": "anatomy_gate:contradicted",
                                                       "evidence": "hand edit"})
    sp.write_text(json.dumps(st))
    refuses(lambda: G.run(sp, anat_path, ref, 9, parts=[part]), "'hand edit'", "expected 'term=<T>")
    sp.write_text(before)
    moved = M.read_partition(partition(tmp_path, "moved.geojson", shift=0.25), "tree")
    with pytest.raises(M.MarkerRefError, match="the regions changed"):
        G.run(sp, anat_path, ref, 9, parts=[moved], out=tmp_path / "never.json")
    assert not (tmp_path / "never.json").exists() and sp.read_text() == before


def test_cli(tmp_path, ref, run_json):
    anat_path = anatomy_tsv(tmp_path)
    ref_path = tmp_path / "ref.tsv"
    part_path = partition(tmp_path)
    sp = make_store(tmp_path, part_path)
    label_round(sp, {"region_tree": {"0": "term_a1", "1": "term_b", "4": "term_e"}}, 1)
    code, js = run_json("annotate", "gate", "check", "--anatomy", str(anat_path), "--ref", str(ref_path), str(sp),
                        "--regions", f"tree={part_path}")
    assert code == 0, js
    r = js["result"]
    assert r["sections"] == 2 and r["absent"] == 1 and r["not_in_field"] == 1 and r["adjacency_pairs"] == 2
    assert r["section_mode"] == "partition"
    out = tmp_path / "res" / "cli_gate.json"
    code, js = run_json("annotate", "gate", "run", str(sp), "--anatomy", str(anat_path), "--ref", str(ref_path),
                        "--regions", f"tree={part_path}", "--pass", "7", "-o", str(out), "--adjacency",
                        "--touch-um", str(TOUCH), "--dry-run")
    assert code == 0, js
    rep = json.loads(out.read_text())
    assert rep["pass_no"] == 7 and rep["settings"] == {"persist": 2, "adjacency": True, "touch_um": TOUCH}
    assert rep["dry_run"] is True and (tmp_path / "res" / "cli_gate.provenance.json").is_file()
    gates = {g["key"]: g for g in js["result"]["gates"]}
    assert gates["persist_passes"]["class"] == "INHERITED" and gates["touch_um"]["origin"] == "flag"
    assert js["result"]["counts"]["contradicted"] == 1
    code, js = run_json("annotate", "gate", "run", str(sp), "--anatomy", str(anat_path), "--ref", str(ref_path),
                        "--regions", f"tree={part_path}", "--pass", "7", "--adjacency", "--dry-run")
    assert code == 4 and "gate.touch_um" in js["message"]
    code, js = run_json("annotate", "gate", "run", str(sp), "--anatomy", str(anat_path), "--ref", str(ref_path),
                        "--regions", f"tree={part_path}", "--pass", "2", "--by", "tester")
    assert code == 0 and L.current(L.load(sp), "region_tree")["0"] == "unknown"
    assert L.load(sp)["passes"][-1]["by"] == "tester"
