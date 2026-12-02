"""Locate and run the external tools (punkst > spatula > pmpoint, plus go-pmtiles) and record provenance.

Binary lookup order for tool X: $CARTOAGENT_<X>, extern/<x>/bin/<x> in the checkout, then PATH. A tool that is
not found is an error that says what to run: cartoagent never downloads one, and never looks in the working folder
of a cartoagent-lite script (docs/adr/0022-cartoagent-lite-is-the-base.md; lite's own order, which ends in a
download, is in cartoagent_lite/punkst_run.py). $CARTOAGENT_PUNKST is the one name both packages read.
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

_STATE = {"dry_run": False, "threads": None, "commands": [], "argv": None}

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


def set_invoked_argv(argv):
    """Set the command line that records written from now on carry (cli.invoke: the argv it was given, with
    'cartoagent' first), or None for the command line of this process. Returns the previous value, which the
    caller puts back when its command ends. Not touched by configure()."""
    previous = _STATE["argv"]
    _STATE["argv"] = list(argv) if argv is not None else None
    return previous


def command_line():
    """The cartoagent command line a record carries: the argv of the command running through cli.invoke, else
    the command line of this process (a `cartoagent` run from the shell)."""
    if _STATE["argv"] is not None:
        return list(_STATE["argv"])
    return ["cartoagent"] + sys.argv[1:]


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


# The punkst sub-commands cartoagent runs. punkst has no --version, so `cartoagent doctor` asks an installed punkst
# for each of them (`punkst <sub-command> --help`) and names the ones it lacks, and says when the punkst is older
# than v0.1.5 (`punkst_old`).
PUNKST_SUBCOMMANDS = ("export-pmtiles", "draw-pixel-factors", "draw-pixel-features", "draw-lowres-factors",
                      "de-chisq", "multi-conditional-de-pixel", "conditional-de-region-pixel", "tile-op",
                      "pts2tiles", "tiles2hex", "topic-model", "lda-transform")


def punkst_lacks(path=None, subcommands=PUNKST_SUBCOMMANDS):
    """The sub-commands of `subcommands` that the punkst at `path` (default: the one found) does not have, by
    cartoagent_lite.punkst_run.missing_subcommands; [] when there is no punkst or the path is not a program."""
    path = path or find_binary("punkst")
    if not path or not (os.path.isfile(path) and os.access(path, os.X_OK)):
        return []
    from cartoagent import lite
    return lite.load("punkst_run", needs=("missing_subcommands",)).missing_subcommands(path, subcommands)


def punkst_old(path=None):
    """True when the punkst at `path` (default: the one found) is older than v0.1.5, which writes label columns
    empty for whole tiles (cartoagent_lite.punkst_run.keeps_labels: it exports a three-molecule file of lite's);
    False when there is no punkst or the path is not a program."""
    path = path or find_binary("punkst")
    if not path or not (os.path.isfile(path) and os.access(path, os.X_OK)):
        return False
    from cartoagent import lite
    return not lite.load("punkst_run", needs=("keeps_labels",)).keeps_labels(path)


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


def plan(step):
    """Dry run only: list a step that runs no outside program (a read made in Python) among the planned commands,
    as a line starting with '# ', and print it. Outside a dry run nothing is listed: `external_commands` of a
    Record holds programs that ran."""
    if _STATE["dry_run"]:
        line = "# " + str(step)
        _STATE["commands"].append(line)
        print(line, file=sys.stderr)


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


def is_file(path, exists=False):
    """Whether the text `path` names a file here (exists=True: anything at all). Safe for any text: an option
    value that only looks like a path (a long --genes list with a '/' in a theme name, a NUL) names none, where
    the file system would raise "File name too long"."""
    try:
        return os.path.exists(path) if exists else os.path.isfile(path)
    except (OSError, ValueError, TypeError):
        return False


def _is_dir(path):
    try:
        return os.path.isdir(path)
    except (OSError, ValueError, TypeError):
        return False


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
    refused. For the checkout itself (no `repo` given) it also holds `lite`: {commit, uncommitted_edits} of the
    cartoagent-lite code in use (its own git checkout, the lite/ submodule), which draws some figures."""
    if repo is None:
        home = paths.home()
        if home is None:
            return {}
        out = code_version(home)
        lite = _lite_version()
        if out and lite:
            out["lite"] = lite
        return out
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
                              if len(ln) > 3 and (not ln.startswith("??")
                                                    or ln[3:].startswith(("cartoagent/", "cartoagent_lite/")))})
            out = {"commit": full, "short": full[:7], "uncommitted_edits": bool(changed), "changed_files": changed}
    _VERSIONS[key] = out
    return dict(out)


