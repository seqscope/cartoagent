"""`cartoagent annotate view build | serve` and cartoagent.annotate.view.

Offline: the evidence is built from a synthetic matrix with cartloader's functions (as tests/test_annotate_verify.py
does), the verify pass runs in agent mode with written review answers, and the Labels store is a synthetic store.
Ported: test_tsv_strict_and_lenient from carto-ops tests/test_factor_review_site.py, and the factor parts of
test_page from carto-ops tests/test_annotview.py (one inline script, no external URL, guarded localStorage, node
--check, the esc / parseHash harness).
"""

import argparse
import base64
import http.client
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import labels as L, tools
from cartoagent.annotate import scheme as S, verify as V, view as VW
from cartoagent.annotate import evidence as E
from cartoagent.errors import UserFixableError

GENES = [f"G{i:02d}" for i in range(60)] + ["CD8A", "MS4A1"]
ISSUE = 'territory <b>contradicts</b> the markers & "the name" is wrong'
BUILD = "0123456789abcdef"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


# ---------------------------------------------------------------- fixtures: evidence, annotations, verify, store

def _evi(d, k=8):
    rng = np.random.default_rng(0)
    m = rng.gamma(0.6, 3.0, size=(len(GENES), k))
    for f in range(k):
        m[f * 7:(f * 7) + 7, f] += rng.uniform(80, 600, size=7)
    m = pd.DataFrame(np.round(m, 3), index=pd.Index(GENES, name="Feature"), columns=[str(c) for c in range(k)])
    model = d / "x-model.tsv"
    m.reset_index().to_csv(model, sep="\t", index=False)
    de = S.compute_de(m)
    de["log10pval"] = -np.log10(de["pval"].clip(lower=1e-300))
    dep = d / "x-bulk-de.tsv"
    de.to_csv(dep, sep="\t", index=False)
    mb = S.build_profiles(S.read_gene_by_factor(model), S.read_de(dep), tissue="kidney")
    usable = [p for p in mb.profiles if len(p["marker_genes"]) >= 5]
    ctx = S.prompt_context(usable, [], mb.tissues, [], "human", "either", False)
    ext = {}
    for p in usable:
        f = int(p["factor"])
        terr = ",".join(f"{g}:{900 - 40 * i}" for i, g in enumerate(p["marker_genes"][:3] + ["G59"]))
        ext[p["factor"]] = {"vetting": {
            "mass": f"{1 + f}.00%", "territory": terr, "eff_genes": "40 of 62 genes",
            "xk_min": "0.81 (stable)" if f % 3 else "not measured",
            "neighbours": f"{(f + 1) % k} x2.1 (cited by 3), {(f + 2) % k} x1.4 (cited by 1)", "cited_by": "2 of 7"},
            "roi": {"cortex": "12% (x1.3)"}}
    return json.loads(json.dumps({
        "schema_version": E.SCHEMA_VERSION, "dataset": "toy", "dataset_id": "toy", "catalog": "/x/catalog.yaml",
        "sample": "s1", "samples": [], "layer": "t1-f8", "layer_kind": "decode", "model": "t1-f8",
        "model_id": "t1-f8", "family": "lda", "layer_description": E.layer_description(None, "lda"),
        "n_labels": len(mb.profiles), "organism": "human", "tissues": ["kidney"], "tissue_summary": "kidney",
        "mode": "either", "mode_source": "family default (lda)", "closed": False, "candidate_files": [],
        "candidates": [], "schema": ctx["schema"],
        "sources": {"model": str(model), "de": str(dep), "evidence_source": None, "samples": {}},
        "params": {"min_markers": 5, "batch_size": 0, "extensions": True}, "panel_genes": sorted(map(str, mb.genes)),
        "profiles": mb.profiles, "usable": [p["factor"] for p in usable], "ext": ext, "ext_keys": ["vetting", "roi"],
        "colors": {}, "batches": [{"name": "batch01", "factors": [p["factor"] for p in usable],
                                   "prompt": str(d / "x.prompt.md"), "annotations": str(d / "x.annotations.json")}],
        "prompt_source": dict(S.PROMPT_SOURCE)}, default=str))


