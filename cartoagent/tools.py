"""Locate and run the external tools (punkst > spatula > pmpoint, plus go-pmtiles) and record provenance.

Binary lookup order for tool X: $CARTOAGENT_<X>, extern/<x>/bin/<x> in the checkout, then PATH.
Every external command goes through `run()`, which logs it, honours --dry-run, and is appended to the
provenance record written by `write_provenance()`.
"""

import datetime as _dt
import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from cartoagent import __version__, paths
from cartoagent.errors import ToolFailure, UserFixableError

log = logging.getLogger("cartoagent")

_STATE = {"dry_run": False, "threads": None, "commands": []}

KNOWN_TOOLS = ("punkst", "spatula", "pmpoint", "pmtiles")

INSTALL_HINT = {
    "punkst": "run scripts/build-tools.sh punkst",
    "pmpoint": "run scripts/build-tools.sh pmpoint",
    "spatula": "run scripts/build-tools.sh spatula",
    "pmtiles": "run extern/pmtiles/install.sh",
}


def configure(dry_run=False, threads=None):
    _STATE["dry_run"] = bool(dry_run)
    _STATE["threads"] = threads
    _STATE["commands"] = []


def is_dry_run():
    return _STATE["dry_run"]


def threads():
    return _STATE["threads"] or int(os.environ.get("CARTOAGENT_THREADS", "8"))


def find_binary(tool):
    """Path of `tool`, or None. See the module docstring for the lookup order."""
    env = os.environ.get(f"CARTOAGENT_{tool.upper()}")
    if env:
        return env
    h = paths.home()
    if h is not None:
        local = h / "extern" / tool / "bin" / (tool + (".exe" if os.name == "nt" else ""))
        if local.exists():
            return str(local)
    return shutil.which(tool)


def binary(tool):
    found = find_binary(tool)
    if found:
        return found
    raise UserFixableError(f"cannot find '{tool}': {INSTALL_HINT.get(tool, 'install it')} "
                           f"or set CARTOAGENT_{tool.upper()}")


def run(cmd, stdout=None, check=True, capture=False, cwd=None):
    """Run an external command given as a list. cmd[0] may be a tool name from KNOWN_TOOLS.

    stdout: path to redirect stdout into, or None. capture: return stdout as text.
    Returns CompletedProcess, or None in dry-run mode.
    """
    cmd = [str(c) for c in cmd]
    if cmd[0] in KNOWN_TOOLS:
        cmd[0] = binary(cmd[0])
    printable = shlex.join(cmd) + (f" > {shlex.quote(str(stdout))}" if stdout else "")
    _STATE["commands"].append(printable)
    if _STATE["dry_run"]:
        print(printable, file=sys.stderr)
        return None
    log.debug("$ %s", printable)
    fh = open(stdout, "w") if stdout else None
    try:
        res = subprocess.run(cmd, stdout=fh or (subprocess.PIPE if capture else None),
                             stderr=subprocess.PIPE, text=True, cwd=cwd)
    finally:
        if fh:
            fh.close()
    if check and res.returncode != 0:
        tail = "\n".join((res.stderr or "").strip().splitlines()[-15:])
        raise ToolFailure(f"command failed (exit {res.returncode}): {printable}\n{tail}")
    if res.stderr and log.isEnabledFor(logging.DEBUG):
        log.debug("stderr:\n%s", res.stderr[-4000:])
    return res


def commands_run():
    return list(_STATE["commands"])


def ensure_parent(prefix):
    """Create the parent directory of an output prefix and return it as a Path."""
    p = Path(prefix)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def git_commit(repo=None):
    repo = repo or paths.home()
    if repo is None:
        return None
    try:
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True).stdout.strip() or None
    except OSError:
        return None


RECORD_VERSION = 2          # 2: adds record_version, code, tool_versions, python, output_checksums, input sha256s
CHECKSUM_MAX_BYTES = 64 * 1024 ** 2    # files larger than this get size only (no sha256) in a record
_VERSIONS = {}              # per-process cache: code version, tool versions, library versions


