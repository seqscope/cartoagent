"""docs/reference/repository.md lists every module and command of the package."""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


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
