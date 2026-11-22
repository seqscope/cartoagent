"""`cartoagent notebook open`: start JupyterLab for one Runbook, on this computer only.

JupyterLab is started with the Runbook folder as its top folder, because the links between the notebooks of a
Runbook (`../../common/...`) work only from there: started in a sub-folder, a click on such a link does
nothing and says nothing. It is started with the Python that runs cartoagent, so `from cartoagent.nb import
notebook` works in every notebook. It listens on this computer only (127.0.0.1), on a free port, behind a
password made for this one start, which is part of the address this command prints.

JupyterLab's automatic saving is turned off for this start (the setting is written to a settings folder made
for this one start; the person's own JupyterLab settings are not touched). Without that, a notebook that was
only opened is written again within two minutes, and git then shows a notebook as changed that nobody changed:
JupyterLab notes the Python version of this computer in every notebook it opens and for that marks it as not
saved (tested in JupyterLab 4.6; no fixed text in the file avoids the mark, see cartoagent.notebook.write).
Saving by hand (Ctrl+S, Cmd+S) works as usual; it adds that one line, which the next `notebook run` takes out
again and which `notebook status` never looks at. On closing such a notebook JupyterLab asks "Save changes
before closing?"; the command says that Discard is the answer when nothing was changed.

The command keeps running until JupyterLab is stopped (press Ctrl+C twice in its terminal). Needs the extra:
pip install 'cartoagent[lab]' (scripts/setup.sh installs it).
"""

import importlib.util
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

from cartoagent import tools
from cartoagent.cli import echo
from cartoagent.errors import ToolFailure, UserFixableError
from cartoagent.notebook import layout

from . import _common as C

HOST = "127.0.0.1"
INSTALL = "pip install 'cartoagent[lab]'"
# JupyterLab's own name of the setting that saves open files every two minutes
AUTOSAVE_OFF = {"@jupyterlab/docmanager-extension:plugin": {"autosave": False}}
SAVING = ("  Automatic saving is off: your changes are saved only when you choose Save (File, Save Notebook; "
          "Ctrl+S, on a Mac Cmd+S).")
# JupyterLab marks every notebook as not saved a moment after it opens (it notes the Python version of this
# computer in it), so it asks this question also when nothing was typed
CLOSING = ("  When JupyterLab asks \"Save changes before closing?\" and you changed nothing, choose Discard: the "
           "notebook on disk stays as it is.")


def register(sub):
    p = sub.add_parser(
        "open", help="start JupyterLab on this computer for a Runbook, with one notebook open",
        description="Start JupyterLab on this computer only, with the Runbook folder as its top folder (the "
                    "links between notebooks work only from there) and cartoagent's own Python behind the "
                    "notebooks. Prints the address and how to stop it, then keeps running until JupyterLab is "
                    "stopped. Automatic saving is off for this start, so a notebook that was only looked at is "
                    f"not written again. Needs the extra: {INSTALL} (scripts/setup.sh installs it).")
    p.add_argument("notebook", nargs="?", metavar="NOTEBOOK",
                   help=C.NOTEBOOK_HELP + ". A path from the Runbook folder (as the Front page prints it, "
                        "common/05-flows-dotplots/notebooks/05-flows-dotplots.ipynb) works from any folder inside "
                        "the Runbook and with --runbook. Without it JupyterLab shows the Runbook folder")
    C.add_runbook_arg(p)
    p.add_argument("--no-browser", action="store_true",
                   help="do not open the web browser; open the printed address yourself")
    p.set_defaults(func=run)


def lab_installed():
    return importlib.util.find_spec("jupyterlab") is not None


