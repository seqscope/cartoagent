"""`cartoagent` command dispatcher.

Every module in cartoagent/commands/ that defines `register(subparsers)` is picked up automatically, so a new
command never edits this file. `register` adds one subparser (or a group with its own subcommands) and sets
`func=<callable(args) -> dict | None>` via `set_defaults`.

Result contract (what agents, the Lambda handler and `--json` rely on):
- a command returns a dict (its result data) or None, and writes human-readable text with `echo()`;
- with `--json`, stdout carries exactly one JSON object and everything else goes to stderr:
  {"ok": true, "command": "runbook new", "exit_code": 0, "result": {...}, "warnings": [...]}
  {"ok": false, "command": ..., "exit_code": 3, "error": "AmbiguousError", "message": ..., "choices": [...]}
  a failing command may add "result" too (e.g. the full issue lists of a failed check: set `err.result = {...}`);
  a command that read label names adds "names": {"<dataset>": {layer: {source_counts, draft_used, ...}}};
  a command that checked a genes_all.pmtiles adds "genes_all_kept": {"<dataset>/<sample>": {kept, ...}};
- exit codes: 0 ok, 1 internal error (an unexpected exception: a bug), 2 usage, 3 ambiguous (ask the user),
  4 user-fixable, 5 external tool failure.
"""

import argparse
import importlib
import json
import logging
import os
import pkgutil
import shlex
import sys

from cartoagent import __version__, figspec, tools
from cartoagent.errors import AmbiguousError, CartoagentError

log = logging.getLogger("cartoagent")

_OUT = {"json": False}


def echo(text=""):
    """Human-readable output: stdout normally, stderr under --json (stdout is reserved for the JSON result)."""
    print(text, file=sys.stderr if _OUT["json"] else sys.stdout)


def json_mode():
    return _OUT["json"]


def stripped(s):
    """argparse type: strip surrounding whitespace (zsh does not word-split "$VAR", so ' x' reaches argparse)."""
    return s.strip()


def add_dataset_args(p, model=True, roi=True, positional=False, required=True, cell_model=True, names=True):
    """Shared options for commands that read a Dataset (open it with dataset.open_from_args(args)).
    positional=True also accepts the Dataset as the first positional argument (e.g. `cartoagent info ID`).
    required=False makes --dataset optional (e.g. `plot`, where a Dataset only supplies names and colours).
    cell_model=False / names=False leave out --cell-model / --names and --draft-names, for a command that reads
    neither cells nor Factor names."""
    g = p.add_argument_group("dataset")
    ref_help = ("Dataset: an Alias of the active Runbook, a CartoStore Dataset or Multi-sample dataset id, a local "
                "catalog.yaml / multi-catalog.yaml (or its directory), a local cartloader Run directory (fic/ and "
                "cartl/; its FICTURE2 output is read directly), or an s3:// / https:// Catalog URL")
    if positional:
        g.add_argument("dataset_pos", nargs="?", metavar="DATASET", type=stripped, help=ref_help)
    g.add_argument("--dataset", "-d", required=required and not positional, type=stripped,
                   help=ref_help if not positional else "the Dataset, as an option (same forms as DATASET)")
    g.add_argument("--sample", "-s", type=stripped,
                   help="Sample of a Multi-sample dataset: its key in multi-catalog.yaml or its own Dataset id "
                        "(required when there are several)")
    g.add_argument("--runbook", type=stripped, default=None,
                   help="Runbook whose Aliases (runbook.yaml `datasets:`) name Datasets (default: "
                        "$CARTOAGENT_RUNBOOK, or the Runbook an --out path lies in, else the Runbook the current "
                        "folder lies in)")
    if model:
        g.add_argument("--model", "-m", type=stripped,
                       help="model id, any spelling (t12-f48, t12_f48); required when the Dataset has several")
    if model and cell_model:
        g.add_argument("--cell-model", type=stripped, default=None,
                       help="cell (segmentation) model whose cells/boundaries to use, e.g. xeniumranger or "
                            "cartloader; required when the Sample has several")
    if names:
        _add_names_args(g)
    if roi:
        g.add_argument("--roi", "-r", action="append", default=[],
                       help="ROI geojson (CartoScope export, Feature, FeatureCollection or plain "
                            "geometry). Repeatable. Omit for the whole sample.")
    return g