def _ann(evi, f, label, kind="cell_type", conf="high"):
    p = next(p for p in evi["profiles"] if p["factor"] == f)
    genes = [] if kind == "unresolved" else p["marker_genes"][:3]
    return {"factor": f, "label": label, "alias": re.sub(r"\W", "", label.title()), "kind": kind,
            "compartment": "epithelial" if kind != "unresolved" else "other", "confidence": conf,
            "key_genes": genes, "alternatives": [], "rationale": f"rationale of {f}: genes " + ",".join(genes),
            "in_candidate_set": False}


# annotator's labels: 2 Unresolved, 4 low confidence, 5 and 6 share a name (collision), the rest plain
LABELS = {"2": (S.UNRESOLVED, "unresolved", "low"), "4": ("Podocyte", "cell_type", "low"),
          "5": ("Mesangial cell", "cell_type", "high"), "6": ("Mesangial cell", "cell_type", "high")}


def _review(a, upheld=True, verdict="RELIABLE-PROGRAM", unit="CELL-IDENTITY", **kw):
    r = {"factor": a["factor"], "upheld": upheld, "issue": "" if upheld else ISSUE, "verdict": verdict, "unit": unit,
         "corrected_label": a["label"], "corrected_alias": a["alias"], "corrected_second_best": "",
         "evidence": f"verifier evidence of {a['factor']}"}
    r.update(kw)
    return r


@pytest.fixture
def made(env):
    """OUT with evidence, annotations, verdicts (factor 3 corrected to NOISE), and a Labels store."""
    out = env / "res" / "x"
    out.parent.mkdir(parents=True)
    evi = _evi(out.parent)
    Path(f"{out}.evidence.json").write_text(json.dumps(evi))
    anns = [_ann(evi, f, *LABELS.get(f, (f"Type {f}", "cell_type", "high"))) for f in evi["usable"]]
    Path(f"{out}.annotations.json").write_text(json.dumps({"dataset_summary": "s", "annotations": anns}))
    V.emit(out, size=0)
    man = json.loads(Path(f"{out}.verify.manifest.json").read_text())
    by = {a["factor"]: a for a in anns}
    reviews = []
    for f in man["batches"]["batch01"]:
        a = by[f]
        if f == "3":
            reviews.append(_review(a, upheld=False, verdict="NOISE", unit="TECHNICAL", corrected_label="Noise 3",
                                   corrected_alias="Noise3"))
        elif f == "2":
            reviews.append(_review(a, verdict="NOISE", unit="TECHNICAL"))
        else:
            reviews.append(_review(a))
    Path(f"{out}.batch01.review.json").write_text(json.dumps({"reviews": reviews, "summary": "ok"}))
    V.apply_verification(out)
    store = env / "names" / "toy.t1-f8.labels.json"
    L.init(store, BUILD, {"factor": [str(i) for i in range(8)]}, name="toy.t1-f8")
    L.merge(store, {"factor": {"1": {"label": "Type 1", "confidence": "approved", "evidence": "by hand"}}}, 1,
            by="tester")
    return {"out": out, "store": store, "evi": evi, "view": env / "view"}


def _data(page):
    html = Path(page).read_text(encoding="utf-8")
    m = re.search(r'<script type="application/json" id="view-data">(.*?)</script>', html, re.S)
    assert m, "no data block"
    return json.loads(m.group(1)), html


# ---------------------------------------------------------------- the TSV reader (ported)

def test_tsv_strict_and_lenient(tmp_path):
    p = tmp_path / "t.tsv"
    p.write_text("a\tb\tc\n1\t2\t3\nshort\trow\n\n")
    with pytest.raises(UserFixableError) as e:
        VW.tsv(p)                                      # strict: a short row refuses with path:line
    assert ":3:" in str(e.value) and e.value.exit_code == 4
    rows = VW.tsv(p, strict=False)                     # lenient: padded to the header, blank line skipped
    assert len(rows) == 2 and rows[1] == {"a": "short", "b": "row", "c": ""}, rows


# ---------------------------------------------------------------- the priority tiers

