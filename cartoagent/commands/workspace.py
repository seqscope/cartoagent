"""`cartoagent workspace init [DIR]`: make a folder outside the checkout ready for Claude Code.

Claude Code loads skills from the folder it starts in. A Workspace is such a folder: its `.claude/skills/` links to
the checkout's skills, its `.claude/settings.local.json` sets the cartoagent environment for every session started
there, and a short CLAUDE.md says to load the core skill first. Everything lives inside the folder, so deleting
`.claude/` and CLAUDE.md undoes it. Re-running init refreshes the skill links and changes only the settings given.
"""

import argparse
import json
import os
from pathlib import Path

from cartoagent import cli, paths, runbook
from cartoagent.errors import UserFixableError

SETTINGS = "settings.local.json"     # personal and machine-specific (absolute paths): not the shared settings.json
GITIGNORE_LINES = ("skills/", SETTINGS)

CLAUDE_MD = """# cartoagent Workspace

- Spatial analyses here use cartoagent: load the `cartoagent` skill first; it sets the ground rules and routes to
  the other skills.
- The cartoagent checkout is {home}. Read its docs there; do not edit it from this folder.
- Exact options: `cartoagent <command> --help`; never invent one.
"""


def _inside(child, parent):
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def skill_names(home):
    root = home / "skills"
    return sorted(d.name for d in root.iterdir() if (d / "SKILL.md").is_file()) if root.is_dir() else []


def link_skills(home, folder):
    """Link each checkout skill into <folder>/.claude/skills/; drop links whose target is gone. Real files or
    directories of the same name are left alone and reported."""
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


def update_settings(path, home, args):
    """Merge the cartoagent environment into <folder>/.claude/settings.local.json. An option not given keeps its
    current value; an empty value (or --no-offline) removes it."""
    cfg = json.loads(path.read_text()) if path.is_file() else {}
    env = cfg.setdefault("env", {})
    env["CARTOAGENT_HOME"] = str(home)
    wanted = {"CARTOAGENT_RUNBOOK": args.runbook, "CARTOAGENT_THREADS": args.threads,
              "CARTOAGENT_PRIVATE": (str(Path(args.private).expanduser().resolve()) if args.private else args.private),
              "CARTOAGENT_OFFLINE": None if args.offline is None else ("1" if args.offline else "")}
    for key, val in wanted.items():
        if val is None:
            continue
        if val == "":
            env.pop(key, None)
        else:
            env[key] = str(val)
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    return env


def update_gitignore(path):
    have = path.read_text().splitlines() if path.is_file() else []
    add = [line for line in GITIGNORE_LINES if line not in have]
    if add:
        path.write_text("".join(f"{line}\n" for line in [*have, *add]))
    return add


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
    folder.mkdir(parents=True, exist_ok=True)
    claude_dir = folder / ".claude"

    skills = link_skills(home, folder)
    env = update_settings(claude_dir / SETTINGS, home, args)
    ignored = update_gitignore(claude_dir / ".gitignore")
    claude_md = folder / "CLAUDE.md"
    wrote_md = not claude_md.exists()
    if wrote_md:
        claude_md.write_text(CLAUDE_MD.format(home=home))

    warnings = []
    rb = env.get("CARTOAGENT_RUNBOOK")
    if rb and rb not in {r["name"] for r in runbook.list_all()}:
        warnings.append(f"no Runbook named {rb} yet (create it with `cartoagent runbook new {rb}`)")
    for name in skills["kept_own"]:
        warnings.append(f".claude/skills/{name} is your own folder, not a link; left as it is")

    cli.echo(f"Workspace {folder}  (checkout {home})")
    cli.echo(f"  skills: {len(skills['linked'])} linked into .claude/skills/"
             + (f"; removed stale: {', '.join(skills['removed_stale'])}" if skills["removed_stale"] else ""))
    cli.echo(f"  .claude/{SETTINGS}: " + ", ".join(f"{k}={v}" for k, v in env.items()))
    cli.echo("  CLAUDE.md: " + ("written" if wrote_md else "kept (already there)"))
    for w in warnings:
        cli.echo(f"  note: {w}")
    cli.echo(f"Start Claude Code in it:  cd {folder} && claude   (restart claude after changing settings)")
    return {"folder": str(folder), "home": str(home), "skills": skills, "env": env,
            "settings": str(claude_dir / SETTINGS), "gitignore_added": ignored, "claude_md_written": wrote_md,
            "warnings": warnings}


def register(subparsers):
    sub = cli.add_group(subparsers, "workspace", help="a folder outside the checkout, ready for Claude Code")
    p = sub.add_parser(
        "init", help="link the skills into DIR and write its cartoagent settings (re-run to refresh or change)",
        description="Make DIR a Workspace: link the checkout's skills into DIR/.claude/skills/, set the cartoagent "
                    f"environment in DIR/.claude/{SETTINGS} (personal, not committed), and write a short "
                    "DIR/CLAUDE.md if there is none. Re-running refreshes the skill links after skills are added "
                    "or renamed, and changes only the settings given; an empty value removes one. Delete "
                    "DIR/.claude/ and DIR/CLAUDE.md to undo.")
    p.add_argument("dir", nargs="?", default=".", help="the folder (default: the current one)")
    p.add_argument("--runbook", help="the Runbook this folder works on (sets CARTOAGENT_RUNBOOK; '' removes it)")
    p.add_argument("--private", help="the private repository, when it is not <checkout>/private "
                                     "(sets CARTOAGENT_PRIVATE; '' removes it)")
    p.add_argument("--threads", help="threads for the tools (sets CARTOAGENT_THREADS; '' removes it)")
    p.add_argument("--offline", action=argparse.BooleanOptionalAction, default=None,
                   help="no network: cached Catalog files and Extracts only (sets or removes CARTOAGENT_OFFLINE)")
    p.set_defaults(func=cmd_init)