def sha256_file(path, max_bytes=None):
    """sha256 hex digest of a file, or None when it is missing or larger than max_bytes."""
    import hashlib
    p = Path(path)
    try:
        if max_bytes is not None and p.stat().st_size > max_bytes:
            return None
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def code_version(repo=None):
    """{commit (full), short, uncommitted_edits (bool), changed_files [...]} of the cartoagent checkout (cached
    per process), or {} when cartoagent is not run from a git checkout. Uncommitted edits are recorded, never
    refused."""
    repo = repo or paths.home()
    key = ("code", str(repo))
    if key in _VERSIONS:
        return dict(_VERSIONS[key])
    out = {}
    if repo is not None and (Path(repo) / ".git").exists():
        try:
            full = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                                  text=True).stdout.strip()
            st = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all"],
                                capture_output=True, text=True).stdout
        except OSError:
            full, st = "", ""
        if full:
            # edited tracked files, plus new files of the package itself (code that runs but is not committed);
            # other untracked files (Runbook outputs, scratch) are not code
            changed = sorted({ln[3:].split(" -> ")[-1].strip() for ln in st.splitlines()
                              if len(ln) > 3 and (not ln.startswith("??") or ln[3:].startswith("cartoagent/"))})
            out = {"commit": full, "short": full[:7], "uncommitted_edits": bool(changed), "changed_files": changed}
    _VERSIONS[key] = out
    return dict(out)


def tool_versions():
    """{punkst, spatula, pmpoint, pmtiles: version or None} (cached per process). pmtiles is asked with
    `pmtiles version` only when it ran in this process and is not set by $CARTOAGENT_PMTILES (a stand-in)."""
    out = {}
    for tool in KNOWN_TOOLS:
        key = ("tool", tool)
        if key not in _VERSIONS:
            if tool == "pmtiles" and (os.environ.get("CARTOAGENT_PMTILES") or not _ran(tool)):
                out[tool] = None          # not cached: asked once it has run
                continue
            try:
                _VERSIONS[key] = tool_version(tool)
            except (OSError, subprocess.SubprocessError):
                _VERSIONS[key] = None
        out[tool] = _VERSIONS[key]
    return out


def _ran(tool):
    """Whether `tool` ran (or would have, in dry-run) in this process's current command."""
    b = find_binary(tool)
    if not b:
        return False
    for c in _STATE["commands"]:
        try:
            if shlex.split(c)[0] == b:
                return True
        except (ValueError, IndexError):
            continue
    return False


PYTHON_LIBRARIES = ("matplotlib", "Pillow", "numpy", "pandas", "scipy")


def python_versions():
    """{python, matplotlib, Pillow, numpy, pandas, scipy: version} of this interpreter (cached per process)."""
    if "python" not in _VERSIONS:
        from importlib import metadata
        v = {"python": sys.version.split()[0]}
        for lib in PYTHON_LIBRARIES:
            try:
                v[lib] = metadata.version(lib)
            except metadata.PackageNotFoundError:
                v[lib] = None
        _VERSIONS["python"] = v
    return dict(_VERSIONS["python"])


def _add_input_checksums(obj):
    """Add sha256 (and size) to every dict in a record's inputs that names an existing local `file` (ROI outlines,
    tables) and has none yet, so a later reader can tell whether the file still is what the command read."""
    if isinstance(obj, dict):
        out = {k: _add_input_checksums(v) for k, v in obj.items()}
        f = obj.get("file")
        if isinstance(f, (str, Path)) and "sha256" not in obj and Path(f).is_file():
            out["sha256"] = sha256_file(f, CHECKSUM_MAX_BYTES)
            out["size"] = Path(f).stat().st_size
        return out
    if isinstance(obj, (list, tuple)):
        return [_add_input_checksums(v) for v in obj]
    return obj


def output_checksums(outputs):
    """[{path, sha256, size}] of the existing output files (sha256 None above CHECKSUM_MAX_BYTES)."""
    out = []
    for o in outputs or []:
        p = Path(o)
        if p.is_file():
            out.append({"path": str(o), "sha256": sha256_file(p, CHECKSUM_MAX_BYTES), "size": p.stat().st_size})
    return out


def relativize(obj, folder):
    """`obj` (a string, or lists/dicts of them) with every absolute path inside `folder` made relative to it
    ('<folder>/x' -> 'x', '<folder>' -> '.'). Used for files tracked in a Runbook (its Summary), which must not
    carry machine-specific paths."""
    import re
    roots = sorted({str(Path(folder).resolve()), str(Path(folder).absolute())}, key=len, reverse=True)
    pat = re.compile("|".join(re.escape(r) for r in roots) + r"(/|(?=[\s'\"=:,;)\]]|$))")

    def fix(v):
        if isinstance(v, str):
            return pat.sub(lambda m: "" if m.group(1) == "/" else ".", v)
        if isinstance(v, Path):
            return fix(str(v))
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [fix(x) for x in v]
        return v
    return fix(obj)


