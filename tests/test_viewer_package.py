"""The map viewer as a package (cartoagent/viewer): what it may import, and the committed JavaScript bundle.

- `import cartoagent.viewer` works without anywidget, and `import cartoagent.cli` does not load the viewer.
- Only `viewer/host.py` imports the rest of cartoagent.
- The committed bundle `viewer/static/widget.js` matches its sources: `widget.build.json` (the stamp written by
  `viewer/js/build.mjs`) holds the sha256 of every source file the build read and of the bundle. A source edit
  without a rebuild, or a bundle edited by hand, fails here. No node is needed for this.
- `THIRD_PARTY_LICENSES.txt` names the bundled packages with the versions in the stamp, and holds the licence
  text of each. While one text is missing (pmtiles 4.5.0 ships none) that check is an expected failure, shown
  as `x`: the bundle must not be released. When the text is added the mark has to be removed.
- Opt-in (`CARTOAGENT_JS_BUILD_TESTS=1`, node 18+, npm, reads the npm registry): install the packages from the
  lock file in a temporary copy, build there, and compare the result byte for byte with the committed files.

After editing anything under cartoagent/viewer/js, rebuild:
    npm --prefix cartoagent/viewer/js ci && node cartoagent/viewer/js/build.mjs
"""
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VIEWER = ROOT / "cartoagent" / "viewer"
JS = VIEWER / "js"
STATIC = VIEWER / "static"
REBUILD = "rebuild with: npm --prefix cartoagent/viewer/js ci && node cartoagent/viewer/js/build.mjs"


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stamp():
    return json.loads((STATIC / "widget.build.json").read_text())


def _python(code):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=ROOT)


# ---- imports ----------------------------------------------------------------------------------------------

def test_import_without_anywidget():
    """The viewer package imports when anywidget cannot be imported, and does not try to load it."""
    r = _python(
        "import sys\n"
        "sys.modules['anywidget'] = None\n"          # makes `import anywidget` raise ImportError
        "import cartoagent.viewer\n"
        "assert sys.modules['anywidget'] is None\n"
        "assert 'ipywidgets' not in sys.modules\n"
        "print('ok')\n"
    )
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-2000:]


def test_cli_does_not_load_the_viewer():
    r = _python(
        "import sys\n"
        "import cartoagent.cli\n"
        "loaded = sorted(m for m in sys.modules if m == 'cartoagent.viewer' or m.startswith('cartoagent.viewer.'))\n"
        "assert not loaded, loaded\n"
        "assert 'anywidget' not in sys.modules\n"
        "print('ok')\n"
    )
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-2000:]