def test_tier_of_rules():
    assert VW.tier_of({"upheld": "0"}) == (0, ["the verifier corrected the annotator"])
    assert VW.tier_of({"upheld": "1", "class_disagreement": "1", "annotator_class": "program",
                       "verifier_class": "cell_type"})[0] == 0
    assert VW.tier_of({"upheld": "1"}, shared=["5"]) == (0, ["name shared with K5"])
    assert VW.tier_of({"provenance": "inherited+audit-disagree", "alias": "X"})[0] == 0
    assert VW.tier_of({"upheld": "1", "proposed_label": "Unresolved (G1+ G2+)", "confidence": "low"})[0] == 1
    assert VW.tier_of({"annotator_class": "unresolved"})[0] == 1
    assert VW.tier_of({"provenance": "inherited", "alias": "", "label": ""})[0] == 1
    assert VW.tier_of({"upheld": "1", "confidence": "low"}) == (2, ["low confidence"])
    assert VW.tier_of({"upheld": "1", "confidence": "high"}) == (3, [])
    recs = [{"K": "1", "alias": "Mesangial", "label": "x"}, {"K": "2", "alias": "mesangial ", "label": "y"},
            {"K": "3", "alias": "", "label": "Unresolved (A+)"}, {"K": "4", "alias": "", "label": "Unresolved (A+)"}]
    assert VW.collisions(recs) == {"1": ["2"], "2": ["1"]}


def test_build_queue_order_and_verbatim_issue(made):
    res = VW.build(made["store"], made["view"], evidence=made["out"])
    assert res["labels"] == 8 and res["verified"] == 8
    data, html = _data(res["page"])
    order = [(f["K"], f["tier"]) for f in data["factors"]]
    tiers = [t for _, t in order]
    assert tiers == sorted(tiers), order                       # doubt first
    t0 = {k for k, t in order if t == 0}
    assert t0 == {"3", "5", "6"}, order                        # corrected, and the two sharing a name
    assert dict(order)["2"] == 1 and dict(order)["4"] == 2     # former Unresolved, then low confidence
    assert res["tiers"] == {0: 3, 1: 1, 2: 1, 3: 3}
    within = [f["K"] for f in data["factors"] if f["tier"] == 3]
    masses = [next(x for x in data["factors"] if x["K"] == k)["mass"] for k in within]
    assert masses == sorted(masses, reverse=True)              # heavier first within a tier
    f3 = next(f for f in data["factors"] if f["K"] == "3")
    assert f3["issue"] == ISSUE                                # the verifier issue, verbatim
    assert f3["verdict"] == "NOISE" and f3["label"] == "Noise 3" and f3["proposed_label"] == "Type 3"
    assert f3["proposal"]["rationale"].startswith("rationale of 3")
    assert "the verifier corrected the annotator" in f3["why"]
    assert "<b>contradicts" not in html and "\\u003cb\\u003econtradicts" in html   # cannot close the data block
    # gene tables: territory parsed, lift-only = markers outside the territory, neighbours as links
    e = f3["evidence"]
    assert e["territory"][0][0] == e["markers"][0]["gene"] and e["territory"][-1] == ["G59", "780"]
    assert [m["gene"] for m in e["markers"] if not m["lift_only"]] == [g for g, _ in e["territory"][:3]]
    assert any(m["lift_only"] for m in e["markers"])
    assert [n["k"] for n in e["neighbours"]] == ["4", "5"] and e["neighbours"][0]["cited"] == "3"
    assert e["other"] == {"roi": {"cortex": "12% (x1.3)"}}
    # the Labels store history reaches its card; name and build are the store's
    f1 = next(f for f in data["factors"] if f["K"] == "1")
    assert f1["store"]["label"] == "Type 1" and f1["store"]["history"][0]["by"] == "tester"
    assert data["name"] == "toy.t1-f8" and data["build"] == BUILD
    meta = json.loads((made["view"] / "view.json").read_text())
    assert meta["store"] == str(made["store"].resolve()) and meta["build"] == BUILD
    assert "names merge" in data["merge_command"] and "notes.json" in data["merge_command"]


