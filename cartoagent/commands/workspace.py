"""`cartoagent workspace init | remove [DIR]`: make a folder outside the checkout ready for Claude Code, or undo it.

Claude Code loads skills from the folder it starts in. A Workspace is such a folder: its `.claude/skills/` links to
the checkout's skills, its `.claude/settings.local.json` sets the cartoagent environment for every session started
there, and a short CLAUDE.md says to load the core skill first. Work done there stays there, whichever checkout the
tools come from: personal Runbooks in `personal/`, clones of group repositories in `groups/` (the user clones
them with git), the cache in `cache/`. Re-running init refreshes the skill links and changes only the settings given.
`workspace remove` undoes init and keeps the Runbooks, the group clones and the cache.

Each initialised Workspace is listed in <checkout>/.claude/workspaces.json (untracked), so `cartoagent uninstall`
can find the Workspaces that use the checkout it removes.
"""

import argparse
import json
import os
import re
from pathlib import Path

from cartoagent import cli, paths, runbook
from cartoagent.errors import UserFixableError

SETTINGS = "settings.local.json"     # personal and machine-specific (absolute paths): not the shared settings.json
GITIGNORE_LINES = ("skills/", SETTINGS)
# The Workspace's own .gitignore, for a user who tracks personal/ in git: group clones are separate repositories.
ROOT_GITIGNORE_LINES = ("personal/*/results/", "personal/*/cache/", "*.llm/", "cache/", "site/", "groups/")
ENV_KEYS = ("CARTOAGENT_HOME", "CARTOAGENT_WORKSPACE", "CARTOAGENT_RUNBOOK", "CARTOAGENT_THREADS",
            "CARTOAGENT_OFFLINE", "CARTOAGENT_PRIVATE")      # CARTOAGENT_PRIVATE: written by earlier versions
REGISTRY = Path(".claude") / "workspaces.json"

CLAUDE_MD = """# cartoagent Workspace

- Spatial analyses here use cartoagent: load the `cartoagent` skill first; it sets the ground rules and routes to
  the other skills.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home}. Read its docs there; do not edit it from this folder.
- Exact options: `cartoagent <command> --help`; never invent one.
"""
# Earlier templates, recognised so that init can refresh (and remove can delete) a CLAUDE.md nobody edited.
_OLD_CLAUDE_MD = ("""# cartoagent Workspace

- Spatial analyses here use cartoagent: load the `cartoagent` skill first; it sets the ground rules and routes to
  the other skills.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- The cartoagent checkout is {home}. Read its docs there; do not edit it from this folder.
- Exact options: `cartoagent <command> --help`; never invent one.
""", """# cartoagent Workspace

- Spatial analyses here use cartoagent: load the `cartoagent` skill first; it sets the ground rules and routes to
  the other skills.
- Work stays in this folder: Private Runbooks go to `runbooks/` here, the cache to `cache/` here.
- The cartoagent checkout is {home}. Read its docs there; do not edit it from this folder.
- Exact options: `cartoagent <command> --help`; never invent one.
""", """# cartoagent Workspace

- Spatial analyses here use cartoagent: load the `cartoagent` skill first; it sets the ground rules and routes to
  the other skills.
- The cartoagent checkout is {home}. Read its docs there; do not edit it from this folder.
- Exact options: `cartoagent <command> --help`; never invent one.
""",)


def _inside(child, parent):
    return paths._inside(child, parent)


def is_template_claude_md(text):
    """True when `text` is one of the CLAUDE.md templates for any checkout path (nobody edited it)."""
    for tpl in (CLAUDE_MD, *_OLD_CLAUDE_MD):
        head, tail = tpl.split("{home}")
        if re.fullmatch(re.escape(head) + r"\S+" + re.escape(tail), text):
            return True
    return False


def skill_names(home):
    root = home / "skills"
    return sorted(d.name for d in root.iterdir() if (d / "SKILL.md").is_file()) if root.is_dir() else []


def link_skills(home, folder):
    """Link each checkout skill into <folder>/.claude/skills/; replace links into another checkout; drop links whose
    target is gone. Real files or directories of the same name are left alone and reported."""
    dest = folder / ".claude" / "skills"
    dest.mkdir(parents=True, exist_ok=True)
    linked, kept, removed = [], [], []
    for name in skill_names(home):
        link, target = dest / name, home / "skills" / name
        if link.exists() and not link.is_symlink():
            kept.append(name)
            continue
        if link.is_symlink():
            link.unlink()
        link.symlink_to(target, target_is_directory=True)
        linked.append(name)
    for link in sorted(dest.iterdir()):
        if link.is_symlink() and not link.exists():
            link.unlink()
            removed.append(link.name)
    return {"linked": linked, "kept_own": kept, "removed_stale": removed}