def _relative_cwd(folder):
    """cwd relative to `folder` when one contains the other (e.g. '../../..' from a Runbook to the checkout),
    else None: a path through unrelated directories would still name the machine's layout."""
    cwd, root = Path.cwd().resolve(), Path(folder).resolve()
    if cwd == root or root in cwd.parents or cwd in root.parents:
        return os.path.relpath(cwd, root)
    return None


def json_safe(obj):
    """obj with non-finite floats (NaN, inf; numpy too) replaced by None, so json.dumps writes strict JSON."""
    import math
    if isinstance(obj, dict):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    if hasattr(obj, "item") and callable(obj.item) and getattr(obj, "shape", None) == ():
        obj = obj.item()                    # numpy scalar -> Python scalar
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


def write_provenance(out_prefix, kind=None, inputs=None, outputs=None, params=None, notes=None, relative_to=None,
                     argv=None, script=None):
    """Write <out_prefix>[.<kind>].provenance.json describing how the outputs were made. relative_to: a folder
    (a Runbook) whose absolute paths are recorded relative to it, cwd included, for a file tracked there.
    argv: the command line to record (default: this `cartoagent` command); script: {path, sha256} of a custom
    script that made the outputs (cartoagent.record). Besides the original keys (record version 1) every record
    carries record_version, code (full commit, uncommitted edits and their files), tool_versions, python (library
    versions), output_checksums, and sha256 + size of every input dict naming a local `file`
    (docs/reference/display-items-format.md)."""
    if _STATE["dry_run"]:
        return None
    path = Path(f"{out_prefix}{'.' + kind if kind else ''}.provenance.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    outputs = [str(o) for o in (outputs or [])]
    rec = {
        "cartoagent_version": __version__,
        "git_commit": git_commit(),
        "argv": list(argv) if argv is not None else ["cartoagent"] + sys.argv[1:],
        "cwd": os.getcwd() if relative_to is None else _relative_cwd(relative_to),
        "time": _dt.datetime.now().isoformat(timespec="seconds"),
        "inputs": _add_input_checksums(inputs or {}),
        "outputs": outputs,
        "params": params or {},
        "external_commands": commands_run(),
        "notes": notes,
        "record_version": RECORD_VERSION,
        "code": code_version(),
        "tool_versions": tool_versions(),
        "python": python_versions(),
        "output_checksums": output_checksums(outputs),
    }
    if script is not None:
        rec["script"] = script
    dsmod = sys.modules.get("cartoagent.dataset")   # label names this command read (Names tables, draft use)
    names = dsmod.session_names_summary() if dsmod is not None else {}
    if names:
        rec["names"] = names   # {dataset: {layer: {source_counts, draft_used, n[, draft_k, tables]}}}
    mmod = sys.modules.get("cartoagent.molecules")   # genes_all checks (molecules kept, decode labels) this command ran
    ga = mmod.session_genes_all_kept() if mmod is not None else {}
    if ga:
        rec["genes_all_kept"] = ga
    if relative_to is not None:   # cwd-relative path arguments first become absolute, then folder-relative
        rec["argv"] = [str(Path(a).resolve()) if not a.startswith("-") and os.sep in a and Path(a).exists() else a
                       for a in rec["argv"]]
        rec = relativize(json.loads(json.dumps(rec, default=str)), relative_to)
    path.write_text(json.dumps(json_safe(rec), indent=2, default=str, allow_nan=False) + "\n")
    return path


def tool_version(tool):
    """Version of a tool: `git describe` of its extern/ submodule when the binary was built there (punkst,
    pmpoint and spatula have no --version), else the first line of `pmtiles version`. None if unknown."""
    b = find_binary(tool)
    if not b:
        return None
    src = Path(b).resolve().parent.parent
    if (src / ".git").exists() and src.parent.name == "extern":
        r = subprocess.run(["git", "-C", str(src), "describe", "--tags", "--always", "--dirty=-modified"],
                           capture_output=True, text=True)
        return r.stdout.strip() or None
    h = paths.home()
    recorded = h / "docker" / "tool-versions.txt" if h else None   # written by `make docker` (`git submodule status`)
    if recorded is not None and recorded.is_file():
        for line in recorded.read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == f"extern/{tool}":
                return parts[2].strip("()") if len(parts) > 2 else parts[0].lstrip("+-U")[:9]
    if tool == "pmtiles":
        try:
            r = subprocess.run([b, "version"], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return None
        text = (r.stdout or r.stderr or "").strip()
        return text.splitlines()[0][:120] if text else None
    return None
