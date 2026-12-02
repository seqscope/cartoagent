"""`cartoagent doctor`: check the environment (tools, paths, Workspace and its Runbook tiers, CartoStore reachability, and
whether the opt-in CartoScope bookmark read is configured; that check makes no network call).

One line says whether notebooks can run in this shell ("notebooks can run here: yes" or "no", `notebooks` in the
JSON result; `cartoagent.notebook.runner.can_run_here`). A coding agent that runs its commands in a sandbox may
not open a local connection; notebooks then run without one, and the line says so. When they cannot run at all
the line says what to tell the user.

When CartoStore gives no answer at all (the shell has no network), the line after "CartoStore: NOT reachable"
says what to do: stop and tell the user (`network.advice` in the JSON result)."""

import os
import platform
import sys
import urllib.error
import urllib.request
from pathlib import Path

from cartoagent import __version__, bookmark, cli, paths, tools
from cartoagent.commands.workspace import describe_status, workspace_status
from cartoagent.errors import UserFixableError

CARTOSTORE_PROBE = "https://cartostore.s3.amazonaws.com/metadb/metaSummary.tsv"
REQUIRED = ("punkst", "pmpoint", "spatula", "pmtiles")


def _probe(url, timeout=10):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": f"cartoagent/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except (urllib.error.URLError, OSError) as e:
        return False, str(getattr(e, "reason", e))


def command_on_path(env_path=None):
    """Which `cartoagent` a terminal runs (the first on PATH) and whether it is this installation's. Another one
    earlier on PATH, typically an old copy in a virtual environment that an editor activates, shadows it."""
    ours = Path(sys.executable).parent / "cartoagent"
    hits = []
    for d in (os.environ.get("PATH", "") if env_path is None else env_path).split(os.pathsep):
        c = Path(d) / "cartoagent" if d else None
        if c is not None and c.is_file() and os.access(c, os.X_OK) and c not in hits:
            hits.append(c)

    def same(a, b):
        try:
            return a.resolve() == b.resolve()
        except OSError:
            return False
    first = hits[0] if hits else None
    return {"first": str(first) if first else None, "ours": str(ours), "is_ours": bool(first and same(first, ours)),
            "ours_on_path": any(same(h, ours) for h in hits)}


def _shadow_advice(cmd):
    venv = os.environ.get("VIRTUAL_ENV") or os.environ.get("CONDA_PREFIX")
    if venv and cmd["first"] and paths._inside(Path(cmd["first"]), Path(venv)):
        return (f"it belongs to the active environment {venv} (an editor such as VS Code may activate it in every "
                f"terminal): remove that old copy with `{venv}/bin/python -m pip uninstall cartoagent`, then "
                "`hash -r` or open a new terminal")
    return (f"remove that old copy, or put {Path.home() / '.local' / 'bin'} before its folder on PATH; then "
            "`hash -r` or open a new terminal")


def _can_write(folder):
    """(True, None) when a file can be made in `folder` (or, when it does not exist yet, in the nearest folder
    above it that does), else (False, the system's words)."""
    import tempfile
    folder = Path(folder)
    while not folder.is_dir() and folder != folder.parent:
        folder = folder.parent
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".cartoagent-write-test-"):
            pass
    except OSError as e:
        return False, e.strerror or type(e).__name__
    return True, None


def _interpreter():
    """{executable, real, home, note}: where this Python really lives. `note` is a sentence when the Python of
    the checkout's .venv is reached through the user's home folder (uv keeps the Pythons it downloads under
    ~/.local/share/uv): a sandbox that hides the home folder then breaks every command with "bad interpreter",
    before cartoagent can say anything."""
    exe, real = Path(sys.executable), Path(os.path.realpath(sys.executable))
    out = {"executable": str(exe), "real": str(real), "home": str(Path.home()), "note": None}
    home = os.path.realpath(Path.home())
    root = paths.home()
    inside_checkout = root is not None and str(real).startswith(os.path.realpath(root) + os.sep)
    if exe != real and str(real).startswith(home + os.sep) and not inside_checkout:
        out["note"] = (f"this Python is a link to {real}, inside your home folder. Where commands run in a "
                       "sandbox that hides the home folder (a coding agent on a cluster), every command then fails "
                       "with \"bad interpreter\". To avoid it, make the environment again with the Python kept "
                       "in the checkout: CARTOAGENT_PYTHON_IN_CHECKOUT=1 scripts/setup.sh (after removing .venv)")
    return out