def test_build_refusals_and_verdicts_only(made, tmp_path):
    with pytest.raises(UserFixableError):
        VW.build(made["store"], tmp_path / "v0")                                # neither evidence nor verdicts
    small = tmp_path / "small.labels.json"
    L.init(small, BUILD, {"factor": ["0", "1"]}, name="small")
    with pytest.raises(UserFixableError, match="not in the Labels store"):
        VW.build(small, tmp_path / "v1", evidence=made["out"])
    bad = tmp_path / "bad.verdicts.tsv"
    txt = Path(f"{made['out']}.verdicts.tsv").read_text().splitlines()
    bad.write_text("\n".join(txt[:2] + [txt[2].rsplit("\t", 1)[0]]) + "\n")
    with pytest.raises(UserFixableError, match=r":3: "):
        VW.build(made["store"], tmp_path / "v2", verdicts=bad)                  # strict: a shifted row refuses
    with pytest.raises(UserFixableError):
        VW.build(made["store"], tmp_path / "v3", verdicts=made["out"].parent / "x.verdicts.tsv",
                 cartoscope=["javascript:alert(1)"])
    res = VW.build(made["store"], tmp_path / "v4", verdicts=f"{made['out']}.verdicts.tsv",
                   cartoscope=["https://main.cartoscope.app/dataset?bookmark=abc", "3=https://x.example/b"])
    data, _ = _data(res["page"])
    f = {x["K"]: x for x in data["factors"]}
    assert f["3"]["evidence"] is None and f["3"]["issue"] == ISSUE
    assert f["3"]["cartoscope"] == "https://x.example/b" and f["0"]["cartoscope"].endswith("bookmark=abc")


def test_presence_by_sample(made, tmp_path):
    """Multi-sample evidence: per-Sample shares, found_in and genes within each Sample reach the card (context)."""
    p = Path(f"{made['out']}.evidence.json")
    evi = json.loads(p.read_text())
    evi["samples"] = [{"name": "s1", "tissue": "kidney"}, {"name": "s2", "tissue": "lung"}]
    prof = next(x for x in evi["profiles"] if x["factor"] == "3")
    prof["evidence"].update(distribution="specific", found_in_samples=["s1"], markers_by_sample={"s1": ["G21", "G22"]})
    evi["ext"]["3"]["samples"] = {"share_s1": 0.12, "share_s2": 0.0004, "scope": "unique", "scope_units": ["s1"]}
    p.write_text(json.dumps(evi))
    res = VW.build(made["store"], tmp_path / "vs", evidence=made["out"])
    data, html = _data(res["page"])
    f = {x["K"]: x for x in data["factors"]}
    s = f["3"]["evidence"]["samples"]
    assert s["scope"] == "unique" and s["distribution"] == "specific" and s["scope_units"] == ["s1"]
    assert s["rows"] == [{"sample": "s1", "tissue": "kidney", "share": 0.12, "found_in": True, "markers": ["G21", "G22"]},
                         {"sample": "s2", "tissue": "lung", "share": 0.0004, "found_in": False, "markers": []}]
    assert "samples" not in f["3"]["evidence"]["other"]
    assert [r["share"] for r in f["0"]["evidence"]["samples"]["rows"]] == [None, None]
    assert "unique = found in exactly one unit" in data["scope_text"]
    js = re.findall(r"<script>(.*?)</script>", html, re.S)[0]
    assert js.index("function samplesTable") < js.index("function sectionContext")


# ---------------------------------------------------------------- maps and probes

def _png(path, w=64, h=48, seed=0):
    from PIL import Image
    a = (np.random.default_rng(seed).random((h, w, 3)) * 255).astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(a).save(path)
    return path


