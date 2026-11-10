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

from cartoagent import __version__, tools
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
                        "$CARTOAGENT_RUNBOOK, or the Runbook an --out path lies in)")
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
                   help="output prefix (e.g. personal/<name>/results/glom). Parent dirs are created.")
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


def build_parser():
    parser = argparse.ArgumentParser(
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
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    _discover(subparsers)
    return parser


def _command_name(args):
    name = getattr(args, "command", None)
    sub = getattr(args, f"{name}_command", None) if name else None
    return " ".join(x for x in (name, sub) if x)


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


def invoke(argv=None):
    """Parse and run one command. Returns (exit_code, payload) where payload is the --json object."""
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # argparse: --help / --version (0) or usage error (2)
        code = e.code if isinstance(e.code, int) else 2
        _OUT["json"] = "--json" in argv and code != 0
        return code, {"ok": code == 0, "command": None, "exit_code": code,
                      "error": None if code == 0 else "UsageError", "message": None if code == 0 else "usage error"}
    _OUT["json"] = bool(args.json)
    _log_command(argv)
    level = logging.WARNING - 10 * min(args.verbose + 1, 2)  # default INFO, -v DEBUG
    logging.basicConfig(level=level, format="[cartoagent %(levelname)s] %(message)s", stream=sys.stderr, force=True)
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
    try:
        if not getattr(args, "func", None):
            parser.print_help(sys.stderr)
            return 2, {"ok": False, "command": None, "exit_code": 2, "error": "UsageError",
                       "message": "no command given"}
        try:
            result = args.func(args)
        except _UsageExit:
            return 2, {"ok": False, "command": command, "exit_code": 2, "error": "UsageError",
                       "message": f"'{command}' needs a subcommand"}
        except CartoagentError as e:
            log.error("%s: %s", type(e).__name__, e)
            payload = {"ok": False, "command": command, "exit_code": e.exit_code, "error": type(e).__name__,
                       "message": str(e), "warnings": collector.messages}
            if isinstance(e, AmbiguousError) and e.choices is not None:
                payload["choices"] = e.choices
            if isinstance(getattr(e, "result", None), dict):   # a failed check can still return its full lists
                payload["result"] = e.result
            _add_genes_all_kept(payload)   # an exit 4 over an incomplete genes_all carries the measured fractions
            return e.exit_code, payload
        except Exception as e:   # noqa: BLE001 - an internal error still yields one JSON object (exit 1)
            log.error("internal error: %s: %s (a cartoagent bug or an unexpected input; -vv for the traceback)",
                      type(e).__name__, e)
            log.debug("traceback", exc_info=True)
            return 1, {"ok": False, "command": command, "exit_code": 1, "error": type(e).__name__,
                       "message": str(e), "warnings": collector.messages}
        code = 0
        if isinstance(result, int):  # legacy: a bare exit code
            code, result = result, None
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
        tools.configure()   # a --dry-run must not leak into later in-process calls (tests, a warm Lambda)


def _add_genes_all_kept(payload):
    """Add the genes_all checks of this command (molecules kept, decode labels) to a --json payload, when any ran."""
    mmod = sys.modules.get("cartoagent.molecules")
    ga = mmod.session_genes_all_kept() if mmod is not None else {}
    if ga:
        payload["genes_all_kept"] = ga   # {'<dataset>/<sample>': {kept, decode_labelled, decode_kept, ...}}


def main(argv=None):
    code, payload = invoke(argv)
    if _OUT["json"]:
        print(json.dumps(tools.json_safe(payload), default=str, allow_nan=False))
    sys.exit(code)
