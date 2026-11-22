"""Regression tests for documentation text: roi help says what --roi commands do with a FeatureCollection; skill
vocabulary matches CONTEXT.md; docs/reference/repository.md lists every module and command."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from cartoagent import cli, molecules as M, roi as roimod
from cartoagent.errors import UserFixableError

REPO = Path(__file__).resolve().parents[1]


def _subparser(parser, *names):
    for name in names:
        act = next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction")
        parser = act.choices[name]
    return parser


def _collection(path):
    feats = [{"type": "Feature", "properties": {"title": n},
              "geometry": {"type": "Polygon", "coordinates": [[[x, 0], [x + 10, 0], [x + 10, 10], [x, 10], [x, 0]]]}}
             for n, x in (("a", 0), ("b", 100))]
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return path


def test_roi_help_no_union_claim():
    from cartoagent.commands import roi as roicmd
    desc = " ".join(_subparser(cli.build_parser(), "roi", "make").description.split())
    doc = " ".join(roicmd.__doc__.split())
    for text in (desc, doc):
        assert "tools read it as the union" not in text and "which tools read as the UNION" not in text
        assert "one ROI per feature" in text
        assert "refuse" in text


def test_roi_help_matches_behaviour(tmp_path):
    fc = _collection(tmp_path / "x.rois.geojson")
    # extract / composition / crosstab / pseudobulk / sankey / raster: one Region per feature
    assert [r.name for r in M.regions([fc])] == ["a", "b"]
    # de and markers load exactly one ROI per --roi and refuse a multi-ROI file
    with pytest.raises(UserFixableError):
        roimod.load_roi(fc)


def test_skill_vocabulary_joint_models_only():
    text = (REPO / "skills/cartoagent/SKILL.md").read_text()
    assert "one sample's deployed data" not in text
    assert "its models mean the same in every Sample" not in text
    assert "Only the Models that file lists were" in text


def test_runbooks_skill_summary_key():
    text = (REPO / "skills/runbooks/SKILL.md").read_text()
    assert re.search(r"`summary:` key of `runbook.yaml` is the answer in two or three sentences", text)


def test_repository_layout_lists_every_module_and_command():
    text = (REPO / "docs/reference/repository.md").read_text()
    pkg = REPO / "cartoagent"
    mods = [p.name for p in pkg.glob("*.py") if p.name not in ("__init__.py", "__main__.py")]
    cmds = [p.name for p in (pkg / "commands").glob("*.py") if p.name != "__init__.py"]
    lines = text.splitlines()
    for m in mods:
        assert any(re.match(rf"\s{{2}}{re.escape(m)}\s", ln) for ln in lines), m
    for c in cmds:
        assert any(re.match(rf"\s{{4}}{re.escape(c)}\s", ln) for ln in lines), c