def test_maps_embedded_as_webp_with_a_cap(made, tmp_path):
    md = tmp_path / "maps"
    _png(md / "toy.t1-f8.K3.overview.png")
    _png(md / "draw.factor0.png", seed=1)
    (md / "draw.factor0.caption.md").write_text("Factor 0 alone.\n\nSecond paragraph.\n")
    _png(md / "whole.png", seed=2)
    _png(md / "pair.png", seed=3)
    (md / "maps.tsv").write_text("file\tK\tcaption\npair.png\t5\tK5 and K6 side by side\nmissing.png\t1\t\n")
    res = VW.build(made["store"], tmp_path / "va", evidence=made["out"], maps=md)
    data, _ = _data(res["page"])
    f = {x["K"]: x for x in data["factors"]}
    im = data["images"]
    assert len(f["3"]["maps"]) == 1 and im[f["3"]["maps"][0]]["src"].startswith("data:image/webp;base64,")
    assert im[f["0"]["maps"][0]]["caption"] == "Factor 0 alone."
    assert im[f["5"]["maps"][0]]["caption"] == "K5 and K6 side by side"
    assert [im[i]["name"] for i in data["overview_maps"]] == ["whole.png"]
    raw = base64.b64decode(im[f["3"]["maps"][0]]["src"].split(",", 1)[1])
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    from PIL import Image
    import io
    a = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"))
    b = np.asarray(Image.open(md / "toy.t1-f8.K3.overview.png").convert("RGB"))
    assert (a == b).all()                                          # lossless
    res = VW.build(made["store"], tmp_path / "vb", evidence=made["out"], maps=md, max_embed_mb=0)
    data, _ = _data(res["page"])
    assert res["maps"]["embedded"] == 0 and res["maps"]["linked"] == 4
    assert all(i["src"].startswith("maps/") and (tmp_path / "vb" / i["src"]).is_file() for i in data["images"])


def test_probes(made, tmp_path):
    pd_ = tmp_path / "probes"
    pd_.mkdir()
    rows = ["roi\tlayer\tK\tname\tcolor\tmass\tn_molecules\tfraction\tcoverage"]
    fr = {"3": 0.5, "5": 0.3, "0": 0.2}
    for k in range(8):
        rows.append(f"lesion\tt1-f8\t{k}\tn{k}\t#000000\t1\t1\t{fr.get(str(k), 0)}\t0.9")
    (pd_ / "lesion.composition.tsv").write_text("\n".join(rows) + "\n")
    (pd_ / "lesion.markers.tsv").write_text(
        "layer\tK\tname\trank\tgene\tfold_change\tlog10p\tchi2\tcount\tgene_total\n"
        "t1-f8\t3\tn3\t2\tG22\t3\t5\t9\t4\t5\nt1-f8\t3\tn3\t1\tG21\t4\t6\t10\t5\t6\n")
    (pd_ / "other.composition.tsv").write_text("\n".join(rows).replace("lesion", "edge") + "\n")
    (pd_ / "probes.tsv").write_text("probe\tK\tnote\nother\t1\tchecked by hand\n")
    res = VW.build(made["store"], tmp_path / "vp", evidence=made["out"], probes=pd_)
    data, _ = _data(res["page"])
    f = {x["K"]: x for x in data["factors"]}
    p3 = f["3"]["probes"]
    assert len(p3) == 1 and p3[0]["probe"] == "lesion" and p3[0]["rank"] == 1 and p3[0]["genes"] == ["G21", "G22"]
    assert [t[0] for t in p3[0]["top"]] == ["3", "5", "0"] and not p3[0]["listed"]
    assert f["3"]["probes"][0]["top"][0][1] == "Noise 3"          # composition names are the reviewed names
    p1 = f["1"]["probes"]                                          # the index sends `other` to K1 only
    assert len(p1) == 1 and p1[0]["probe"] == "other" and p1[0]["rank"] == 0 and p1[0]["listed"]
    assert all(p["probe"] != "other" for p in f["3"]["probes"])


def test_map_file_names_match_exact_label_tokens(tmp_path):
    """A Model's K in a file name (k24, as `fit lda` names models) must not attach a map to label 24, and K3 must
    not attach to label 30 or to a label '3x'."""
    ids = {"3", "24", "30", "Endo"}
    assert VW.map_labels("model.k24.K3.png", ids) == ["3"]
    assert VW.map_labels("k24_s1.overview.png", ids) == []
    assert VW.map_labels("draw.K30.png", ids) == ["30"]
    assert VW.map_labels("pair.K24.factor_3.png", ids) == ["24", "3"]
    assert VW.map_labels("KEndo.webp", ids) == ["Endo"]
    assert VW.map_labels("K300.png", ids) == []
    md = tmp_path / "maps"
    _png(md / "toy.k24.K3.png")
    per, overview = VW.find_maps(md, ids)
    assert list(per) == ["3"] and overview == []


