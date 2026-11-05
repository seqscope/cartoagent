"""The CartoScope browser modules (cartoagent/js/): syntax check and node unit tests.

`node --check` runs on every cartoagent/js/**/*.js file, and `node --test` runs tests/js/*.test.mjs, which load
each module into a vm context with a fake window (tests/js/harness.mjs). No browser and no network. Skipped with a
reason when node (18 or newer) is not installed; the Docker image and CI without node skip these.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS_DIR = ROOT / "cartoagent" / "js"
TEST_DIR = ROOT / "tests" / "js"
NODE = shutil.which("node")


def _node_major():
    if not NODE:
        return None
    out = subprocess.run([NODE, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    m = re.match(r"v(\d+)\.", out)
    return int(m.group(1)) if m else None


MAJOR = _node_major()
needs_node = pytest.mark.skipif(
    MAJOR is None or MAJOR < 18,
    reason="node 18+ is not installed (needed for the CartoScope browser module tests)",
)

JS_FILES = sorted(JS_DIR.rglob("*.js"))
CARTOSCOPE_MODULES = ["fiber", "ui", "roi_io", "flows", "burst"]


def test_cartoscope_modules_present():
    missing = [m for m in CARTOSCOPE_MODULES if not (JS_DIR / "cartoscope" / f"{m}.js").is_file()]
    assert not missing, f"missing cartoagent/js/cartoscope modules: {missing}"


@needs_node
@pytest.mark.parametrize("path", JS_FILES, ids=[str(p.relative_to(JS_DIR)) for p in JS_FILES])
def test_node_check(path):
    r = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


@needs_node
def test_node_unit_tests():
    files = sorted(str(p) for p in TEST_DIR.glob("*.test.mjs"))
    assert files, "no tests/js/*.test.mjs files"
    r = subprocess.run([NODE, "--test", *files], capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


@pytest.mark.parametrize("module", CARTOSCOPE_MODULES)
def test_namespaces_kept(module):
    """Each module still publishes its window namespace (skills and Playwright scripts call these names)."""
    names = {"fiber": "_cartoFiber", "ui": "_cartoUi", "roi_io": "_cartoRoiIo", "flows": "_cartoFlows",
             "burst": "_cartoBurst"}
    text = (JS_DIR / "cartoscope" / f"{module}.js").read_text()
    assert f"window.{names[module]} = {{" in text


def test_no_dataset_literals_or_home_paths():
    """The modules ship no Dataset ids, calibration constants or local paths."""
    for path in (JS_DIR / "cartoscope").glob("*.js"):
        text = path.read_text()
        assert "/Users/" not in text and "/home/" not in text, path
        assert "cartostore" not in text.lower(), path
        assert "scale: 9.0e-6" not in text, path
