"""`cartoagent repo list`: the group repositories of a Workspace, and the git commands to keep them in sync.

A group repository is a private GitHub repository of one group or project, which the user clones into
<workspace>/groups/<repo>/ (`git clone https://github.com/<org>/<repo>.git groups/<repo>`); its Runbooks are in
runbooks/<name>/. cartoagent never contacts GitHub: it does not clone, fetch, pull or push. The user runs those
git commands; `repo list` prints them for each repository. `runbook commit` makes local commits only.
"""

import re
import subprocess

from cartoagent import cli, paths
from cartoagent.errors import UserFixableError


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


def clone_command(ws, url="https://github.com/<org>/<repository>.git"):
    """The command the user runs to attach a group repository (cartoagent does not run it)."""
    name = repo_name(url) if "<" not in url else "<repository>"
    return f"git clone {url} {ws / 'groups' / name}"


def push_command(repo):
    """`git push`, with `-u origin HEAD` while the branch has no upstream yet (a fresh clone of an empty repo)."""
    upstream = _git(repo, "rev-parse", "--abbrev-ref", "@{u}").returncode == 0
    return f"git -C {repo} push" + ("" if upstream else " -u origin HEAD")


def sync_commands(repo):
    """The git commands the user runs to bring in the group's work and to share theirs (cartoagent does not)."""
    return {"pull": f"git -C {repo} pull --ff-only", "push": push_command(repo)}


def _describe(st):
    parts = [f"{st['runbooks']} Runbooks", f"remote {st['remote'] or 'none'}"]
    if st["uncommitted"]:
        parts.append(f"{len(st['uncommitted'])} uncommitted")
    if st["unpushed"]:
        parts.append(f"{st['unpushed']} commits not pushed")
    if st["behind"]:
        parts.append(f"{st['behind']} to pull (as of your last pull)")
    return f"{st['name']:<32} " + ", ".join(parts)


def cmd_list(args):
    ws = _need_workspace()
    rows = []
    for g in paths.group_names():
        repo = paths.group_repo(g)
        st = status(repo)
        st["commands"] = sync_commands(repo)
        rows.append(st)
    if not rows:
        cli.echo("no group repositories in this Workspace. To attach one, run yourself (cartoagent does not "
                 "contact GitHub):")
        cli.echo(f"  {clone_command(ws)}")
    for st in rows:
        cli.echo(_describe(st))
        cli.echo(f"    bring in the group's work: {st['commands']['pull']}")
        cli.echo(f"    share your commits:        {st['commands']['push']}")
    cli.echo("cartoagent never clones, pulls or pushes; run these git commands yourself.")
    return {"workspace": str(ws), "groups": rows, "clone_command": clone_command(ws)}


def register(subparsers):
    sub = cli.add_group(subparsers, "repo", help="group repositories of the Workspace (groups/<repo>/); local only",
                        description="A group repository is a private GitHub repository of one group or project, "
                                    "cloned by the user into <workspace>/groups/<repo>/ with `git clone "
                                    "https://github.com/<org>/<repo>.git groups/<repo>`; its Runbooks are in "
                                    "runbooks/<name>/. cartoagent never clones, fetches, pulls or pushes: the user "
                                    "runs those git commands. `runbook commit NAME` makes a local commit on "
                                    "request.")
    p = sub.add_parser("list", help="each group repository: Runbooks, remote, uncommitted and unpushed work, and the "
                                    "git commands to pull and push yourself",
                       description="Local status of each git clone under <workspace>/groups/ (no network: the "
                                   "counts of commits to pull are as of the user's last pull or fetch), with the "
                                   "git commands the user runs to pull and push. With none, the `git clone` "
                                   "command that attaches one.")
    p.set_defaults(func=cmd_list)
