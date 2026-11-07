"""`cartoagent uninstall`: undo what `scripts/setup.sh` and `workspace init` set up outside this checkout.

It removes the `cartoagent` command link (only when it points into this checkout) and the Workspace setup of every
Workspace that uses this checkout. It never deletes files with your work: the checkout itself, Workspaces with their
personal/ and groups/, and caches stay, and the command reports what is left (and any private work not yet
committed or pushed) before you delete the checkout folder yourself.
"""

import os
import subprocess
from pathlib import Path

from cartoagent import cli, paths
from cartoagent.commands import workspace as ws


def bin_dir():
    """Where setup.sh linked the command: CARTOAGENT_BIN_DIR (empty: no link), default ~/.local/bin."""
    val = os.environ.get("CARTOAGENT_BIN_DIR")
    if val is None:
        return Path.home() / ".local" / "bin"
    return Path(val).expanduser() if val else None


def _command_link(home, directory):
    """(action, detail, link) for <directory>/cartoagent: 'remove' when it is a link into `home`."""
    if directory is None:
        return "none", "CARTOAGENT_BIN_DIR is empty: setup.sh made no command link", None
    link = directory / "cartoagent"
    if not link.is_symlink():
        return (("keep", f"{link} is a real file, not setup.sh's link", link) if link.exists()
                else ("none", f"no {link}", link))
    target = Path(os.readlink(link))
    if not target.is_absolute():
        target = link.parent / target
    target = Path(os.path.abspath(target))
    if paths._inside(target, home) or paths._inside(target.resolve(), home):
        return "remove", f"{link} -> {target}", link
    return "keep", f"{link} -> {target} (another installation)", link


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def private_state(home):
    """What deleting the checkout would lose: a <checkout>/private/ left by an earlier version, and its unsaved
    work. (Personal and group Runbooks live in Workspaces, which uninstall never deletes.)"""
    p = home / "private"
    if not p.is_dir():
        return None
    rbs = p / "runbooks"
    n = len([d for d in rbs.iterdir() if (d / "runbook.yaml").is_file()]) if rbs.is_dir() else 0
    st = {"path": str(p), "runbooks": n, "git": (p / ".git").exists(), "remote": None, "uncommitted": 0,
          "unpushed": None}
    if st["git"]:
        st["remote"] = _git(p, "remote", "get-url", "origin").stdout.strip() or None
        st["uncommitted"] = len([x for x in _git(p, "status", "--porcelain").stdout.splitlines() if x.strip()])
        r = _git(p, "rev-list", "--count", "@{u}..HEAD")
        st["unpushed"] = int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None
    return st


def _private_warnings(st):
    if st is None:
        return []
    out = []
    if st["runbooks"] and not st["git"]:
        out.append(f"{st['path']} holds {st['runbooks']} Private Runbooks and is not a git repository")
    if st["uncommitted"]:
        out.append(f"{st['path']} has {st['uncommitted']} uncommitted changes")
    if st["git"] and st["remote"] is None and st["runbooks"]:
        out.append(f"{st['path']} has no remote: its {st['runbooks']} Private Runbooks exist only here")
    if st["unpushed"]:
        out.append(f"{st['path']} has {st['unpushed']} commits not pushed to {st['remote']}")
    return out


def cmd_uninstall(args):
    home = paths.require_home()
    dry = bool(args.dry_run)
    verb = "would remove" if dry else "removed"

    action, detail, link = _command_link(home, Path(args.bin_dir).expanduser() if args.bin_dir else bin_dir())
    if action == "remove" and not dry:
        link.unlink()
    cli.echo(f"command link: {verb} {detail}" if action == "remove" else f"command link: kept ({detail})")

    folders = list(dict.fromkeys([*ws.registered(home), *(str(Path(d).expanduser().resolve())
                                                          for d in (args.workspace or []))]))
    here = paths.workspace_dir()
    named = paths.workspace_env(here).get("CARTOAGENT_HOME") if here is not None else None
    if named and Path(named).expanduser().resolve() == home and str(here) not in folders:
        folders.append(str(here))
    workspaces = []
    for f in folders:
        fp = Path(f)
        named = paths.workspace_env(fp).get("CARTOAGENT_HOME")
        if not fp.is_dir():
            workspaces.append({"folder": f, "skipped": "folder no longer exists"})
            if not dry:
                ws.unregister_folder(home, fp)
            continue
        if named and Path(named).expanduser().resolve() != home:
            workspaces.append({"folder": f, "skipped": f"now a Workspace of {named}"})
            if not dry:
                ws.unregister_folder(home, fp)
            continue
        done = ws.remove_workspace(fp, home, dry_run=dry)
        workspaces.append(done)
        cli.echo("workspace " + ws.describe_removal(done, dry))
    for w in workspaces:
        if "skipped" in w:
            cli.echo(f"workspace {w['folder']}: left alone ({w['skipped']})")
    if not folders:
        cli.echo("workspaces: none recorded (pass --workspace DIR for one made before this list existed)")

    priv = private_state(home)
    warnings = _private_warnings(priv)
    cli.echo(f"left in place: the checkout {home} (its .venv, built tools, cache"
             + (f" and private/ with {priv['runbooks']} Runbooks from an earlier version" if priv else "")
             + "); Workspaces keep their personal/ and groups/")
    for w in warnings:
        cli.echo(f"  WARNING: {w}")
    cli.echo(f"To finish, delete the checkout yourself once nothing in it is needed:  rm -rf {home}"
             if not dry else "Dry run: nothing changed. Run again without --dry-run to remove the above.")
    return {"home": str(home), "dry_run": dry, "command_link": {"action": action, "detail": detail},
            "workspaces": workspaces, "private": priv, "warnings": warnings}


def register(subparsers):
    p = subparsers.add_parser(
        "uninstall", help="remove the command link and the Workspace setup that use this checkout",
        description="Undo what scripts/setup.sh and `cartoagent workspace init` set up outside this checkout: "
                    "the `cartoagent` command link in ~/.local/bin (or CARTOAGENT_BIN_DIR; only when it points "
                    "into this checkout) and the setup of every Workspace that uses this checkout (as "
                    "`cartoagent workspace remove`). Nothing with your work is deleted: Workspace Runbooks and "
                    "caches, the checkout and a private/ left there by an earlier version stay, and private work "
                    "not yet committed or pushed there is reported. Delete the checkout folder yourself afterwards. To move to another "
                    "checkout instead, run its scripts/setup.sh and `cartoagent workspace init` in each Workspace. "
                    "Use the global --dry-run to see what would be removed.")
    p.add_argument("--workspace", action="append", metavar="DIR",
                   help="also undo this Workspace (repeatable); Workspaces made with this checkout are found "
                        "automatically")
    p.add_argument("--bin-dir", help="where the command link is (default: CARTOAGENT_BIN_DIR or ~/.local/bin)")
    p.set_defaults(func=cmd_uninstall)