def update_settings(path, home, folder, args):
    """Merge the cartoagent environment into <folder>/.claude/settings.local.json: CARTOAGENT_HOME and
    CARTOAGENT_WORKSPACE always; for the other options, one not given keeps its current value and an empty value
    (or --no-offline) removes it."""
    cfg = json.loads(path.read_text()) if path.is_file() else {}
    env = cfg.setdefault("env", {})
    env["CARTOAGENT_HOME"] = str(home)
    env["CARTOAGENT_WORKSPACE"] = str(folder)
    env.pop("CARTOAGENT_PRIVATE", None)                     # earlier versions: the Workspace is the place now
    wanted = {"CARTOAGENT_RUNBOOK": args.runbook, "CARTOAGENT_THREADS": args.threads,
              "CARTOAGENT_OFFLINE": None if args.offline is None else ("1" if args.offline else "")}
    for key, val in wanted.items():
        if val is None:
            continue
        if val == "":
            env.pop(key, None)
        else:
            env[key] = str(val)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    return env


def update_gitignore(path, lines=GITIGNORE_LINES):
    have = path.read_text().splitlines() if path.is_file() else []
    add = [line for line in lines if line not in have]
    if add:
        path.write_text("".join(f"{line}\n" for line in [*have, *add]))
    return add


# ---------------------------------------------------------------- the list of Workspaces of a checkout

def _registry_path(home):
    return home / REGISTRY


def registered(home):
    try:
        data = json.loads(_registry_path(home).read_text())
    except (OSError, ValueError):
        return []
    return [str(x) for x in data] if isinstance(data, list) else []


def _write_registry(home, folders):
    p = _registry_path(home)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(sorted(set(folders)), indent=2) + "\n")
    except OSError:          # a read-only checkout: the list is a convenience for `uninstall`, not required
        pass


def register_folder(home, folder):
    have = registered(home)
    if str(folder) not in have:
        _write_registry(home, [*have, str(folder)])


def unregister_folder(home, folder):
    have = registered(home)
    if str(folder) in have:
        _write_registry(home, [f for f in have if f != str(folder)])


# ---------------------------------------------------------------- status, init, remove

def workspace_status(folder, home):
    """For `cartoagent doctor`: is `folder` a Workspace of `home`, and are its skill links current?"""
    if home is None or _inside(folder, home):
        return None
    dest = folder / ".claude" / "skills"
    links = {p.name: p for p in dest.iterdir() if p.is_symlink()} if dest.is_dir() else {}
    ours = {n for n, p in links.items() if _inside(Path(os.readlink(p)), home / "skills")}
    if not ours:
        return None
    want = set(skill_names(home))
    return {"folder": str(folder), "skills": len(ours & want), "missing": sorted(want - ours),
            "stale": sorted(n for n in ours if not links[n].exists())}


