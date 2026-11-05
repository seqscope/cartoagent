"""Regression tests: report links stay inside summary/; the docs hook rewrites links whose label is a code span."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import yaml

from cartoagent.report import build

REPO = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ report: no links outside the HTML's folder

def _runbook(tmp_path):
    rb = tmp_path / "rb"
    (rb / "results").mkdir(parents=True)
    (rb / "summary").mkdir()
    (rb / "results" / "outside.tsv").write_text("k\tv\na\t1\n")
    (rb / "summary" / "inside.tsv").write_text("k\tv\nb\t2\n")
    (rb / "run.sh").write_text("#!/usr/bin/env bash\necho outside\n")
    (rb / "summary" / "inside.sh").write_text("#!/usr/bin/env bash\necho inside\n")
    spec = {
        "title": "rb", "runbook": "rb", "round": 1, "date": "2026-11-03", "base": "..",
        "summary": "Links.",
        "claims": [{"id": "c1", "title": "C", "status": "open", "statement": "S."}],
        "items": [{"id": "out", "kind": "table", "path": "results/outside.tsv"},
                  {"id": "in", "kind": "table", "path": "summary/inside.tsv"}],
        "commands": [{"title": "run.sh", "path": "run.sh"}, {"title": "inside", "path": "summary/inside.sh"}],
    }
    p = rb / "summary" / "report.yaml"
    p.write_text(yaml.safe_dump(spec, sort_keys=False))
    return rb, p


def test_report_links_only_inside_html_folder(tmp_path):
    rb, spec = _runbook(tmp_path)
    out = rb / "summary" / "report.html"
    build(spec, out)
    text = out.read_text()
    hrefs = re.findall(r'href="([^"#][^"]*)"', text)
    local = [h for h in hrefs if not re.match(r"[a-z]+:", h)]
    assert not [h for h in local if h.startswith("..") or h.startswith("/")], local
    # outside the folder: plain code, no link
    assert '<code class="note-local">run.sh</code>' in text
    assert '<code class="note-local">results/outside.tsv</code>' in text
    # inside the folder: still a relative link
    assert '<a href="inside.sh" class="note-local">summary/inside.sh</a>' in text
    assert '<a href="inside.tsv" class="note-local">local file</a>' in text


# ------------------------------------------------------------------ docs hook: [`code`](link)

def _hook():
    spec = importlib.util.spec_from_file_location("generated_pages_t", REPO / "docs" / "hooks" / "generated_pages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rewrite_links_with_code_span_label(monkeypatch):
    gp = _hook()
    monkeypatch.setattr(gp, "_SRC2URI", {"runbooks/x/summary/report.html": "runbooks/x/summary/report.html",
                                         "skills/a/SKILL.md": "skills/a.md"})
    monkeypatch.setattr(gp, "_REPO", None)
    src, uri = "runbooks/x/README.md", "runbooks/x.md"
    md = ("Run [`run.sh`](run.sh) then open [`report`](summary/report.html) and [plain](summary/report.html); "
          "see [`skill`](../../skills/a/SKILL.md#use). Code `[a](run.sh)` stays.\n"
          "```\n[`run.sh`](run.sh)\n```")
    got = gp._rewrite_links(md, src, uri)
    line, fence = got.split("\n", 1)
    assert "[`run.sh`](run.sh)" not in line and "`runbooks/x/run.sh`" in line
    assert "[`report`](x/summary/report.html)" in line
    assert "[plain](x/summary/report.html)" in line
    assert "[`skill`](../skills/a.md#use)" in line
    assert "`[a](run.sh)`" in line          # a link written inside a code span is left alone
    assert fence == "```\n[`run.sh`](run.sh)\n```"   # fenced code untouched


def test_rewrite_links_unresolved_code_label_same_as_path(monkeypatch):
    gp = _hook()
    monkeypatch.setattr(gp, "_SRC2URI", {})
    monkeypatch.setattr(gp, "_REPO", None)
    got = gp._rewrite_links("See [`run.sh`](run.sh).", "run.sh.md", "x.md")
    assert got == "See `run.sh`."