def _lite_version():
    """{commit, uncommitted_edits} of the cartoagent-lite folder in use when it is a git checkout, else {}."""
    key = ("lite",)
    if key not in _VERSIONS:
        from cartoagent import lite
        f = lite.folder()
        v = code_version(f) if f is not None and (Path(f) / ".git").exists() else {}
        _VERSIONS[key] = {"commit": v["commit"], "uncommitted_edits": v["uncommitted_edits"]} if v else {}
    return dict(_VERSIONS[key])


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
        if isinstance(f, (str, Path)) and "sha256" not in obj and is_file(f):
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
        if is_file(p):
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


CACHE_MARK, TMP_MARK, CHECKOUT_MARK, HOME_MARK = "<cache>", "<tmp>", "<checkout>", "<user-home>"
# Keys of a Record that hold what the user typed and what was read and written. In a notebook step a path there
# that is outside the Runbook stays as typed (the notebook's run file finds the files a step read through it),
# except a path in the cache or a program path.
_TYPED_KEYS = ("argv", "inputs", "outputs", "output_checksums", "script", "step", "names")


def in_notebook_step():
    """True in the process of one step of a notebook: the cell helper (cartoagent.nb) sets
    $CARTOAGENT_RECORD_ROOT, the Runbook folder, for the process it starts."""
    return bool(os.environ.get("CARTOAGENT_RECORD_ROOT"))


def _local_dataset_folders():
    """{folder: '<dataset:NAME>'} of the local Datasets this command opened: the Run directory, or the folder of
    the Catalog, as it is on this machine (also behind a link, as the tools are given it). NAME is the Alias,
    else the Dataset id."""
    dsmod = sys.modules.get("cartoagent.dataset")
    out = {}
    for ds in (getattr(dsmod, "_SESSION", None) or {}).get("opened") or []:
        try:
            if getattr(ds, "remote", True):
                continue
            mark = f"<dataset:{ds.alias or ds.id}>"
            root = Path(getattr(ds, "run_root", None) or Path(ds.catalog_url).parent)
            out.setdefault(str(root), mark)
            sample = Path(ds.sample_catalog_url()).parent       # a Sample kept outside that folder
            if root.resolve() != sample.resolve() and root.resolve() not in sample.resolve().parents:
                out.setdefault(str(sample), mark)
        except Exception:   # noqa: BLE001 - a Dataset that cannot say where it is: its paths stay as they are
            continue
    return out


def mask_machine_paths(obj, folder=None, internal=True, datasets=False):
    """`obj` (a string, or lists/dicts of them) without the absolute paths of this machine, for a file a notebook
    step writes into a tracked folder. A path inside `folder` (the Runbook) becomes relative to it; the path of
    an external tool or of this Python becomes the program's name (`pmtiles`, `python`); the cache folder
    becomes `<cache>`. With `internal` also: the temporary folders become `<tmp>`, the rest of the checkout
    `<checkout>` and of the user's home folder `<user-home>`. With `datasets` also: the folder of a local Dataset
    this command opened becomes `<dataset:NAME>` (the Alias, else the id), for the commands the tools were run
    with; the Record's `inputs.dataset` says which folder that is. A path is replaced only where it starts a
    word."""
    import re
    import tempfile
    if folder is not None:
        obj = relativize(obj, folder)
    subs = {}

    def add(p, to, is_file=False):
        if p:
            for s in (str(Path(p).absolute()), str(Path(p).resolve())):
                if s != "/":
                    subs.setdefault(s, (to, is_file))

    for tool in KNOWN_TOOLS:
        add(find_binary(tool), tool, True)
    add(sys.executable, "python", True)
    add(paths.cache_dir(), CACHE_MARK)
    if datasets:
        for f, mark in _local_dataset_folders().items():
            add(f, mark)
    if internal:
        for t in (tempfile.gettempdir(), "/tmp", "/var/tmp"):
            add(t, TMP_MARK)
        add(paths.home(), CHECKOUT_MARK)
        add(Path.home(), HOME_MARK)
    pat = re.compile(r"(?<![\w.~/-])(" + "|".join(re.escape(s) for s in sorted(subs, key=len, reverse=True))
                     + r")(/|(?=[\s'\"=:,;)\]>]|$))")

    def sub(m):
        to, is_file = subs[m.group(1)]
        return m.group(0) if is_file and m.group(2) else to + m.group(2)

    def fix(v):
        if isinstance(v, str):
            return pat.sub(sub, v)
        if isinstance(v, Path):
            return fix(str(v))
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [fix(x) for x in v]
        return v
    return fix(obj)