def cmd_init(args):
    home = paths.require_home()
    folder = Path(args.dir).expanduser().resolve()
    if _inside(folder, home):
        raise UserFixableError(f"{folder} is inside the checkout {home}: Claude Code started there already loads "
                               "the skills, so it needs no Workspace")
    if _inside(home, folder):
        raise UserFixableError(f"the checkout {home} is inside {folder}: pick a Workspace folder that does not "
                               "contain the checkout")
    folder.mkdir(parents=True, exist_ok=True)
    claude_dir = folder / ".claude"
    before = paths.workspace_env(folder).get("CARTOAGENT_HOME")

    skills = link_skills(home, folder)
    env = update_settings(claude_dir / SETTINGS, home, folder, args)
    ignored = update_gitignore(claude_dir / ".gitignore")
    for d in ("personal", "groups"):
        (folder / d).mkdir(exist_ok=True)
    ignored += update_gitignore(folder / ".gitignore", ROOT_GITIGNORE_LINES)
    claude_md = folder / "CLAUDE.md"
    if not claude_md.exists():
        md = "written"
    elif is_template_claude_md(claude_md.read_text()) and claude_md.read_text() != CLAUDE_MD.format(home=home):
        md = "refreshed"
    else:
        md = "kept"
    if md != "kept":
        claude_md.write_text(CLAUDE_MD.format(home=home))
    register_folder(home, folder)

    warnings = []
    if before and Path(before).expanduser().resolve() != home:
        warnings.append(f"this Workspace used the checkout {before}; it now uses {home}")
    old = folder / "runbooks"
    if old.is_dir() and any((d / "runbook.yaml").is_file() for d in old.iterdir()):
        warnings.append(f"{old} holds Runbooks from an earlier version; move each into personal/ "
                        f"(mv {old}/<name> {folder}/personal/) or into a group with `runbook share`")
    rb = env.get("CARTOAGENT_RUNBOOK")
    here = [folder / "personal" / rb, *(g / "runbooks" / rb for g in (folder / "groups").iterdir() if g.is_dir()),
            home / "runbooks" / rb] if rb else []
    if rb and not any((d / "runbook.yaml").is_file() for d in here):
        warnings.append(f"no Runbook named {rb} yet (create it with `cartoagent runbook new {rb}`)")
    for name in skills["kept_own"]:
        warnings.append(f".claude/skills/{name} is your own folder, not a link; left as it is")

    cli.echo(f"Workspace {folder}  (checkout {home})")
    cli.echo(f"  skills: {len(skills['linked'])} linked into .claude/skills/"
             + (f"; removed stale: {', '.join(skills['removed_stale'])}" if skills["removed_stale"] else ""))
    cli.echo(f"  .claude/{SETTINGS}: " + ", ".join(f"{k}={v}" for k, v in env.items()))
    groups = sorted(d.name for d in (folder / "groups").iterdir() if d.is_dir())
    cli.echo(f"  personal Runbooks: {folder / 'personal'}   group repositories: {folder / 'groups'} "
             f"({', '.join(groups) if groups else 'none yet: git clone https://github.com/<org>/<repository>.git groups/<repository>'})   "
             f"cache: {folder / 'cache'}")
    cli.echo(f"  CLAUDE.md: {md}")
    for w in warnings:
        cli.echo(f"  note: {w}")
    cli.echo(f"Start Claude Code in it:  cd {folder} && claude   (restart claude after changing settings)")
    return {"folder": str(folder), "home": str(home), "skills": skills, "env": env, "groups": groups,
            "settings": str(claude_dir / SETTINGS), "gitignore_added": ignored,
            "claude_md": md, "claude_md_written": md != "kept", "warnings": warnings}


def remove_workspace(folder, home, dry_run=False):
    """Undo `workspace init` in `folder` for checkout `home`: the skill links into the checkout, the cartoagent
    settings, the .claude/.gitignore lines and an unedited CLAUDE.md. Runbooks, the cache and everything else stay.
    Returns what was (or, with dry_run, would be) removed."""
    folder = Path(folder).expanduser().resolve()
    done = {"folder": str(folder), "skill_links": [], "settings": [], "files": [], "kept": []}
    dest = folder / ".claude" / "skills"
    if dest.is_dir():
        for link in sorted(dest.iterdir()):
            if link.is_symlink() and (_inside(Path(os.readlink(link)), home / "skills") or not link.exists()):
                done["skill_links"].append(link.name)
                if not dry_run:
                    link.unlink()
    settings = folder / ".claude" / SETTINGS
    if settings.is_file():
        try:
            cfg = json.loads(settings.read_text())
        except ValueError:
            cfg = None
        env = cfg.get("env") if isinstance(cfg, dict) else None
        if isinstance(env, dict):
            done["settings"] = [k for k in ENV_KEYS if k in env]
            for k in done["settings"]:
                env.pop(k)
            if not env:
                cfg.pop("env")
            if not dry_run:
                if cfg:
                    settings.write_text(json.dumps(cfg, indent=2) + "\n")
                else:
                    settings.unlink()
            if not cfg:
                done["files"].append(f".claude/{SETTINGS}")
    gi = folder / ".claude" / ".gitignore"
    if gi.is_file():
        rest = [line for line in gi.read_text().splitlines() if line not in GITIGNORE_LINES]
        if not dry_run:
            if any(line.strip() for line in rest):
                gi.write_text("".join(f"{line}\n" for line in rest))
            else:
                gi.unlink()
        if not any(line.strip() for line in rest):
            done["files"].append(".claude/.gitignore")
    md = folder / "CLAUDE.md"
    if md.is_file():
        if is_template_claude_md(md.read_text()):
            done["files"].append("CLAUDE.md")
            if not dry_run:
                md.unlink()
        else:
            done["kept"].append("CLAUDE.md (edited)")
    if not dry_run:
        for d in (dest, folder / ".claude"):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        unregister_folder(home, folder)
    for sub in ("personal", "runbooks"):
        rbs = folder / sub
        if rbs.is_dir():
            n = len([p for p in rbs.iterdir() if (p / "runbook.yaml").is_file()])
            done["kept"].append(f"{sub}/ ({n} Runbook{'s' if n != 1 else ''})")
    if (folder / "groups").is_dir() and any((folder / "groups").iterdir()):
        done["kept"].append("groups/ (" + ", ".join(sorted(d.name for d in (folder / "groups").iterdir())) + ")")
    if (folder / "cache").is_dir():
        done["kept"].append("cache/")
    return done