def _add_names_args(g):
    g.add_argument("--names", action="append", default=[], metavar="LAYER:TSV", type=stripped,
                   help="Names table (K name status ...) for a layer, e.g. t12-f48:names/kid.t12-f48.tsv; it "
                        "overrides the Runbook's names and the Catalog's. Approved rows apply; draft rows only with "
                        "--draft-names; rejected rows never. Repeatable")
    g.add_argument("--draft-names", action="store_true",
                   help="also apply the DRAFT rows of the Runbook's Names tables (and of --names). Outputs and "
                        "captions must then say 'draft names'")


def add_output_args(p, required=True):
    p.add_argument("--out", "-o", required=required,
                   help="output prefix (e.g. personal/<name>/common/01-regions/cache/glom). Parent dirs are created.")
    return p


def add_group(subparsers, name, help, description=None):
    """A command group (`cartoagent <name> <sub>`): returns its sub-subparsers. Without a subcommand: help, exit 2."""
    p = subparsers.add_parser(name, help=help, description=description or help)
    sub = p.add_subparsers(dest=f"{name}_command", metavar="<subcommand>")

    def _no_sub(args):
        p.print_help(sys.stderr)
        raise _UsageExit()

    p.set_defaults(func=_no_sub)
    return sub


class _UsageExit(Exception):
    pass


def _discover(subparsers):
    import cartoagent.commands as pkg
    for mod in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda m: m.name):
        if mod.name.startswith("_"):
            continue
        module = importlib.import_module(f"cartoagent.commands.{mod.name}")
        if hasattr(module, "register"):
            module.register(subparsers)


class _Parser(argparse.ArgumentParser):
    """The parser of every command and subcommand (argparse makes subparsers of the same class). When an option
    is given without the value it needs (`info --genes`), the usage error also says what the option takes: its
    help text, which names the form that is expected."""

    def error(self, message):
        self.exit(2, f"{self.format_usage()}{self.prog}: error: {message}\n{self._what_it_takes(message)}")

    def _what_it_takes(self, message):
        try:
            if not message.startswith("argument ") or ": expected " not in message:
                return ""
            name = message[len("argument "):].split(": expected ", 1)[0]
            for action in self._actions:
                if action.help and action.help is not argparse.SUPPRESS and name in (
                        "/".join(action.option_strings), action.metavar, action.dest):
                    takes = " ".join(self._get_formatter()._expand_help(action).split())
                    return f"{name} needs a value after it. It takes: {takes}\n"
        except Exception:   # noqa: BLE001 - the plain usage error is still printed
            pass
        return ""


def build_parser():
    parser = _Parser(
        prog="cartoagent",
        description="cartoagent: analyse spatial-omics Datasets deployed in the CartoScope ecosystem "
                    "(punkst > spatula > pmpoint, plus go-pmtiles)",
    )
    parser.add_argument("--version", action="version", version=f"cartoagent {__version__}")
    parser.add_argument("--json", action="store_true",
                        help="print exactly one JSON result object on stdout (human-readable text goes to stderr)")
    parser.add_argument("-v", "--verbose", action="count", default=0,
                        help="-v: log external tool commands; -vv: debug")
    parser.add_argument("--dry-run", action="store_true",
                        help="print external tool commands instead of running them")
    parser.add_argument("--threads", "-t", type=int, default=None,
                        help="threads for external tools (default: CARTOAGENT_THREADS or 8)")
    parser.add_argument("--no-pages", action="store_true",
                        help="do not bring the Runbook's pages (index.html, prompt.html) up to date when this "
                             "command ends; write them later with `cartoagent runbook index`. The same as "
                             "CARTOAGENT_PAGES=off in the environment")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    _discover(subparsers)
    figspec.add_options(parser)     # --spec, --set, --text, --dump-spec, --list-texts on every figure command
    return parser