def cmd_doctor(args):
    rep = {"cartoagent": __version__, "python": sys.version.split()[0],
           "platform": f"{platform.system()} {platform.machine()}", "lambda": paths.in_lambda(),
           "home": str(paths.home()) if paths.home() else None,
           "workspace_dir": str(paths.workspace_dir()) if paths.workspace_dir() else None,
           "personal": str(paths.personal_dir()) if paths.personal_dir() else None,
           "groups": [], 
           "cache": str(paths.cache_dir()), "tools": {}, "network": None,
           "bookmark_read": bookmark.config_status()}
    missing = []
    for t in REQUIRED:
        b = tools.find_binary(t)
        rep["tools"][t] = {"path": b, "version": tools.tool_version(t) if b else None}
        if not b:
            missing.append(t)
    # punkst has no --version: ask it for each sub-command cartoagent runs (one line per sub-command it lacks)
    rep["tools"]["punkst"]["lacks"] = tools.punkst_lacks(rep["tools"]["punkst"]["path"])
    rep["tools"]["punkst"]["older_than_0_1_5"] = tools.punkst_old(rep["tools"]["punkst"]["path"])
    if not args.offline:
        ok, msg = _probe(CARTOSTORE_PROBE)
        rep["network"] = {"cartostore": ok, "detail": msg}

    cli.echo(f"cartoagent {rep['cartoagent']}  python {rep['python']}  {rep['platform']}"
             + ("  (AWS Lambda)" if rep["lambda"] else ""))
    cli.echo(f"checkout: {rep['home'] or '(none: package install)'}")
    if rep["workspace_dir"]:
        from cartoagent.commands.repo import _describe, status
        rep["groups"] = [status(paths.group_repo(g)) for g in paths.group_names()]
        cli.echo(f"Workspace: {rep['workspace_dir']}")
        cli.echo(f"  personal Runbooks: {rep['personal']}")
        if rep["groups"]:
            for st in rep["groups"]:
                cli.echo("  group " + _describe(st))
        else:
            cli.echo("  group repositories: none (clone one yourself: git clone "
                     "https://github.com/<org>/<repository>.git groups/<repository>)")
    else:
        cli.echo("Workspace: none (personal and group Runbooks need one: cartoagent workspace init <folder>)")
    legacy = paths.home() / "private" / "runbooks" if paths.home() else None
    if legacy is not None and legacy.is_dir() and any((d / "runbook.yaml").is_file() for d in legacy.iterdir()):
        rep["legacy_private"] = str(legacy)
        cli.echo(f"note: {legacy} holds Runbooks of an earlier version; cartoagent no longer looks there. Move them "
                 "into a Workspace's personal/ or a group repository's runbooks/")
    cli.echo(f"cache:    {rep['cache']}")
    rep["writable"] = {}
    for what, folder in (("Workspace", paths.workspace_dir()), ("cache", paths.cache_dir())):
        if folder is None:
            continue
        ok, why = _can_write(folder)
        rep["writable"][what] = {"path": str(folder), "ok": ok, "detail": why}
        if not ok:
            cli.echo(f"WARNING: the {what} folder cannot be written from this shell ({why}): {folder}\n"
                     "  No command can save results there. If your coding tool runs commands in a sandbox, allow it "
                     "to write that folder; if the folder has another path that can be written, "
                     + ("set CARTOAGENT_WORKSPACE to it." if what == "Workspace" else "set CARTOAGENT_CACHE to it."))
    rep["interpreter"] = _interpreter()
    if rep["interpreter"]["note"]:
        cli.echo("note: " + rep["interpreter"]["note"])
    for t, v in rep["tools"].items():
        cli.echo(f"{t:<8} {v['path'] or 'MISSING: ' + tools.INSTALL_HINT[t]}"
                 + (f"  [{v['version']}]" if v.get("version") else ""))
        for sub in v.get("lacks") or []:
            cli.echo(f"  this punkst is too old: it has no `{sub}`. Run scripts/build-tools.sh punkst, or set "
                     "CARTOAGENT_PUNKST to a newer punkst.")
        if v.get("older_than_0_1_5"):
            cli.echo("  this punkst is older than v0.1.5 and loses the labels of molecules and cells in many "
                     "Datasets. Run scripts/build-tools.sh punkst, or set CARTOAGENT_PUNKST to punkst v0.1.5 or "
                     "newer.")
    br = rep["bookmark_read"]
    if br["configured"]:
        src = "+".join(sorted({v for v in br["source"].values() if v}))
        cli.echo(f"CartoScope bookmark read: configured (from {src})")
    else:
        why = br["error"] or ("opt-in; set " + ", ".join(bookmark.CONFIG[k][0] for k in br["missing"])
                              + f" or write {br['file']}")
        cli.echo(f"CartoScope bookmark read: not configured ({why})")
    from cartoagent.notebook import runner
    rep["notebooks"] = runner.can_run_here()
    cli.echo(rep["notebooks"]["text"])
    rep["workspace"] = workspace_status(Path.cwd(), paths.home())
    ws = rep["workspace"]
    if ws:
        cli.echo(describe_status(ws))
    if rep["network"] is not None:
        cli.echo(f"CartoStore: {'reachable' if rep['network']['cartostore'] else 'NOT reachable'} "
                 f"({rep['network']['detail']})")
        if not rep["network"]["cartostore"] and not rep["network"]["detail"].startswith("HTTP "):
            # no answer at all (no name lookup, no connection): the shell has no network, so say what to do
            from cartoagent.dataset import NO_NETWORK_ADVICE
            rep["network"]["advice"] = NO_NETWORK_ADVICE
            cli.echo("  " + NO_NETWORK_ADVICE)
    cmd = rep["command"] = command_on_path()
    if not paths.in_lambda():
        if cmd["first"] and not cmd["is_ours"]:
            cli.echo(f"WARNING: `cartoagent` in a terminal runs {cmd['first']}, not this installation "
                     f"({cmd['ours']}); {_shadow_advice(cmd)}")
        elif not cmd["first"]:
            cli.echo("note: no `cartoagent` on PATH: scripts/setup.sh links it into ~/.local/bin, which must be on "
                     "PATH (export PATH=\"$HOME/.local/bin:$PATH\")")
    if missing and args.strict:
        raise UserFixableError(f"missing tools: {', '.join(missing)}")
    rep["missing"] = missing
    return rep


def register(subparsers):
    p = subparsers.add_parser("doctor", help="check tools, paths, the Workspace with its group repositories, "
                                               "CartoStore access, and whether notebooks can run in this shell")
    p.add_argument("--offline", action="store_true", help="skip the network check")
    p.add_argument("--strict", action="store_true", help="exit 4 when a tool is missing")
    p.set_defaults(func=cmd_doctor)
