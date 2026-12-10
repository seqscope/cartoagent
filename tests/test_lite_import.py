"""cartoagent imports cartoagent-lite from the submodule at <checkout>/lite (cartoagent/lite.py; ADR 0022).

The import puts the folder that holds cartoagent_lite/ on sys.path; there is no second install. With an empty lite/
folder every command stops with exit 4 and says what to run; that case runs in a fresh process, where lite was never
imported.
"""

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from cartoagent import lite, paths

ROOT = paths.PACKAGE_DIR.parent


def test_load_takes_the_submodule_copy():
    mod = lite.load("sections")
    assert Path(mod.__file__).resolve().is_relative_to((ROOT / "lite").resolve()), mod.__file__
    import cartoagent_lite.sections
    from cartoagent import sections as sc
    assert sc.DetectParams is cartoagent_lite.sections.DetectParams
    assert lite.folder() == ROOT / "lite"


def test_the_region_modules_come_from_the_submodule():
    from cartoagent import molecules, roi
    from cartoagent.commands import roi as roicmd
    for mod in (roi._r, roicmd._r, molecules._rc, molecules._pr):
        assert Path(mod.__file__).resolve().is_relative_to((ROOT / "lite").resolve()), mod.__file__
    assert roi._r is roicmd._r


def test_a_missing_name_says_lite_is_too_old():
    with pytest.raises(lite.LiteMissing, match="older than this cartoagent needs") as e:
        lite.load("sections", needs=("no_such_name",))
    assert "git submodule update --init lite" in str(e.value) and e.value.exit_code == 4


EMPTY_LITE = """
import json, sys, tempfile
from pathlib import Path
from cartoagent import lite, cli
empty = Path(tempfile.mkdtemp())
lite.roots = lambda: [empty]
try:
    lite.load("sections")
    print(json.dumps({"loaded": True}))
    sys.exit(0)
except lite.LiteMissing as e:
    load = str(e)
code, payload = cli.invoke(["sections", "--help"])
print(json.dumps({"load": load, "code": code, "payload": payload, "empty": str(empty)}))
"""


def test_empty_lite_folder_stops_every_command_with_exit_4():
    r = subprocess.run([sys.executable, "-c", EMPTY_LITE], capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert "loaded" not in out, "cartoagent_lite was importable with an empty lite/ folder"
    assert out["load"] == (f"cartoagent needs the cartoagent-lite code in {out['empty']}, and that folder is empty. "
                           "Run this in the checkout: git submodule update --init lite"), out["load"]
    assert out["code"] == 4 and out["payload"]["error"] == "LiteMissing", out
    assert "git submodule update --init lite" in out["payload"]["message"]
    assert "git submodule update --init lite" in r.stderr


def test_no_lite_folder_at_all_says_how_to_get_a_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(lite, "roots", lambda: [tmp_path / "nowhere"])
    e = lite._missing()
    assert isinstance(e, lite.LiteMissing) and "git clone --recurse-submodules" in str(e)


def test_pytest_does_not_collect_lite_tests():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]
    assert "lite" in cfg["norecursedirs"] and cfg["testpaths"] == ["tests"]
