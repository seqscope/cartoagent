"""`cartoagent repo add | list | pull`: the group repositories of a Workspace.

A group repository is a private GitHub repository of one group or project, cloned into
<workspace>/groups/<repo>/. Its Runbooks are in runbooks/<name>/. cartoagent clones and pulls it; commits and
pushes happen only through `runbook commit [--push]`, when the user asks.
"""

import re
import subprocess

from cartoagent import cli, paths
from cartoagent.errors import ToolFailure, UserFixableError


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def _need_workspace():
    ws = paths.workspace_dir()
    if ws is None:
        raise UserFixableError("group repositories belong to a Workspace: run `cartoagent workspace init <folder>` "
                               "and run this command there")
    return ws


def repo_name(url):
    """The folder name for a clone of `url`: the repository name without .git."""
    name = re.sub(r"\.git$", "", url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1])
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name or "") or name in (".", ".."):
        raise UserFixableError(f"cannot name a folder after '{url}'; pass --name")
    return name


GITIGNORE_TEMPLATE = paths.PACKAGE_DIR / "templates" / "group" / "gitignore"


def ensure_gitignore(repo):
    """Add the template's ignore lines that the clone's .gitignore lacks (uncommitted). Returns the lines added."""
    want = [ln for ln in GITIGNORE_TEMPLATE.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    gi = repo / ".gitignore"
    if gi.is_symlink():
        raise UserFixableError(f"{gi} is a symbolic link; cartoagent will not write through it. Make it a plain "
                               "file with the lines of cartoagent's group .gitignore (runbooks/*/results/, "
                               "runbooks/*/cache/, ...)")
    have = gi.read_text().splitlines() if gi.is_file() else []
    add = [ln for ln in want if ln not in have]
    if add:
        if not have:
            gi.write_text(GITIGNORE_TEMPLATE.read_text())
        else:
            gi.write_text("".join(f"{ln}\n" for ln in [*have, *add]))
    return add


def status(repo):
    """Remote, branch, Runbooks, uncommitted changes and commits not pushed of one clone."""
    st = {"name": repo.name, "path": str(repo), "git": (repo / ".git").exists(), "remote": None, "branch": None,
          "runbooks": 0, "uncommitted": [], "unpushed": None, "behind": None}
    rbs = repo / "runbooks"
    if rbs.is_dir():
        st["runbooks"] = len([d for d in rbs.iterdir() if (d / "runbook.yaml").is_file()])
    if not st["git"]:
        return st
    st["remote"] = _git(repo, "remote", "get-url", "origin").stdout.strip() or None
    st["branch"] = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or None
    st["uncommitted"] = [x for x in _git(repo, "status", "--porcelain").stdout.splitlines() if x.strip()]
    r = _git(repo, "rev-list", "--left-right", "--count", "@{u}...HEAD")
    if r.returncode == 0 and len(r.stdout.split()) == 2:
        behind, ahead = (int(x) for x in r.stdout.split())
        st["unpushed"], st["behind"] = ahead, behind
    elif _git(repo, "rev-parse", "HEAD").returncode == 0:
        st["unpushed"] = int(_git(repo, "rev-list", "--count", "HEAD").stdout.strip() or 0)   # never pushed
    return st


def cmd_add(args):
    ws = _need_workspace()
    name = args.name or repo_name(args.url)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise UserFixableError(f"--name '{name}': use letters, digits, '.', '_' and '-' (one folder under groups/)")
    dest = ws / "groups" / name
    if dest.exists():
        st = status(dest)
        if st["remote"] == args.url:
            added = ensure_gitignore(dest)
            cli.echo(f"already attached: {dest}" + (f" (added ignore lines: {', '.join(added)})" if added else ""))
            return {**st, "created": False, "gitignore_added": added}
        raise UserFixableError(f"{dest} already exists (remote: {st['remote'] or 'none'}); pass --name")
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["git", "clone", "-q", args.url, str(dest)], capture_output=True, text=True)
    if r.returncode != 0:
        raise ToolFailure(f"git clone {args.url} failed: {r.stderr.strip()}")
    added = ensure_gitignore(dest)
    st = status(dest)
    cli.echo(f"cloned {args.url} into {dest} ({st['runbooks']} Runbooks)")
    if added:
        cli.echo("  added ignore lines to its .gitignore (committed with the first `runbook commit`): "
                 + ", ".join(added))
    cli.echo(f"New group Runbooks: `cartoagent runbook new <name> --group {name}`")
    return {**st, "created": True, "gitignore_added": added}


def _describe(st):
    parts = [f"{st['runbooks']} Runbooks", f"remote {st['remote'] or 'none'}"]
    if st["uncommitted"]:
        parts.append(f"{len(st['uncommitted'])} uncommitted")
    if st["unpushed"]:
        parts.append(f"{st['unpushed']} not pushed")
    if st["behind"]:
        parts.append(f"{st['behind']} to pull")
    return f"{st['name']:<32} " + ", ".join(parts)


def cmd_list(args):
    _need_workspace()
    rows = []
    for g in paths.group_names():
        repo = paths.group_repo(g)
        if args.fetch and (repo / ".git").exists():
            _git(repo, "fetch", "-q")
        rows.append(status(repo))
    if not rows:
        cli.echo("no group repositories (attach one with `cartoagent repo add <git URL>`)")
    for st in rows:
        cli.echo(_describe(st))
    return {"groups": rows}


def cmd_pull(args):
    _need_workspace()
    names = [args.repo] if args.repo else paths.group_names()
    out = []
    for g in names:
        repo = paths.group_repo(g)
        if not (repo / ".git").exists():
            raise UserFixableError(f"no group repository '{g}' in this Workspace")
        r = _git(repo, "pull", "-q", "--ff-only")
        ok = r.returncode == 0
        out.append({"name": g, "ok": ok, "detail": (r.stderr or r.stdout).strip()})
        cli.echo(f"{g}: " + ("up to date" if ok else f"not pulled ({out[-1]['detail']})"))
    return {"pulled": out}


def register(subparsers):
    sub = cli.add_group(subparsers, "repo", help="group repositories of the Workspace (groups/<repo>/)",
                        description="A group repository is a private GitHub repository of one group or project, "
                                    "cloned into <workspace>/groups/<repo>/; its Runbooks are in runbooks/<name>/. "
                                    "Commit and push with `runbook commit NAME [--push]`, only when asked.")
    p = sub.add_parser("add", help="clone a group repository into the Workspace's groups/",
                       description="Clone URL into <workspace>/groups/<repo>/ (the repository's name, or --name) and "
                                   "add the cartoagent ignore lines to its .gitignore (uncommitted).")
    p.add_argument("url", help="the repository (e.g. git@github.com:<org>/<repo>.git or an https URL)")
    p.add_argument("--name", help="folder name under groups/ (default: the repository name)")
    p.set_defaults(func=cmd_add)
    p = sub.add_parser("list", help="each group repository: Runbooks, remote, uncommitted and unpushed work")
    p.add_argument("--fetch", action="store_true", help="fetch first, to also count commits to pull")
    p.set_defaults(func=cmd_list)
    p = sub.add_parser("pull", help="update group repositories from their remotes (fast-forward only)")
    p.add_argument("repo", nargs="?", help="one group repository (default: all)")
    p.set_defaults(func=cmd_pull)