def _outside_imports(path):
    """Imports of cartoagent modules outside cartoagent.viewer made by one viewer source file."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level >= 2:                                  # `from .. import x`: above the viewer package
                found.append("." * node.level + (node.module or ""))
                continue
            if node.level == 1:
                continue
            if node.module == "cartoagent":
                names = [f"cartoagent.{a.name}" for a in node.names]
            else:
                names = [node.module or ""]
        else:
            continue
        for name in names:
            if name == "cartoagent" or (name.startswith("cartoagent.") and not (
                    name == "cartoagent.viewer" or name.startswith("cartoagent.viewer."))):
                found.append(name)
    return found


def test_only_host_imports_the_rest_of_cartoagent():
    bad = {}
    for path in sorted(VIEWER.glob("*.py")):
        if path.name == "host.py":
            continue
        outside = _outside_imports(path)
        if outside:
            bad[path.name] = outside
    assert not bad, f"only cartoagent/viewer/host.py may import other parts of cartoagent: {bad}"


# ---- the committed bundle and its stamp -------------------------------------------------------------------

def test_static_files_present():
    for name in ("widget.js", "widget.build.json", "THIRD_PARTY_LICENSES.txt"):
        assert (STATIC / name).is_file(), f"cartoagent/viewer/static/{name} is missing; {REBUILD}"
    extra = sorted(p.name for p in STATIC.iterdir() if p.is_dir())
    assert not extra, f"cartoagent/viewer/static must hold files only (package data is viewer/static/*): {extra}"


def test_stamp_shape():
    stamp = _stamp()
    assert set(stamp) == {"maplibre_gl", "pmtiles", "esbuild", "sources", "bundle_sha256"}
    for path in ("build.mjs", "package.json", "package-lock.json", "src/index.js"):
        assert path in stamp["sources"], f"the stamp does not list {path}"
    for path in stamp["sources"]:
        assert not path.startswith(("/", "..", "node_modules/", "gen/")) and "\\" not in path, path


def test_stamp_matches_sources():
    """Every file the build read (the stamp lists exactly those) is unchanged since the build."""
    stamp = _stamp()
    changed = []
    for path, sha in stamp["sources"].items():
        at = JS / path
        if not at.is_file():
            changed.append(f"{path} (missing)")
        elif _sha256(at) != sha:
            changed.append(path)
    assert not changed, f"changed since the bundle was built: {changed}; {REBUILD}"


def test_stamp_matches_bundle():
    assert _sha256(STATIC / "widget.js") == _stamp()["bundle_sha256"], \
        f"cartoagent/viewer/static/widget.js is not the file the stamp describes; {REBUILD}"


def test_stamp_versions_match_package_json_and_lock():
    stamp = _stamp()
    pkg = json.loads((JS / "package.json").read_text())
    lock = json.loads((JS / "package-lock.json").read_text())["packages"]
    wanted = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    assert set(wanted) == {"maplibre-gl", "pmtiles", "esbuild"}
    for name, key in (("maplibre-gl", "maplibre_gl"), ("pmtiles", "pmtiles"), ("esbuild", "esbuild")):
        assert re.fullmatch(r"\d+\.\d+\.\d+", wanted[name]), f"package.json must name an exact version of {name}"
        assert stamp[key] == wanted[name] == lock[f"node_modules/{name}"]["version"], name
    assert "esbuild" in pkg.get("devDependencies", {}), "esbuild is a build tool, not part of the bundle"


def test_bundle_is_self_contained():
    """One ES module with a default export, the worker inside it, and nothing fetched from elsewhere."""
    text = (STATIC / "widget.js").read_text()
    assert re.search(r"export\s*\{[^}]*\bas default\b[^}]*\}\s*;?\s*$", text), "widget.js has no default export"
    assert "createObjectURL" in text and "text/javascript" in text, "the MapLibre worker is not handed over as a blob"
    for host in ("unpkg.com", "jsdelivr.net", "cdnjs.cloudflare.com", "esm.sh", "skypack.dev"):
        assert host not in text, f"widget.js names the CDN {host}"
    assert not re.search(r"\bimport\s*(?:[\w${},*\s]+\s*from\s*)?[\"'](?:https?:)?//", text), "widget.js imports from a URL"
    assert str(ROOT) not in text and str(Path.home()) not in text, "widget.js holds a local path"


def test_licence_file_names_the_bundled_packages():
    stamp = _stamp()
    text = (STATIC / "THIRD_PARTY_LICENSES.txt").read_text()
    lines = text.splitlines()
    assert f"maplibre-gl {stamp['maplibre_gl']}" in lines
    assert f"pmtiles {stamp['pmtiles']}" in lines
    assert "esbuild" not in " ".join(l for l in lines if l.startswith("  ")), "esbuild is not inside the bundle"
    # every package the two depend on directly, by the lock file, has its own section
    lock = json.loads((JS / "package-lock.json").read_text())["packages"]
    for top in ("maplibre-gl", "pmtiles"):
        for dep in lock[f"node_modules/{top}"].get("dependencies", {}):
            assert f"{dep} {lock[f'node_modules/{dep}']['version']}" in lines, f"no licence section for {dep}"
    assert "Redistribution and use in source and binary forms" in text       # the BSD text of maplibre-gl
    assert str(ROOT) not in text and str(Path.home()) not in text


MISSING = "LICENCE TEXT MISSING"


def test_every_bundled_package_has_its_licence_text():
    text = (STATIC / "THIRD_PARTY_LICENSES.txt").read_text()
    assert MISSING not in text and "NOT FOR RELEASE" not in text, \
        "a bundled package has no licence text; add it to MISSING_LICENCE_TEXT in cartoagent/viewer/js/build.mjs"
    sections = re.split(r"\n={100}\n", text)[1:]             # header, body, header, body, ...
    assert sections and len(sections) % 2 == 0
    for head, body in zip(sections[0::2], sections[1::2]):
        assert re.search(r"copyright|public domain", body, re.I), f"no copyright line for {head.splitlines()[0]}"


def test_missing_licence_text_is_said_plainly():
    """A licence file with a missing text says at its top that the bundle is not for release."""
    text = (STATIC / "THIRD_PARTY_LICENSES.txt").read_text()
    assert (MISSING in text) == ("NOT FOR RELEASE" in text.split("=" * 100)[0])


# ---- opt-in: a full rebuild gives the committed bytes -----------------------------------------------------

def _node_major():
    node = shutil.which("node")
    if not node:
        return None
    out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    m = re.match(r"v(\d+)\.", out)
    return int(m.group(1)) if m else None


@pytest.mark.skipif(os.environ.get("CARTOAGENT_JS_BUILD_TESTS") != "1",
                    reason="rebuilding the map bundle is opt-in: set CARTOAGENT_JS_BUILD_TESTS=1 "
                           "(needs node 18+, npm and the npm registry)")
def test_rebuild_gives_the_committed_bytes(tmp_path):
    major = _node_major()
    if major is None or major < 18 or not shutil.which("npm"):
        pytest.skip("node 18+ and npm are not installed (needed to rebuild the map bundle)")
    work = tmp_path / "js"
    shutil.copytree(JS, work, ignore=shutil.ignore_patterns("node_modules", "gen"))
    out = tmp_path / "static"
    r = subprocess.run([shutil.which("npm"), "ci", "--no-audit", "--no-fund"], cwd=work, capture_output=True,
                       text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    build = [shutil.which("node"), str(work / "build.mjs"), "--out", str(out)]
    if MISSING in (STATIC / "THIRD_PARTY_LICENSES.txt").read_text():
        # the build stops when a licence text is missing, and writes nothing
        r = subprocess.run(build, capture_output=True, text=True, timeout=600)
        assert r.returncode != 0 and "no licence text for" in r.stderr and not out.exists(), r.stdout + r.stderr
        build.append("--allow-missing-licence")
    r = subprocess.run(build, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    for name in ("widget.js", "widget.build.json", "THIRD_PARTY_LICENSES.txt"):
        assert (out / name).read_bytes() == (STATIC / name).read_bytes(), \
            f"a fresh build of {name} differs from the committed file; {REBUILD}"