def test_probe_markers_follow_their_roi(made, tmp_path, caplog):
    """Each probe ROI of a composition table shows the markers of its own ROI, never another ROI's."""
    pd_ = tmp_path / "probes2"
    pd_.mkdir()
    rows = ["roi\tlayer\tK\tname\tcolor\tmass\tn_molecules\tfraction\tcoverage"]
    for roi in ("a", "b"):
        for k in range(8):
            rows.append(f"{roi}\tt1-f8\t{k}\tn{k}\t#000000\t1\t1\t{0.6 if k == 3 else 0.05}\t0.9")
    (pd_ / "two.composition.tsv").write_text("\n".join(rows) + "\n")
    hdr = "layer\tK\tname\trank\tgene\tfold_change\tlog10p\tchi2\tcount\tgene_total\n"
    (pd_ / "two.a.markers.tsv").write_text(hdr + "t1-f8\t3\tn3\t1\tGA1\t4\t6\t10\t5\t6\n")
    (pd_ / "two.b.markers.tsv").write_text(hdr + "t1-f8\t3\tn3\t1\tGB1\t4\t6\t10\t5\t6\n")
    got = {p["roi"]: p["genes"] for p in VW.read_probes(pd_, [str(k) for k in range(8)], layer="t1-f8")["3"]}
    assert got == {"a": ["GA1"], "b": ["GB1"]}
    # one shared markers table without a roi column: its genes are not put on both probes
    for f in ("two.a.markers.tsv", "two.b.markers.tsv"):
        (pd_ / f).unlink()
    (pd_ / "two.markers.tsv").write_text(hdr + "t1-f8\t3\tn3\t1\tGA1\t4\t6\t10\t5\t6\n")
    got = {p["roi"]: p["genes"] for p in VW.read_probes(pd_, [str(k) for k in range(8)], layer="t1-f8")["3"]}
    assert got == {"a": [], "b": []} and "no roi column" in caplog.text
    # a roi column selects each probe's rows
    (pd_ / "two.markers.tsv").write_text("roi\t" + hdr + "a\tt1-f8\t3\tn3\t1\tGA1\t4\t6\t10\t5\t6\n"
                                         "b\tt1-f8\t3\tn3\t1\tGB1\t4\t6\t10\t5\t6\n")
    got = {p["roi"]: p["genes"] for p in VW.read_probes(pd_, [str(k) for k in range(8)], layer="t1-f8")["3"]}
    assert got == {"a": ["GA1"], "b": ["GB1"]}


# ---------------------------------------------------------------- notes, decisions, serve

def test_decisions_from_notes():
    notes = {"notes": {"factor": {
        "2": {"label": "Mesangial", "comment": "[rename] fits the territory", "t": "2026-11-05T10:00:00Z"},
        "10": {"label": "Type 10", "comment": "[accept] ", "t": "2026-11-05T10:00:00Z"},
        "3": {"label": "", "comment": "[flag] suggested name: Ambient. noise?", "t": "2026-11-04T10:00:00Z"},
        "4": {"label": "Podo", "comment": "just a note", "t": "2026-11-04T10:00:00Z"},
        "5": {"label": "", "comment": "", "t": "2026-11-04T10:00:00Z"}}}}
    rows = VW.review_state_rows(notes)
    assert [(r["K"], r["decision"], r["name"]) for r in rows] == [
        ("2", "rename", "Mesangial"), ("3", "flag", ""), ("4", "note", "Podo"), ("10", "accept", "Type 10")]
    assert rows[1]["note"] == "suggested name: Ambient. noise?" and rows[0]["date"] == "2026-11-05"


def test_serve_refuses_non_loopback(made):
    VW.build(made["store"], made["view"], evidence=made["out"])
    for host in ("0.0.0.0", "192.0.2.10", "example.invalid"):
        with pytest.raises(UserFixableError, match="not a loopback"):
            VW.serve(made["view"], port=0, host=host)
    assert VW.is_loopback("127.0.0.1") and VW.is_loopback("::1") and VW.is_loopback("[::1]")
    assert not VW.is_loopback("10.0.0.1")
    with pytest.raises(UserFixableError, match="no view.json"):
        VW.serve(made["view"].parent / "res", port=0)