def describe_removal(done, dry_run):
    verb = "would remove" if dry_run else "removed"
    parts = []
    if done["skill_links"]:
        parts.append(f"{len(done['skill_links'])} skill links")
    if done["settings"]:
        parts.append("settings " + ", ".join(done["settings"]))
    parts += done["files"]
    line = f"{done['folder']}: {verb} " + ("; ".join(parts) if parts else "nothing (no cartoagent setup found)")
    if done["kept"]:
        line += f"; kept {', '.join(done['kept'])}"
    return line


def cmd_remove(args):
    home = paths.require_home()
    folder = Path(args.dir).expanduser().resolve()
    if _inside(folder, home):
        raise UserFixableError(f"{folder} is inside the checkout {home}, which is not a Workspace")
    named = paths.workspace_env(folder).get("CARTOAGENT_HOME")
    if named and Path(named).expanduser().resolve() != home:
        raise UserFixableError(f"{folder} is a Workspace of another checkout ({named}); run that checkout's "
                               "`cartoagent workspace remove`, or `cartoagent workspace init` here to switch it")
    done = remove_workspace(folder, home, dry_run=args.dry_run)
    cli.echo(describe_removal(done, args.dry_run))
    if not args.dry_run:
        cli.echo("Restart claude in that folder; `cartoagent workspace init` sets it up again.")
    return {**done, "dry_run": bool(args.dry_run)}


def register(subparsers):
    sub = cli.add_group(subparsers, "workspace", help="a folder outside the checkout, ready for Claude Code")
    p = sub.add_parser(
        "init", help="link the skills into DIR and write its cartoagent settings (re-run to refresh or change)",
        description="Make DIR a Workspace: link the checkout's skills into DIR/.claude/skills/, set the cartoagent "
                    f"environment in DIR/.claude/{SETTINGS} (personal, not committed), and write a short "
                    "DIR/CLAUDE.md if there is none. The Workspace holds its own work: personal Runbooks in "
                    "DIR/personal/, group repositories in DIR/groups/ (cloned there by the user with git), the cache in "
                    "DIR/cache/. Re-running "
                    "refreshes the skill links after skills are added or renamed, switches the Workspace to the "
                    "checkout it is run from, and changes only the settings given; an empty value removes one. "
                    "`cartoagent workspace remove DIR` undoes it.")
    p.add_argument("dir", nargs="?", default=".", help="the folder (default: the current one)")
    p.add_argument("--runbook", help="the Runbook this folder works on (sets CARTOAGENT_RUNBOOK; '' removes it)")
    p.add_argument("--threads", help="threads for the tools (sets CARTOAGENT_THREADS; '' removes it)")
    p.add_argument("--offline", action=argparse.BooleanOptionalAction, default=None,
                   help="no network: cached Catalog files and Extracts only (sets or removes CARTOAGENT_OFFLINE)")
    p.set_defaults(func=cmd_init)
    p = sub.add_parser(
        "remove", help="undo `workspace init` in DIR; its Runbooks, group clones and cache stay",
        description="Undo `workspace init` in DIR: remove the skill links into this checkout, the cartoagent "
                    f"settings in DIR/.claude/{SETTINGS}, the lines init added to DIR/.claude/.gitignore and the "
                    "CLAUDE.md init wrote (only if unedited). DIR/personal/, DIR/groups/, DIR/cache/ and all other files "
                    "stay. "
                    "Use --dry-run to see what would be removed.")
    p.add_argument("dir", nargs="?", default=".", help="the folder (default: the current one)")
    p.set_defaults(func=cmd_remove)