def _cannot_write(e):
    """The plain sentence for an OSError that says a folder or file may not be written (a read-only file system,
    no permission); None for any other OSError. A coding agent that runs commands in a sandbox, or a folder
    mounted read-only on a cluster, gives this: it is the user's setting to change, not a fault of cartoagent."""
    import errno
    if e.errno not in (errno.EROFS, errno.EACCES, errno.EPERM) or not e.filename:
        return None
    from cartoagent import paths
    target = str(e.filename)
    why = "the file system is read-only" if e.errno == errno.EROFS else "permission was refused"
    said = f"cannot write {target}: {why}. Nothing is wrong with the command"
    ws = paths.workspace_dir()
    if ws is not None and target.startswith(str(ws)):
        said += (f"; the Workspace ({ws}) cannot be written from this shell. If your coding tool runs commands in "
                 "a sandbox, allow it to write that folder; if the folder has another path that can be written "
                 "(on a cluster, the same storage is often mounted read-only under one path and writable under "
                 "another), set CARTOAGENT_WORKSPACE to that path. `cartoagent doctor` shows which folders can "
                 "be written")
    else:
        said += ("; if your coding tool runs commands in a sandbox, allow it to write that folder. `cartoagent "
                 "doctor` shows which folders can be written")
    return said


def _command_name(args):
    name = getattr(args, "command", None)
    sub = getattr(args, f"{name}_command", None) if name else None
    return " ".join(x for x in (name, sub) if x)


NOTE = "note"     # log.warning(text, extra={NOTE: True}): printed as it is, kept in `warnings` of --json
LOG_FORMAT = "[cartoagent %(levelname)s] %(message)s"


class _Format(logging.Formatter):
    """`[cartoagent WARNING] text` for every line but a note: a line that is good to know and asks nothing (which
    folder a command works on) is printed as it is. It is logged as a warning, so --json keeps it in `warnings`."""

    def format(self, record):
        if getattr(record, NOTE, False):
            return record.getMessage()
        return super().format(record)


def note(text):
    """Say one note: plain text on stderr, with no level in front, and an entry of `warnings` under --json."""
    log.warning("%s", text, extra={NOTE: True})