def unmask_machine_path(p):
    """A path that mask_machine_paths wrote (`<cache>/...`, `<tmp>/...`, `<checkout>/...`, `<user-home>/...`) as the
    path on this machine; any other text comes back unchanged."""
    import tempfile
    s = str(p)
    for mark, real in ((CACHE_MARK, paths.cache_dir), (TMP_MARK, tempfile.gettempdir), (CHECKOUT_MARK, paths.home),
                       (HOME_MARK, Path.home)):
        if s == mark or s.startswith(mark + "/"):
            base = real()
            return str(Path(base)) + s[len(mark):] if base else s
    return s


def machine_paths_left(obj):
    """The absolute paths of this machine still in `obj` (strings, or lists/dicts of them): any text holding the
    home folder or the checkout, and any word that starts with `/` (also after `-I` or `file://`) whose first
    folder exists here (`/Volumes/x`, `/scratch/me/x`, `/tmp/x`). Used to say so when a notebook step's Record keeps such a path."""
    import re
    known = [str(Path(p).resolve()) for p in (Path.home(), paths.home()) if p]
    known += [str(Path(p).absolute()) for p in (Path.home(), paths.home()) if p]
    word = re.compile(r"(?:^|(?<=[\s'\"=(\[,])|(?<=-[A-Za-z])|(?<=://))(/[^\s'\"=:,;)\]]+)")
    found = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, str):
            hits = [m.group(1) for m in word.finditer(v)
                    if len(Path(m.group(1)).parts) > 2 and _is_dir(os.path.join("/", Path(m.group(1)).parts[1]))]
            if not hits and any(k != "/" and k in v for k in known):
                hits = [v]
            found.extend(h for h in hits if h not in found)
    walk(obj)
    return found


def _relative_cwd(folder):
    """cwd relative to `folder` when one contains the other (e.g. '../../..' from a Runbook to the checkout),
    else None: a path through unrelated directories would still name the machine's layout."""
    cwd, root = Path.cwd().resolve(), Path(folder).resolve()
    if cwd == root or root in cwd.parents or cwd in root.parents:
        return os.path.relpath(cwd, root)
    return None


