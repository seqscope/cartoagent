"""`cartoagent private init | status`: the private repository cloned or initialised into <checkout>/private/."""

import shutil
import subprocess

from cartoagent import cli, paths, runbook
from cartoagent.errors import ToolFailure, UserFixableError


def _git(*args, cwd=None):
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)


def _status():
    p = paths.private_dir()
    if p is None:
        return {"path": None, "exists": False, "git": False, "remote": None}
    is_git = (p / ".git").exists()
    remote = _git("-C", str(p), "remote", "get-url", "origin").stdout.strip() if is_git else ""
    n = len([r for r in runbook.list_all() if r["location"] == "private"])
    return {"path": str(p), "exists": p.is_dir(), "git": is_git, "remote": remote or None, "runbooks": n}


def cmd_init(args):
    paths.require_home()
    p = paths.private_dir()
    if p.exists() and any(p.iterdir()):
        st = _status()
        if not st["git"]:
            raise UserFixableError(f"{p} exists but is not a git repository; move it aside first")
        cli.echo(f"private repository already present: {p} (remote: {st['remote'] or 'none'})")
        return {**st, "created": False}
    if args.remote:
        r = _git("clone", args.remote, str(p))
        if r.returncode != 0:
            raise ToolFailure(f"git clone {args.remote} failed: {r.stderr.strip()}")
        cli.echo(f"cloned {args.remote} into {p}")
    else:
        p.mkdir(parents=True, exist_ok=True)
        r = _git("init", "-q", str(p))
        if r.returncode != 0:
            raise ToolFailure(f"git init failed: {r.stderr.strip()}")
        tpl = paths.PACKAGE_DIR / "templates" / "private"
        shutil.copy(tpl / "gitignore", p / ".gitignore")
        shutil.copy(tpl / "README.md", p / "README.md")
        (p / "runbooks").mkdir(exist_ok=True)
        (p / "runbooks" / ".gitkeep").touch()
        cli.echo(f"initialised an empty private repository at {p} (nothing committed).\n"
                 f"To keep it on a private remote:  git -C {p} remote add origin <url>, then commit and push.")
    return {**_status(), "created": True}


def cmd_status(args):
    st = _status()
    if not st["exists"]:
        cli.echo("no private repository: run `cartoagent private init [--remote URL]`")
    else:
        cli.echo(f"{st['path']}  git={'yes' if st['git'] else 'no'}  remote={st['remote'] or 'none'}  "
                 f"runbooks={st['runbooks']}")
    return st


def register(subparsers):
    sub = cli.add_group(subparsers, "private", help="the private repository in private/ (separate git repo)")
    p = sub.add_parser("init", help="clone your private repository into private/, or initialise an empty one",
                       description="Clone --remote into <checkout>/private/, or `git init` an empty private "
                                   "repository there with its .gitignore. Never commits.")
    p.add_argument("--remote", help="URL of your private repository to clone (e.g. git@github.com:<you>/"
                                    "cartoagent-private.git)")
    p.set_defaults(func=cmd_init)
    p = sub.add_parser("status", help="path, remote and number of Private Runbooks")
    p.set_defaults(func=cmd_status)