def _req(port, method, path, body=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdr = {"Host": host or f"127.0.0.1:{port}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode() if not isinstance(body, bytes) else body
        hdr["Content-Type"] = "application/json"
        hdr["Content-Length"] = str(len(data))
    c.request(method, path, body=data, headers=hdr)
    r = c.getresponse()
    out = r.status, r.read()
    c.close()
    return out


def test_notes_round_trip(made):
    VW.build(made["store"], made["view"], evidence=made["out"])
    srv = VW.serve(made["view"], port=0, log_fn=lambda m: None)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        code, body = _req(port, "GET", "/annotate.html")
        assert code == 200 and b'id="view-data"' in body
        assert _req(port, "GET", "/annotate.html", host="evil.example:80")[0] == 403       # rebinding guard
        assert _req(port, "GET", "/")[0] in (200, 403)
        notes = {"name": "toy.t1-f8", "build": BUILD, "notes": {"factor": {
            "3": {"label": "Noise 3", "comment": "[accept] matches", "t": "2026-11-05T10:00:00Z"},
            "5": {"label": "Mesangial A", "comment": "[rename] split", "t": "2026-11-05T10:00:00Z"},
            "6": {"label": "", "comment": "[flag] same as 5?", "t": "2026-11-05T10:00:00Z"}}}}
        code, body = _req(port, "PUT", "/notes.json", notes)
        assert code == 200 and json.loads(body)["entries"] == 3
        older = {"name": "toy.t1-f8", "build": BUILD,
                 "notes": {"factor": {"5": {"label": "Old", "comment": "", "t": "2026-11-01T00:00:00Z"}}}}
        assert _req(port, "PUT", "/notes.json", older)[0] == 200                            # the later t wins
        assert _req(port, "PUT", "/notes.json", dict(notes, build="ffffffffffffffff"))[0] == 400
        assert _req(port, "PUT", "/notes.json", {"name": "toy.t1-f8", "build": BUILD,
                                                 "notes": {"factor": {"99": {"label": "x", "t": "2026-11-05T10:00"}}}}
                    )[0] == 400                                                             # unknown id
        assert _req(port, "PUT", "/other.json", notes)[0] == 404
        assert _req(port, "PUT", "/notes.json", notes, host="evil.example:80")[0] == 403
        assert _req(port, "PUT", "/notes.json", b"")[0] == 413
        assert _req(port, "PUT", "/notes.json", b"{not json")[0] == 400
        code, body = _req(port, "GET", "/notes.json")
        assert code == 200
    finally:
        srv.shutdown()
        srv.server_close()
    saved = json.loads((made["view"] / "notes.json").read_text())
    assert saved["notes"]["factor"]["5"]["label"] == "Mesangial A" and saved["build"] == BUILD
    # a rebuild embeds the saved notes; `names merge` (labels.merge) turns their labels into a pass
    res = VW.build(made["store"], made["view"], evidence=made["out"])
    data, _ = _data(res["page"])
    assert res["notes_loaded"] and data["notes"]["factor"]["3"]["comment"] == "[accept] matches"
    cov = L.merge(made["store"], made["view"] / "notes.json", 2, by="reviewer")
    st = L.load(made["store"])
    assert L.current(st) == {"1": "Type 1", "3": "Noise 3", "5": "Mesangial A"} and cov["factor"] == "3 / 8"
    assert [r["decision"] for r in VW.review_state_rows(saved)] == ["accept", "rename", "flag"]


def test_cli_wiring(made, capsys):
    """The view subcommands parse and run through their register() (the group module is not edited)."""
    from cartoagent.commands._annotate import view as cmd
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers()
    cmd.register(sub)
    a = ap.parse_args(["view", "build", str(made["store"]), "--evidence", str(made["out"]), "-o", str(made["view"]),
                       "--cartoscope-url", "https://main.cartoscope.app/dataset?bookmark=abc"])
    res = a.func(a)
    assert res["labels"] == 8 and Path(res["provenance"]).is_file()
    prov = json.loads(Path(res["provenance"]).read_text())
    assert prov["inputs"]["verdicts_sha256"] and prov["notes"]["tiers"]["0"] == 3
    assert "names merge" in res["next"]
    a = ap.parse_args(["view", "serve", str(made["view"]), "--host", "0.0.0.0", "--port", "0"])
    with pytest.raises(UserFixableError):
        a.func(a)


# ---------------------------------------------------------------- the page (ported factor parts of test_page)

def test_page(made):
    tpl = VW.TEMPLATE.read_text(encoding="utf-8")
    assert not re.findall(r"https?://", tpl), "the template fetches nothing"
    res = VW.build(made["store"], made["view"], evidence=made["out"])
    html = Path(res["page"]).read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1 and "<script src" not in html, "one inline script, no external script"
    assert not re.search(r"""(src|href)=["']https?://""", html) and "@import" not in html
    js = scripts[0]
    assert re.search(r"function lsGet\(k,d\)\{try\{", js) and re.search(r"function lsSet\(k,v\)\{try\{", js), \
        "both localStorage accessors are guarded"
    assert js.count("localStorage") == 2, "localStorage used outside lsGet / lsSet"
    for w in ("notes.json", '"PUT"', "replaceState", "review_state.tsv", "history", "checks", "data-section"):
        assert w in js, w
    # page order: the decision object, then the evidence, then context (docs: review prose rules)
    pos = [js.index(f'data-section="{s}"') for s in ("decision", "evidence", "context", "tools", "record")]
    assert pos == sorted(pos)
    show = re.search(r"\$\(\"dossier\"\)\.innerHTML=(sectionDecision.*?);", js).group(1)
    assert show == "sectionDecision(f)+sectionEvidence(f)+sectionContext(f)+sectionTools(f)+sectionRecord(f)"
    dec = re.search(r"^function sectionDecision\(f\)\{.*?^  return h\+'</section>';\}", js, re.M | re.S).group(0)
    assert dec.index("f.issue") < dec.index("a.rationale"), "the caveat comes before the claim it undercuts"
    assert "<!--__REGION_PANELS__-->" not in html and 'id="regions"' in html
    node = shutil.which("node")
    if not node:
        pytest.skip("node not on PATH: syntax check and harness skipped")
    p = made["view"] / "annotate_check.js"
    p.write_text(js)
    r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True, timeout=60)
    p.unlink()
    assert r.returncode == 0, r.stderr
    esc = re.search(r"^function esc\(s\)\{.*$", js, re.M)
    ph = re.search(r"^function parseHash\(\)\{\n.*?\}\n", js, re.M | re.S)
    mn = re.search(r"^function tms\(t\)\{.*?\n(?=var MY=)", js, re.M | re.S)
    dc = re.search(r"^function decisionOf\(n\)\{.*?\}\n(?=var PEND)", js, re.M | re.S)
    assert esc and ph and mn and dc, "esc / parseHash / mergeNotes / decisionOf not found in the page script"
    cases = ["#K12", "#K0", "#K12x", "#Kab_c", "#bad name", "", "#K<b>", "#k3"]
    harness = ("var location={hash:''};var EPOCH='1970-01-01T00:00:00.000Z';\n" + esc.group(0) + "\n" + ph.group(0)
               + mn.group(0) + dc.group(0)
               + "\nvar out={esc:esc('<a href=\"x\">&\\'</a>'),nul:esc(null),h:[],"
               "m:mergeNotes({factor:{'1':{label:'a',comment:'',t:'2026-11-05T10:00:00Z'}}},"
               "{factor:{'1':{label:'b',comment:'',t:'2026-11-04T10:00:00Z'},'2':'plain'}}),"
               "d:[decisionOf({label:'X',comment:'[rename] why'}),decisionOf({label:'',comment:'[flag] no'}),"
               "decisionOf({label:'Y',comment:''}),decisionOf({label:'',comment:''})]};\n"
               + "".join(f"location.hash={json.dumps(c)};out.h.push(parseHash());\n" for c in cases)
               + "console.log(JSON.stringify(out));\n")
    p = made["view"] / "annotate_harness.js"
    p.write_text(harness)
    r = subprocess.run([node, str(p)], capture_output=True, text=True, timeout=60)
    p.unlink()
    assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout)
    assert res["esc"] == "&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;" and res["nul"] == "", res
    assert [h["k"] for h in res["h"]] == ["12", "0", "12x", "ab_c", None, None, None, None], res["h"]
    assert res["m"]["factor"]["1"]["label"] == "a" and res["m"]["factor"]["2"]["label"] == "plain"
    assert [x["d"] for x in res["d"]] == ["rename", "flag", "note", ""] and res["d"][0]["text"] == "why"