def _in_runbook(path, root):
    """The absolute path of a file as a Record names it before its paths are made relative to the folder
    `root`. In a Runbook of the notebook layout it is spelled the one way every recorded path is spelled
    (cartoagent.notebook.layout.runbook_rel): a file of a unit's cache at its real place,
    <runbook>/cache/<unit path>/..., whether the path came through the unit's link or not. Anywhere else: the
    path with its links followed."""
    from cartoagent.notebook import layout
    root = Path(root).resolve()
    if not layout.is_notebook_layout(root):
        return str(Path(path).resolve())
    rel = layout.runbook_rel(root, os.path.abspath(str(path)))
    return rel if rel.startswith("/") else str(root / rel)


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
    argv: the command line to record (default: command_line()); script: {path, sha256} of a custom
    script that made the outputs (cartoagent.record). Besides the original keys (record version 1) every record
    carries record_version, code (full commit, uncommitted edits and their files), tool_versions, python (library
    versions), output_checksums, and sha256 + size of every input dict naming a local `file`
    (docs/reference/display-items-format.md).

    The Record of a notebook step (written with $CARTOAGENT_RECORD_ROOT set) has paths of two kinds. Relative
    to the Runbook: its outputs, the script, cwd, an argument that is an existing path with a slash in it, and
    any path that was absolute. Among these a file of a unit's cache is named at its real place,
    `cache/<unit path>/...`, as in the run file (`_in_runbook`). As typed, relative to the unit folder (the Record's cwd): `--out`, a
    `name=path` value, an argument without a slash, and a relative `file` under inputs. To know which files a
    step read and wrote, read the notebook's run file (cartoagent.notebook.runfile), not the Record. Such a
    Record holds no path of the checkout's cache, temporary folders or programs (mask_machine_paths): programs
    by name, the cache as `<cache>/...`, temporary folders as `<tmp>/...`; in `external_commands` a file of a
    local Dataset is `<dataset:NAME>/...` (the folder an Alias `local:` leads to may be on another disk, which
    the tools are given by its real path). It is not free of every absolute
    path: a file outside the Runbook that the user typed or the command read (argv, inputs) keeps its path,
    unless it is in the cache, and a path glued to other text (`-I/dir`, `file:///dir`) is not recognised. When
    such a path stays, the command warns (the warning shows in the cell), naming the keys, not the paths."""
    if _STATE["dry_run"]:
        return None
    from cartoagent import figspec
    inputs, params = figspec.for_record(inputs, params)     # params.spec, inputs.spec: only with spec options
    path = Path(f"{out_prefix}{'.' + kind if kind else ''}.provenance.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    outputs = [str(o) for o in (outputs or [])]
    # A step of a notebook (cartoagent.nb sets these three for the process of one step): the Record is written
    # relative to the Runbook, says which step made it, and its path is added to the step's list of Records.
    step_root = os.environ.get("CARTOAGENT_RECORD_ROOT") if relative_to is None else None
    if step_root:
        relative_to = step_root
        outputs = [_in_runbook(o, step_root) for o in outputs]  # then every output is relative to the Runbook
    step = None
    if os.environ.get("CARTOAGENT_STEP"):
        try:
            step = json.loads(os.environ["CARTOAGENT_STEP"])
        except ValueError:
            log.warning("CARTOAGENT_STEP is not JSON; the Record does not name its step")
    rec = {
        "cartoagent_version": __version__,
        "git_commit": git_commit(),
        "argv": list(argv) if argv is not None else command_line(),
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
    if step is not None:
        rec["step"] = step          # {notebook, key, cell_sha256, reads}
    dsmod = sys.modules.get("cartoagent.dataset")   # label names this command read (Names tables, draft use)
    names = dsmod.session_names_summary() if dsmod is not None else {}
    if names:
        rec["names"] = names   # {dataset: {layer: {source_counts, draft_used, n[, draft_k, tables]}}}
    mmod = sys.modules.get("cartoagent.molecules")   # genes_all checks (molecules kept, decode labels) this command ran
    ga = mmod.session_genes_all_kept() if mmod is not None else {}
    if ga:
        rec["genes_all_kept"] = ga
    if relative_to is not None:   # cwd-relative path arguments first become absolute, then folder-relative
        rec["argv"] = [_in_runbook(a, relative_to) if not a.startswith("-") and os.sep in a and is_file(a, True)
                       else a for a in rec["argv"]]
        rec = relativize(json.loads(json.dumps(rec, default=str)), relative_to)
        if in_notebook_step():      # the Record sits beside tracked results: no path of this machine in it
            rec = {k: mask_machine_paths(v, internal=k not in _TYPED_KEYS, datasets=k == "external_commands")
                   for k, v in rec.items()}
            left = {k: machine_paths_left(v) for k, v in rec.items()}
            left = {k: v for k, v in left.items() if v}
            if left:
                log.warning("the Record %s keeps %d path(s) of this machine (under %s): this step names a file "
                            "outside the Runbook, so the Record is not the same on another machine",
                            path.name, sum(len(v) for v in left.values()), ", ".join(sorted(left)))
    path.write_text(json.dumps(json_safe(rec), indent=2, default=str, allow_nan=False) + "\n")
    step_log = os.environ.get("CARTOAGENT_STEP_LOG")
    if step_log:
        try:
            with open(step_log, "a") as fh:
                fh.write(str(path.resolve()) + "\n")
        except OSError as e:
            log.warning("cannot append to CARTOAGENT_STEP_LOG=%s: %s", step_log, e)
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