class _WarningCollector(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def _log_command(argv):
    """Append the shell-quoted command line to $CARTOAGENT_CMDLOG, if set."""
    path = os.environ.get("CARTOAGENT_CMDLOG")
    if not path:
        return
    try:
        with open(path, "a") as fh:
            fh.write(shlex.join(["cartoagent"] + list(argv)) + "\n")
    except OSError as e:
        log.warning("cannot append to CARTOAGENT_CMDLOG=%s: %s", path, e)


# ---------------------------------------------------------------- the pages of a Runbook, after a command
#
# The commands that change what the pages of a Runbook list (index.html, prompt.html and the first cell of the
# Report notebook). When one of them ends, the pages are brought up to date (`pages.write.refresh_after`), under
# these rules: only for the outermost command of this process and never for a command that a notebook step runs;
# never with --dry-run; only after exit 0, or after a failed `notebook run`, `figures add` or `figures verify`; only when the
# Runbook already has its Front page; never with CARTOAGENT_PAGES=off. A failure is one warning line and changes
# neither the exit code nor the result; a page of an earlier version that is taken away gets one log line.
# `runbook new | share | commit | promote` and `report export` write the
# pages themselves, at the right moment inside their own work (cartoagent/runbook.py, report/export.py).
PAGE_COMMANDS = frozenset({
    "notebook new", "notebook run", "notebook backup",
    "figures add", "figures remove", "figures rename", "figures accept", "figures verify", "figures refresh",
    "report recheck", "report convert",
    "annotate apply", "names approve", "roi review merge",
})
# (a `notebook run` that stops at a cell has still run the cells before it, so what the pages show may have changed;
# `figures add` that asks (exit 3) and `figures verify` that finds a difference (exit 4) have written item.json, and
# the Front page says while a display item waits to be accepted)
PAGE_COMMANDS_AFTER_FAILURE = frozenset({"notebook run", "figures add", "figures verify"})
_STEP_ENV = ("CARTOAGENT_STEP", "CARTOAGENT_NOTEBOOK")    # set for what a notebook session runs (notebook/__init__)
_DEPTH = {"n": 0}                                         # calls of invoke() that have not ended yet


def _full_command_name(args):
    """The command with every level of subcommand: `roi review merge`, where `_command_name` gives `roi review`."""
    words = []
    name = getattr(args, "command", None)
    while name:
        words.append(name)
        name = getattr(args, f"{name}_command", None)
    return " ".join(words)


def _runbook_above(path):
    """The Runbook folder a path lies in (the nearest folder above it that holds runbook.yaml), or None."""
    from pathlib import Path
    try:
        p = Path(os.path.expanduser(str(path))).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    for d in [p] + list(p.parents):
        if (d / "runbook.yaml").is_file():
            return d
    return None


def _path_texts(value):
    """Every text inside a value (a text, a path, a list or a dict of them) that could name a file."""
    if isinstance(value, os.PathLike):
        yield os.fspath(value)
    elif isinstance(value, str):
        if value and "\n" not in value and len(value) < 1024:
            yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _path_texts(v)
    elif isinstance(value, (list, tuple)):
        for v in value[:50]:
            yield from _path_texts(v)


def _pages_root(args, result):
    """The Runbook folder a command worked on, or None: --runbook (or --manifest, or $CARTOAGENT_RUNBOOK), else
    the Runbook that a file the command names in its result lies in, else one named in its arguments, else the
    Runbook the current folder lies in."""
    from pathlib import Path
    manifest = getattr(args, "manifest", None)
    if manifest:
        found = _runbook_above(Path(str(manifest)).parent)
        if found is not None:
            return found
    name = getattr(args, "runbook", None) or os.environ.get("CARTOAGENT_RUNBOOK")
    if name:
        if (Path(str(name)) / "runbook.yaml").is_file():
            return Path(str(name)).resolve()
        try:
            from cartoagent import runbook as rbmod
            return Path(rbmod.find(str(name).strip())[1]).resolve()
        except CartoagentError:
            pass
    own = {k: v for k, v in vars(args).items() if k not in ("func", "command", "runbook", "manifest")}
    for source in (result if isinstance(result, dict) else None, own):
        for text in _path_texts(source or {}):
            full = os.path.expanduser(text)
            # a file that is there, or one about to be written into a folder that is there (--out PREFIX)
            if os.path.exists(full) or (os.path.isabs(full) and os.path.isdir(os.path.dirname(full))):
                found = _runbook_above(text)
                if found is not None:
                    return found
    return _runbook_above(Path.cwd())


def _pages_after(args, result, failed=False):
    """Bring the pages of the Runbook up to date at the end of a command (the rules are above PAGE_COMMANDS).
    Never raises. A failure is logged as one warning, which is also how it gets into the `warnings` of --json."""
    try:
        if _DEPTH["n"] != 1 or any(os.environ.get(v) for v in _STEP_ENV):
            return
        command = _full_command_name(args)
        if command not in (PAGE_COMMANDS_AFTER_FAILURE if failed else PAGE_COMMANDS):
            return
        if tools.is_dry_run() or any(v is True for k, v in vars(args).items() if k.startswith("dry_run")):
            return
        if command == "notebook backup" and not getattr(args, "restore", None):
            return                              # a copy made for safety changes nothing the pages list
        from cartoagent.pages import write as pages_write
        if not pages_write.pages_wanted():
            return
        root = _pages_root(args, result)
        if root is None:
            return
        res = pages_write.refresh_after(command, root)
        pages_write.say_removed(res.get("removed"))
        warning = res.get("warning")
    except Exception as e:   # noqa: BLE001 - a page never fails a command
        warning = f"the pages were not updated: {type(e).__name__}: {e}"
    if warning:
        log.warning("%s", warning)


def invoke(argv=None):
    """Parse and run one command. Returns (exit_code, payload) where payload is the --json object.
    One command at a time per process: a call may sit inside another (the outer command's settings are put back
    when the inner one ends), but two calls that overlap in time (two threads) are not supported, because the
    command line for records, tools.configure and the logging setup are process-wide."""
    _DEPTH["n"] += 1
    outer_json = _OUT.get("json")
    try:
        return _invoke(argv)
    finally:
        _DEPTH["n"] -= 1
        if _DEPTH["n"] > 0:
            _OUT["json"] = outer_json   # a command run inside another does not change how the outer one prints


def _invoke(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        parser = build_parser()
    except CartoagentError as e:          # cartoagent-lite cannot be imported (cartoagent/lite.py says what to run)
        _OUT["json"] = "--json" in argv
        print(f"cartoagent: {e}", file=sys.stderr)
        return e.exit_code, {"ok": False, "command": None, "exit_code": e.exit_code, "error": type(e).__name__,
                             "message": str(e)}
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # argparse: --help / --version (0) or usage error (2)
        code = e.code if isinstance(e.code, int) else 2
        _OUT["json"] = "--json" in argv and code != 0
        return code, {"ok": code == 0, "command": None, "exit_code": code,
                      "error": None if code == 0 else "UsageError", "message": None if code == 0 else "usage error"}
    _OUT["json"] = bool(args.json)
    pages_before = os.environ.get("CARTOAGENT_PAGES")
    if getattr(args, "no_pages", False):
        os.environ["CARTOAGENT_PAGES"] = "off"      # read by pages.write.pages_wanted, also in a notebook session
    if _DEPTH["n"] <= 1:
        rbmod = sys.modules.get("cartoagent.runbook")
        if rbmod is not None:
            rbmod.new_command()     # a line that is said once for each command (which folder a name led to)
    _log_command(argv)
    level = logging.WARNING - 10 * min(args.verbose + 1, 2)  # default INFO, -v DEBUG
    logging.basicConfig(level=level, format=LOG_FORMAT, stream=sys.stderr, force=True)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(_Format(LOG_FORMAT))
    collector = _WarningCollector()
    log.addHandler(collector)
    tools.configure(dry_run=args.dry_run, threads=args.threads)
    command = _command_name(args)
    dsmod = sys.modules.get("cartoagent.dataset")   # loaded by every command that reads a Dataset
    if dsmod is not None:
        if hasattr(args, "draft_names"):   # cli.add_dataset_args: --names / --draft-names for every Dataset opened
            dsmod.configure_session(getattr(args, "names", None), args.draft_names)
        else:
            dsmod.reset_session()
    # records carry the argv given here, not the command line of the host process (a notebook kernel, Lambda, tests)
    host_argv = tools.set_invoked_argv(["cartoagent"] + argv)
    try:
        if not getattr(args, "func", None):
            parser.print_help(sys.stderr)
            return 2, {"ok": False, "command": None, "exit_code": 2, "error": "UsageError",
                       "message": "no command given"}
        try:
            result = figspec.run(parser, args, argv)    # args.func(args), with the figure spec options if given
        except _UsageExit:
            return 2, {"ok": False, "command": command, "exit_code": 2, "error": "UsageError",
                       "message": f"'{command}' needs a subcommand"}
        except CartoagentError as e:
            log.error("%s: %s", type(e).__name__, e)
            if e.exit_code != 2:                # a usage error ran nothing
                _pages_after(args, getattr(e, "result", None), failed=True)
            payload = {"ok": False, "command": command, "exit_code": e.exit_code, "error": type(e).__name__,
                       "message": str(e), "warnings": collector.messages}
            if isinstance(e, AmbiguousError) and e.choices is not None:
                payload["choices"] = e.choices
            if isinstance(getattr(e, "result", None), dict):   # a failed check can still return its full lists
                payload["result"] = e.result
            _add_genes_all_kept(payload)   # an exit 4 over an incomplete genes_all carries the measured fractions
            return e.exit_code, payload
        except OSError as e:
            said = _cannot_write(e)
            if said is None:
                log.error("internal error: %s: %s (a cartoagent bug or an unexpected input; -vv for the traceback)",
                          type(e).__name__, e)
                log.debug("traceback", exc_info=True)
                return 1, {"ok": False, "command": command, "exit_code": 1, "error": type(e).__name__,
                           "message": str(e), "warnings": collector.messages}
            log.error("%s", said)
            log.debug("traceback", exc_info=True)
            return 4, {"ok": False, "command": command, "exit_code": 4, "error": "CannotWrite", "message": said,
                       "warnings": collector.messages}
        except Exception as e:   # noqa: BLE001 - an internal error still yields one JSON object (exit 1)
            log.error("internal error: %s: %s (a cartoagent bug or an unexpected input; -vv for the traceback)",
                      type(e).__name__, e)
            log.debug("traceback", exc_info=True)
            return 1, {"ok": False, "command": command, "exit_code": 1, "error": type(e).__name__,
                       "message": str(e), "warnings": collector.messages}
        code = 0
        if isinstance(result, int):  # legacy: a bare exit code
            code, result = result, None
        if code == 0:
            _pages_after(args, result)
        payload = {"ok": code == 0, "command": command, "exit_code": code, "result": result or {},
                   "warnings": collector.messages}
        names = dsmod.session_names_summary() if dsmod is not None else {}
        if names:
            payload["names"] = names
        _add_genes_all_kept(payload)
        return code, payload
    finally:
        if dsmod is not None:
            dsmod.reset_session()
        log.removeHandler(collector)
        tools.set_invoked_argv(host_argv)
        tools.configure()   # a --dry-run must not leak into later in-process calls (tests, a warm Lambda)
        if getattr(args, "no_pages", False):        # nor a --no-pages
            if pages_before is None:
                os.environ.pop("CARTOAGENT_PAGES", None)
            else:
                os.environ["CARTOAGENT_PAGES"] = pages_before


def _add_genes_all_kept(payload):
    """Add the genes_all checks of this command (molecules kept, decode labels) to a --json payload, when any ran."""
    mmod = sys.modules.get("cartoagent.molecules")
    ga = mmod.session_genes_all_kept() if mmod is not None else {}
    if ga:
        payload["genes_all_kept"] = ga   # {'<dataset>/<sample>': {kept, decode_labelled, decode_kept, ...}}


def _folder_usable(folder):
    """Whether a program could keep its files in `folder`: it is a writable folder, or it is not there yet and
    could be made (the nearest folder above it that exists is writable). Nothing is created."""
    p = folder
    while not p.exists():
        if p.parent == p:
            return False
        p = p.parent
    return p.is_dir() and os.access(p, os.W_OK | os.X_OK)


def _default_config_folders():
    """{variable: the folders the program uses when the variable is not set}, for matplotlib and IPython. Both
    keep them under the home folder; matplotlib on Linux follows XDG_CONFIG_HOME and XDG_CACHE_HOME."""
    from pathlib import Path
    home = Path.home()
    if sys.platform.startswith(("linux", "freebsd")):
        mpl = [Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "matplotlib",
               Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / "matplotlib"]
    else:
        mpl = [home / ".matplotlib"]
    return {"MPLCONFIGDIR": mpl, "IPYTHONDIR": [home / ".ipython"]}


def use_writable_config_folders():
    """Where the home folder is not writable (a coding agent that runs its commands in a sandbox), matplotlib and
    IPython each make a temporary folder on every command, with a warning, and matplotlib builds its font list
    again each time (10 to 40 s). So when one of their default folders cannot be written and MPLCONFIGDIR /
    IPYTHONDIR is not set, set it to a folder under the cache (<workspace>/cache/config/, or the checkout's
    cache when there is no Workspace), which is kept between commands. Called at start-up, before matplotlib
    is imported; the processes a command starts (notebook sessions, steps) inherit the variables. A variable that
    is set is left alone. Returns what was set; never raises."""
    applied = {}
    try:
        from cartoagent import paths
        for var, folders in _default_config_folders().items():
            if os.environ.get(var) or all(_folder_usable(f) for f in folders):
                continue
            own = paths.cache_dir() / "config" / ("matplotlib" if var == "MPLCONFIGDIR" else "ipython")
            try:
                own.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            if os.access(own, os.W_OK | os.X_OK):
                os.environ[var] = applied[var] = str(own)
    except Exception:   # noqa: BLE001 - a folder that cannot be made never stops a command
        pass
    return applied


def main(argv=None):
    from cartoagent import paths
    paths.apply_workspace_env()   # the Workspace's Runbook, threads and offline settings, under any coding agent
    use_writable_config_folders()   # before any command imports matplotlib
    try:
        code, payload = invoke(argv)
    except KeyboardInterrupt:   # Ctrl-C, also the one an editor's terminal sends before it types a command
        print("cartoagent: stopped by Ctrl-C before it finished; run the command again", file=sys.stderr)
        sys.exit(130)
    if _OUT["json"]:
        print(json.dumps(tools.json_safe(payload), default=str, allow_nan=False))
    sys.exit(code)
