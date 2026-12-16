"""cartoagent.report (library): spec checks, numbers from TSV rows, Sankey normalisation, image embedding,
markdown-lite escaping, HTML validity, inline JS syntax, round history and diff. Synthetic inputs only."""

import json
import re
import shutil
import subprocess
from html.parser import HTMLParser

import pytest
import yaml
from PIL import Image

from cartoagent.errors import UserFixableError
from cartoagent.report import build, check
from cartoagent.report import history as H
from cartoagent.report.render import embed_image, find_provenance, md
from cartoagent.report.sankey import normalize_sankey

TSV = ("roi\tmethod\tcoverage\teffective_n_labels\nglom\tf48\t0.999\t2.94\nglom\tcells\t0.607\t2.87\n"
       "imm\tf48\t0.999\t8.18\nimm\tcells\t0.938\t1.14\n")


@pytest.fixture
def rb(tmp_path):
    """A tiny Runbook: one image (+ provenance), one TSV, one Sankey JSON, run.sh; spec in summary/."""
    r = tmp_path / "rb" / "results"
    r.mkdir(parents=True)
    Image.new("RGB", (60, 40), (200, 30, 30)).save(r / "roi.maps.panel.png")
    (r / "roi.maps.panel.plot.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "plot", "panel", "a.png", "--titles", "A B"], "time": "2026-11-01T00:00:00"}))
    (r / "summary.tsv").write_text(TSV)
    (r / "flow.sankey.json").write_text(json.dumps({
        "title": "flow", "unit": "molecules", "stages": ["A", "B"],
        "nodes": [{"id": "a:1", "label": "Podocyte", "color": "#00ffff"}, {"id": "b:27", "label": "27"}],
        "links": [{"source": "a:1", "target": "b:27", "value": 10}]}))
    (tmp_path / "rb" / "run.sh").write_text("#!/usr/bin/env bash\ncartoagent composition -d x -o results/a\n")
    (tmp_path / "rb" / "summary").mkdir()
    return tmp_path / "rb"


def write_spec(rb, **over):
    spec = {
        "title": "rb: findings", "runbook": "rb", "round": 1, "date": "2026-11-01", "base": "..",
        "summary": "Headline: cells cover {{num:cov}} of the glomerulus. See {{item:maps}}.",
        "context": {"Dataset": "`ds`"},
        "numbers": {
            "cov": {"label": "Cell coverage", "tsv": "results/summary.tsv",
                    "row": {"roi": "glom", "method": "cells"}, "col": "coverage", "format": ".1%"},
            "eff": {"label": "Effective labels", "tsv": "results/summary.tsv",
                    "row": {"roi": "imm", "method": "f48"}, "col": "effective_n_labels"},
        },
        "claims": [
            {"id": "c1", "title": "Cells miss molecules", "status": "supported",
             "statement": "Coverage {{num:cov}}.", "evidence": [{"item": "maps"}, {"number": "cov"}],
             "caveats": ["No immune class."]},
            {"id": "c2", "title": "Second claim", "status": "open", "statement": "Deferred."},
        ],
        "items": [
            {"id": "maps", "kind": "image", "title": "Maps", "path": "results/roi.maps.panel.png", "group": "G"},
            {"id": "flow", "kind": "sankey", "title": "Flow", "spec": "results/flow.sankey.json", "group": "G"},
            {"id": "summary", "kind": "table", "path": "results/summary.tsv"},
        ],
        "questions": [{"text": "Which grouping?", "claim": "c1"}],
        "commands": [{"title": "run.sh", "path": "run.sh"}],
        "provenance": ["results/**/*.provenance.json"],
    }
    spec.update(over)
    p = rb / "summary" / "report.yaml"
    p.write_text(yaml.safe_dump(spec, sort_keys=False))
    return p


class _Checker(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.ids, self.hrefs, self.scripts, self._s = [], [], [], [], [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a" and a.get("href"):
            self.hrefs.append(a["href"])
        if tag == "script":
            self._s = [a.get("type") or "js", []]
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_data(self, d):
        if self._s is not None:
            self._s[1].append(d)

    def handle_endtag(self, tag):
        if tag == "script" and self._s is not None:
            self.scripts.append((self._s[0], "".join(self._s[1])))
            self._s = None
        if tag in self.VOID:
            return
        while self.stack and self.stack[-1] != tag and self.stack[-1] in ("p", "li"):
            self.stack.pop()
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unmatched </{tag}>")
        else:
            self.stack.pop()


def parse(text):
    c = _Checker()
    c.feed(text)
    c.close()
    return c


# ------------------------------------------------------------------ check

def test_check_ok_and_numbers_resolve(rb):
    spec, nums, pr = check(write_spec(rb))
    assert pr.errors == [] and spec.runbook == "rb"
    assert nums["cov"]["display"] == "60.7%"
    assert nums["cov"]["source"] == {"tsv": "results/summary.tsv", "row_index": 1, "col": "coverage"}


def test_check_reports_problems(rb):
    p = write_spec(rb, summary="Typed 45% and {{num:nope}}")
    d = yaml.safe_load(p.read_text())
    d["numbers"]["cov"]["value"] = 0.5                       # written value disagrees with the table
    d["numbers"]["eff"]["row"] = {"roi": "glom"}             # matches two rows
    d["items"][0]["path"] = "results/none.png"
    d["claims"][0]["status"] = "maybe"
    p.write_text(yaml.safe_dump(d))
    _, _, pr = check(p)
    text = "\n".join(pr.errors)
    for frag in ("spec says 0.5", "matches 2 rows", "path not found", "{{num:nope}}", "status 'maybe'"):
        assert frag in text, frag
    assert any("typed percentage" in w for w in pr.warnings)


def test_check_warns_when_draft_names_are_not_captioned(rb):
    """A figure drawn with --draft-names (params.names_note in its provenance) needs "draft names" in its caption."""
    prov = rb / "results" / "roi.maps.panel.plot.provenance.json"
    prov.write_text(json.dumps({"argv": ["cartoagent", "plot", "panel"], "params": {"names_note": "draft names"}}))
    _, _, pr = check(write_spec(rb))
    assert any("item maps: drawn with draft names" in w for w in pr.warnings), pr.warnings
    p = write_spec(rb)
    d = yaml.safe_load(p.read_text())
    d["items"][0]["caption"] = "Maps of the region (draft names)."
    p.write_text(yaml.safe_dump(d))
    _, _, pr = check(p)
    assert not any("draft names" in w for w in pr.warnings), pr.warnings
    # the names summary every command records counts too
    prov.write_text(json.dumps({"names": {"ds": {"t1-f8": {"draft_used": True, "n": 8}}}}))
    _, _, pr = check(write_spec(rb))
    assert any("drawn with draft names" in w for w in pr.warnings)
    prov.write_text(json.dumps({"names": {"ds": {"t1-f8": {"draft_used": False, "n": 8}}}}))
    _, _, pr = check(write_spec(rb))
    assert not any("draft names" in w for w in pr.warnings)


def test_default_base_is_checkout(rb, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_HOME", str(rb))
    p = write_spec(rb)
    d = yaml.safe_load(p.read_text())
    d.pop("base")
    p.write_text(yaml.safe_dump(d))
    spec, _, pr = check(p)
    assert spec.base == rb.resolve() and pr.errors == []


# ------------------------------------------------------------------ pieces

def test_sankey_forms():
    a = normalize_sankey({"nodes": [{"id": "x", "label": "X"}, {"id": "y"}, {"id": "z"}],
                          "links": [{"source": "x", "target": "y", "value": 2}, {"source": "y", "target": "z", "value": 1}]})
    assert [n["stage"] for n in a["nodes"]] == [0, 1, 2]
    b = normalize_sankey({"data": [{"type": "sankey", "node": {"label": ["X", "y", "z"], "color": ["#f00", "#0f0", "#00f"]},
                                    "link": {"source": [0, 1], "target": [1, 2], "value": [2, 1]}}],
                          "layout": {"title": {"text": "T"}}})
    assert b["title"] == "T" and b["nodes"][0]["color"] == "#f00" and [n["stage"] for n in b["nodes"]] == [0, 1, 2]
    c = normalize_sankey({"mode": "soft", "titles": ["A", "B"],
                          "nodes": [{"layer": "a", "K": 0, "label": "P", "pct": 0.6, "column": 0},
                                    {"layer": "b", "K": 2, "label": "Q", "pct": 1.0, "column": 1}],
                          "links": [{"layer_from": "a", "K_from": 0, "layer_to": "b", "K_to": 2, "mass": 5}]})
    assert c["stages"] == ["A", "B"] and c["nodes"][0]["label"] == "P 60%" and c["links"][0]["value"] == 5
    for bad in ({"nodes": [], "links": []},
                {"nodes": [{"id": "a"}], "links": [{"source": "a", "target": "zz", "value": 1}]},
                {"nodes": [{"id": "a"}, {"id": "b"}], "links": [{"source": "a", "target": "b"}]},
                {"nodes": [{"id": "a"}, {"id": "b"}], "links": [{"source": "a", "target": "b", "value": 1},
                                                              {"source": "b", "target": "a", "value": 1}]}):
        with pytest.raises(ValueError):
            normalize_sankey(bad)


def test_embed_image_downscales_large(tmp_path):
    p = tmp_path / "big.png"
    Image.new("RGB", (3000, 1500), (10, 200, 10)).save(p)
    uri, info = embed_image(p, max_px=1000)
    assert uri.startswith("data:image/") and info["size"] == [1000, 500] and info["resized"]
    small = tmp_path / "small.png"
    Image.new("RGB", (20, 10)).save(small)
    uri2, info2 = embed_image(small, max_px=1000)
    assert not info2["resized"] and uri2.startswith("data:image/png;base64,")


def test_find_provenance(tmp_path):
    (tmp_path / "x.maps.panel.png").write_bytes(b"")
    (tmp_path / "x.maps.panel.plot.provenance.json").write_text("{}")
    (tmp_path / "x.tsv").write_text("")
    (tmp_path / "x.provenance.json").write_text("{}")
    assert find_provenance(tmp_path / "x.maps.panel.png").name == "x.maps.panel.plot.provenance.json"
    assert find_provenance(tmp_path / "x.tsv").name == "x.provenance.json"
    (tmp_path / "glom.fov.sankey.png").write_bytes(b"")
    (tmp_path / "glom.sankey.provenance.json").write_text("{}")
    assert find_provenance(tmp_path / "glom.fov.sankey.png").name == "glom.sankey.provenance.json"


def test_md_escapes_and_formats():
    h = md("<script>alert(1)</script> **bold** `a<b` [x](javascript:alert(1)) [ok](https://e.org)\n"
           "soft wrap\n\n- one\n  continued\n- two")
    assert "<script>" not in h and "&lt;script&gt;" in h
    assert "<strong>bold</strong>" in h and "<code>a&lt;b</code>" in h
    assert 'href="javascript' not in h and 'href="https://e.org"' in h
    assert "<ul><li>one continued</li><li>two</li></ul>" in h


# ------------------------------------------------------------------ build

def test_build_html_is_valid_and_self_contained(rb):
    out = rb / "summary" / "report.html"
    res = build(write_spec(rb), out)
    text = out.read_text()
    c = parse(text)
    assert c.errors == [] and c.stack == [] and len(c.ids) == len(set(c.ids))
    assert all(h[1:] in set(c.ids) for h in c.hrefs if h.startswith("#") and len(h) > 1)
    assert 'href="#row-summary-1"' in text and 'id="row-summary-1"' in text
    assert 'src="data:image/png;base64,' in text and 'class="pill st-supported"' in text
    assert "Runbook <code>rb</code>" in text and "Local file; not published" in text
    assert "cartoagent plot panel a.png --titles" in text
    for _, b in [s for s in c.scripts if s[0] == "application/json"]:
        json.loads(b)
    assert res["round"] == 1 and res["previous_round"] is None
    hist = rb / "summary" / "report" / "history"
    assert (hist / "round-001.json").exists() and (hist / "round-001.spec.yaml").exists()
    assert set(re.findall(r'(?:src|href)="(https?://[^"]+)"', text)) == {"https://cdn.plot.ly/plotly-2.35.2.min.js"}
    assert "miniagent" not in text and "MAReport" not in text


def test_build_no_cdn_and_keep_going(rb):
    p = write_spec(rb)
    build(p, rb / "r.html", cdn=False, history=False)
    text = (rb / "r.html").read_text()
    assert not re.findall(r'(?:src|href)="https?://', text) and "History is off" in text
    d = yaml.safe_load(p.read_text())
    d["items"][0]["path"] = "results/none.png"
    p.write_text(yaml.safe_dump(d))
    with pytest.raises(UserFixableError):
        build(p, rb / "r.html")
    res = build(p, rb / "r.html", keep_going=True, history=False, warn_mb=0.0001)
    assert "MISSING" in (rb / "r.html").read_text() and res["errors"]
    assert any("too big to e-mail" in w for w in res["warnings"])


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_inline_js_passes_node_check(rb, tmp_path):
    out = rb / "r.html"
    build(write_spec(rb), out, history=False)
    js = [b for t, b in parse(out.read_text()).scripts if t != "application/json" and b.strip()]
    # two scripts: the theme in the head (so the page is drawn once, in the right colours), then the page's own
    assert len(js) == 2 and "report-theme" in js[0] and "CAReport" in js[1]
    for i, text in enumerate(js):
        f = tmp_path / f"inline{i}.js"
        f.write_text(text)
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_round_history_and_diff(rb):
    out = rb / "summary" / "report.html"
    build(write_spec(rb), out)
    (rb / "results" / "summary.tsv").write_text(TSV.replace("0.607", "0.650"))
    p = write_spec(rb, round=2, questions=["New question?"])
    d = yaml.safe_load(p.read_text())
    d["claims"][1]["status"] = "partial"
    d["claims"][1]["statement"] = "Deferred for now."
    d["claims"].append({"id": "c3", "title": "New claim", "status": "open"})
    p.write_text(yaml.safe_dump(d))
    res = build(p, out)
    assert res["round"] == 2 and res["previous_round"] == 1
    text = out.read_text()
    for frag in ("Compared with round 1", "status was Open", "60.7%", "65.0%", "Numbers changed",
                 "new this round", "Questions dropped", "Deferred<ins> for now</ins>."):
        assert frag in text, frag
    c1 = re.search(r'<article class="claim" id="claim-c1".*?</header>', text, re.S).group(0)
    assert "numbers changed" in c1
    hist = rb / "summary" / "report" / "history"
    build(p, out)                                   # rebuilding round 2 does not add a round
    assert [s["round"] for s in H.load_snapshots(hist)] == [1, 2]


def test_round_inferred_when_absent(rb):
    out = rb / "summary" / "report.html"
    p = write_spec(rb)
    d = yaml.safe_load(p.read_text())
    d.pop("round")
    p.write_text(yaml.safe_dump(d))
    assert build(p, out)["round"] == 1
    assert build(p, out)["round"] == 1              # unchanged content: same round
    d["claims"][0]["status"] = "partial"
    p.write_text(yaml.safe_dump(d))
    assert build(p, out)["round"] == 2