def free_port():
    """A port on this computer that nothing listens on now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def lab_path(notebook):
    """The part of the address that opens `notebook` (a path relative to the Runbook, or None)."""
    return "/lab/tree/" + quote(notebook) if notebook else "/lab"


def build(root, notebook=None, port=8888, browser=True, settings_dir=None, workspaces_dir=None):
    """The JupyterLab call: this interpreter, the Runbook folder as top folder, this computer only, and the
    notebook (relative to the Runbook) as the first thing shown. `workspaces_dir`: an empty folder where this
    start keeps its list of open tabs, so that the tabs of an earlier JupyterLab session (started in another
    folder, with paths that do not exist under the Runbook folder) are not opened again."""
    argv = [sys.executable, "-m", "jupyterlab",
            f"--ServerApp.root_dir={root}",
            f"--ServerApp.ip={HOST}",
            f"--ServerApp.port={port}",
            "--ServerApp.port_retries=0",
            "--ServerApp.allow_remote_access=False",
            f"--LabApp.default_url={lab_path(notebook)}"]
    if settings_dir:
        argv.append(f"--LabApp.app_settings_dir={settings_dir}")
    if workspaces_dir:
        argv.append(f"--LabApp.workspaces_dir={workspaces_dir}")
    if not browser:
        argv.append("--no-browser")
    return argv


def environment(token):
    """The environment of the JupyterLab process: the password of this start (kept out of the command line,
    which other users of the computer can read), and the Python of this environment before any that the user
    registered with Jupyter under the same name."""
    env = dict(os.environ)
    env["JUPYTER_TOKEN"] = token
    env["JUPYTER_PREFER_ENV_PATH"] = "1"
    return env


def address(port, token, notebook=None):
    return f"http://{HOST}:{port}{lab_path(notebook)}?token={token}"


def start(argv, env):
    """Run JupyterLab until it ends; returns its exit code (0 when it was stopped on purpose). Ctrl+C goes to
    JupyterLab too, which then stops by itself, so this side only waits. When this command itself is ended
    (its terminal is closed, or another program ends it), JupyterLab is stopped with it, never left running."""
    sys.stdout.flush()
    sys.stderr.flush()
    proc = subprocess.Popen(argv, env=env)
    asked = []

    def stop(signum, frame):
        asked.append(signum)
        proc.terminate()

    old = {}
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                old[sig] = signal.signal(sig, stop)
            except ValueError:      # not the main thread: nothing to catch there
                pass
    try:
        while True:
            try:
                code = proc.wait()
                return 0 if asked else code
            except KeyboardInterrupt:
                asked.append("ctrl-c")
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def run(args):
    near = [args.notebook] if args.notebook else []
    root = C.runbook_root(args, near=near)
    notebook = None
    if args.notebook:
        C.need_layout(root)
        notebook = layout.rel_to_root(root, layout.resolve(root, args.notebook))
    if not lab_installed():
        raise UserFixableError(
            "JupyterLab is not installed in the Python that runs cartoagent. Install it with: "
            f"{INSTALL} (in a checkout: scripts/setup.sh, or .venv/bin/pip install -e '.[lab]'), "
            "then run this command again.")
    dry = tools.is_dry_run()
    port, token = free_port(), secrets.token_hex(24)
    # a dry run starts nothing, so there is no password to show
    where = f"http://{HOST}:{port}{lab_path(notebook)}" if dry else address(port, token, notebook)
    echo(("Dry run: JupyterLab would be started" if dry else "Starting JupyterLab")
         + f" for the Runbook {root.name}, on this computer only.")
    echo(f"  top folder: {root}")
    if notebook:
        echo(f"  notebook:   {notebook}")
    echo(f"  address:    {where}" + ("   (a real start adds a password to it)" if dry else ""))
    if args.no_browser:
        echo("  Open this address in a web browser on this computer.")
    else:
        echo("  The web browser opens by itself; if it does not, open this address.")
    echo("  To stop JupyterLab: press Ctrl+C twice in this terminal. The notebooks stay as they are on disk.")
    echo(SAVING)
    echo(CLOSING)
    front = root / "index.html"
    if front.is_file():
        echo(f"  The pages of this Runbook (Front page, Prompt, Report) do not work from inside JupyterLab. "
             f"Open them from the folder on this computer, by double-click: {front}")
    if dry:
        echo("dry run: JupyterLab was not started, and no web browser was opened.")
        return {"runbook": root.name, "root": str(root), "notebook": notebook, "host": HOST, "port": port,
                "command": build(root, notebook, port=port, browser=not args.no_browser),
                "stopped": None, "dry_run": True}
    echo()
    with tempfile.TemporaryDirectory(prefix="cartoagent-lab-") as tmp:
        # two folders made for this one start: the settings (automatic saving off), and an empty place for the
        # list of open tabs, so that the tabs of an earlier JupyterLab session are not opened again
        settings, tabs = Path(tmp) / "settings", Path(tmp) / "workspaces"
        settings.mkdir()
        tabs.mkdir()
        (settings / "overrides.json").write_text(json.dumps(AUTOSAVE_OFF))
        argv = build(root, notebook, port=port, browser=not args.no_browser, settings_dir=settings,
                     workspaces_dir=tabs)
        code = start(argv, environment(token))
    if code not in (0, None):
        raise ToolFailure(f"JupyterLab stopped with an error (exit code {code}); its own messages are above.")
    echo("JupyterLab was stopped.")
    return {"runbook": root.name, "root": str(root), "notebook": notebook, "host": HOST, "port": port,
            "command": argv, "stopped": True}
