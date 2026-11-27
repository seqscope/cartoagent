"""`cartoagent workspace init | remove [DIR]`: make a folder outside the checkout ready for your coding agent, or undo it.

A coding agent reads its instructions and its skills from the folder it starts in. A Workspace is such a folder:
its `AGENTS.md` says where the checkout and its skills are (`CLAUDE.md` is the one line `@AGENTS.md`, through
which Claude Code reads it); `.claude/skills/`, `.agents/skills/` and `.github/skills/` each hold one link per
skill of the checkout, so that every tool finds them where it looks (`--copy-skills` writes real copies into the
last two, for a tool that does not follow links); and `.claude/settings.local.json` holds the cartoagent settings
of the folder, which cartoagent reads itself, whichever agent runs it. Work done there stays there, whichever
checkout the tools come from: personal Runbooks in `personal/`, clones of group repositories in `groups/` (the
user clones them with git), the cache in `cache/`. Re-running init refreshes the skills and changes only the
settings given. `workspace remove` undoes init and keeps the Runbooks, the group clones and the cache.

Each initialised Workspace is listed in <checkout>/.claude/workspaces.json (untracked), so `cartoagent uninstall`
can find the Workspaces that use the checkout it removes.

`workspace cache` lists the extract cache (sizes per Dataset folder, or one Dataset's files) and, with
`--clear DATASET`, removes one Dataset's extracts (one Sample with -s, one region with --region).
"""

import argparse
import json
import os
import re
import shutil
from pathlib import Path

from cartoagent import agents, cli, paths, runbook
from cartoagent.errors import UserFixableError

SETTINGS = "settings.local.json"     # personal and machine-specific (absolute paths): not the shared settings.json
GITIGNORE_LINES = ("skills/", SETTINGS)
SKILLS_GITIGNORE_LINES = ("skills/",)                  # .agents/.gitignore and .github/.gitignore
# The Workspace's own .gitignore, for a user who tracks personal/ in git: group clones are separate repositories.
# `cache` has no slash at the end so that it also keeps out the link named cache in each unit of a Runbook; it
# covers the Workspace's extract cache and every Runbook's cache/ too. review/ and previews/ are copied with a
# Runbook but not kept in git (ADR 0021).
ROOT_GITIGNORE_LINES = ("personal/*/results/", "personal/*/review/", "personal/*/common/*/previews/",
                        "personal/*/items/*/previews/", "personal/*/summary/previews/", "*.llm/", "cache", "site/",
                        "groups/")
ENV_KEYS = ("CARTOAGENT_HOME", "CARTOAGENT_WORKSPACE", "CARTOAGENT_RUNBOOK", "CARTOAGENT_THREADS",
            "CARTOAGENT_OFFLINE", "CARTOAGENT_PRIVATE")      # CARTOAGENT_PRIVATE: written by earlier versions
REGISTRY = Path(".claude") / "workspaces.json"
SKILL_DIRS = agents.SKILL_DIRS
OTHER_SKILL_DIRS = tuple(d for d in SKILL_DIRS if d != agents.LINK_ONLY_DIR)

# The instructions of a Workspace, read by every coding agent (Claude Code through CLAUDE.md, the pointer below).
AGENTS_MD = """# cartoagent Workspace

- Spatial analyses here use cartoagent. Read `{home}/skills/cartoagent/SKILL.md` first (when your tool lists
  skills, load the `cartoagent` skill): it sets the ground rules and routes to the other skills.
- A skill is the file `{home}/skills/<name>/SKILL.md`. When a skill is named and your tool did not load it by
  itself, read that file yourself. `cartoagent agents skills` prints every skill with one line and its path.
- Read each skill file whole, one file per command. When your tool cuts the output ("tokens truncated"),
  read the missing lines before you go on: a cut read is not a read.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home} (`<checkout>` in the skills); its docs are there. Do not edit it from this
  folder.
- Once at the start of a session, read `{home}/AGENTS.md`, sections *Rules* and *How to work with the user*:
  they hold for all work here, and some of them are in no skill.
- Shell commands: no leading `cd`; paths relative to this folder, or absolute.
- A figure or table that a cartoagent command makes is made with that command; a script of your own is only for work
  no command does. Before you write any plotting code, look at the table *Which command makes which figure or table*
  in the core skill (`cartoagent agents figures` prints it). Never draw a dot plot, crosstab, Sankey, composition
  chart or map with your own plotting code; when the command cannot do what is asked, say so to the user.
- Hand over only notebooks that were run. Write the cell, then run it: never write cells for commands you already
  typed in the shell and leave them unrun. Before you hand over, run `cartoagent notebook run --out-of-date --all
  --runbook <name>`, without asking: it runs every notebook that is out of date or whose `.ipynb` file does not hold
  the outputs of a run. Then `cartoagent notebook status --strict --runbook <name>` and `cartoagent runbook check
  <name>` must pass. This holds for every notebook of the Runbook: one that nothing reads may stay out of date after
  an edit, but it is never handed over unrun: run it or delete it. When a notebook session cannot start, stop and
  tell the user: never write the Report or the notebooks another way.
- A public Runbook (the checkout's `runbooks/`) shows the layout only. Never copy its files or take its regions,
  gene sets, scripts, names, notebooks, claims or numbers: every result is made in your Runbook from the Dataset.
  When a public Runbook already answers what the user asks, say so and ask how to go on.
- Exact options: `cartoagent <command> --help`; never invent one.
"""
# Earlier templates of AGENTS.md: recognised so that init can refresh (and remove can delete) one nobody edited.
_OLD_AGENTS_MD = ("""# cartoagent Workspace

- Spatial analyses here use cartoagent. Read `{home}/skills/cartoagent/SKILL.md` first (when your tool lists
  skills, load the `cartoagent` skill): it sets the ground rules and routes to the other skills.
- A skill is the file `{home}/skills/<name>/SKILL.md`. When a skill is named and your tool did not load it by
  itself, read that file yourself. `cartoagent agents skills` prints every skill with one line and its path.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home} (`<checkout>` in the skills); its docs are there. Do not edit it from this
  folder.
- Once at the start of a session, read `{home}/AGENTS.md`, sections *Rules* and *How to work with the user*:
  they hold for all work here, and some of them are in no skill.
- Shell commands: no leading `cd`; paths relative to this folder, or absolute.
- A figure or table that a cartoagent command makes is made with that command; a script of your own is only for work
  no command does. Before you write any plotting code, look at the table *Which command makes which figure or table*
  in the core skill (`cartoagent agents figures` prints it). Never draw a dot plot, crosstab, Sankey, composition
  chart or map with your own plotting code; when the command cannot do what is asked, say so to the user.
- Hand over only notebooks that were run. Write the cell, then run it: never write cells for commands you already
  typed in the shell and leave them unrun. Before you hand over, run `cartoagent notebook run --out-of-date --all
  --runbook <name>`, without asking: it runs every notebook that is out of date or whose `.ipynb` file does not hold
  the outputs of a run. Then `cartoagent notebook status --strict --runbook <name>` and `cartoagent runbook check
  <name>` must pass. This holds for every notebook of the Runbook: one that nothing reads may stay out of date after
  an edit, but it is never handed over unrun: run it or delete it. When a notebook session cannot start, stop and
  tell the user: never write the Report or the notebooks another way.
- A public Runbook (the checkout's `runbooks/`) shows the layout only. Never copy its files or take its regions,
  gene sets, scripts, names, notebooks, claims or numbers: every result is made in your Runbook from the Dataset.
  When a public Runbook already answers what the user asks, say so and ask how to go on.
- Exact options: `cartoagent <command> --help`; never invent one.
""",
"""# cartoagent Workspace

- Spatial analyses here use cartoagent. Read `{home}/skills/cartoagent/SKILL.md` first (when your tool lists
  skills, load the `cartoagent` skill): it sets the ground rules and routes to the other skills.
- A skill is the file `{home}/skills/<name>/SKILL.md`. When a skill is named and your tool did not load it by
  itself, read that file yourself. `cartoagent agents skills` prints every skill with one line and its path.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home} (`<checkout>` in the skills); its docs are there. Do not edit it from this
  folder.
- Once at the start of a session, read `{home}/AGENTS.md`, sections *Rules* and *How to work with the user*:
  they hold for all work here, and some of them are in no skill.
- Shell commands: no leading `cd`; paths relative to this folder, or absolute.
- A figure or table that a cartoagent command makes is made with that command; a script of your own is only for work
  no command does. Before you write any plotting code, look at the table *Which command makes which figure or table*
  in the core skill (`cartoagent agents figures` prints it). Never draw a dot plot, crosstab, Sankey, composition
  chart or map with your own plotting code; when the command cannot do what is asked, say so to the user.
- Hand over only notebooks that were run. Write the cell, then run it: never write cells for commands you already
  typed in the shell and leave them unrun. Before you hand over, run `cartoagent notebook run --out-of-date --all
  --runbook <name>`, without asking: it runs every notebook that is out of date or whose `.ipynb` file does not hold
  the outputs of a run. Then `cartoagent notebook status --strict --runbook <name>` and `cartoagent runbook check
  <name>` must pass. This holds for every notebook of the Runbook: one that nothing reads may stay out of date after
  an edit, but it is never handed over unrun: run it or delete it. When a notebook session cannot start, stop and
  tell the user: never write the Report or the notebooks another way.
- Exact options: `cartoagent <command> --help`; never invent one.
""", """# cartoagent Workspace

- Spatial analyses here use cartoagent. Read `{home}/skills/cartoagent/SKILL.md` first (when your tool lists
  skills, load the `cartoagent` skill): it sets the ground rules and routes to the other skills.
- A skill is the file `{home}/skills/<name>/SKILL.md`. When a skill is named and your tool did not load it by
  itself, read that file yourself. `cartoagent agents skills` prints every skill with one line and its path.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home} (`<checkout>` in the skills); its docs are there. Do not edit it from this
  folder.
- Once at the start of a session, read `{home}/AGENTS.md`, sections *Rules* and *How to work with the user*:
  they hold for all work here, and some of them are in no skill.
- Shell commands: no leading `cd`; paths relative to this folder, or absolute.
- A figure or table that a cartoagent command makes is made with that command; a script of your own is only for work
  no command does. Before you write any plotting code, look at the table *Which command makes which figure or table*
  in the core skill (`cartoagent agents figures` prints it). Never draw a dot plot, crosstab, Sankey, composition
  chart or map with your own plotting code; when the command cannot do what is asked, say so to the user.
- A notebook is handed over run. Write the cell, then run it: never write cells for commands you already typed in the
  shell and leave them unrun. Before you hand over, every notebook is run as a whole (`cartoagent notebook run
  --out-of-date --all --runbook <name>`), so that its `.ipynb` file holds the outputs of that run, and `cartoagent
  notebook status --strict --runbook <name>` and `cartoagent runbook check <name>` must pass. A notebook that was
  never run is always run; you do not ask first. When a notebook session cannot start, stop and tell the user: never
  write the Report or the notebooks another way.
- Exact options: `cartoagent <command> --help`; never invent one.
""", """# cartoagent Workspace

- Spatial analyses here use cartoagent. Read `{home}/skills/cartoagent/SKILL.md` first (when your tool lists
  skills, load the `cartoagent` skill): it sets the ground rules and routes to the other skills.
- A skill is the file `{home}/skills/<name>/SKILL.md`. When a skill is named and your tool did not load it by
  itself, read that file yourself. `cartoagent agents skills` prints every skill with one line and its path.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home} (`<checkout>` in the skills); its docs are there. Do not edit it from this
  folder.
- Once at the start of a session, read `{home}/AGENTS.md`, sections *Rules* and *How to work with the user*:
  they hold for all work here, and some of them are in no skill.
- Shell commands: no leading `cd`; paths relative to this folder, or absolute.
- Exact options: `cartoagent <command> --help`; never invent one.
""", """# cartoagent Workspace

- Spatial analyses here use cartoagent. Read `{home}/skills/cartoagent/SKILL.md` first (when your tool lists
  skills, load the `cartoagent` skill): it sets the ground rules and routes to the other skills.
- A skill is the file `{home}/skills/<name>/SKILL.md`. When a skill is named and your tool did not load it by
  itself, read that file yourself. `cartoagent agents skills` prints every skill with one line and its path.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home} (`<checkout>` in the skills). Its `AGENTS.md` holds the rules for the agent
  in full, and its docs are there; do not edit it from this folder.
- Shell commands: no leading `cd`; paths relative to this folder, or absolute.
- Exact options: `cartoagent <command> --help`; never invent one.
""",)
CLAUDE_POINTER = agents.IMPORT_LINE + "\n"            # the whole CLAUDE.md of a Workspace
# Earlier templates of CLAUDE.md, from when it held the instructions itself: recognised so that init can refresh
# (and remove can delete) one nobody edited.
_OLD_CLAUDE_MD = ("""# cartoagent Workspace

- Spatial analyses here use cartoagent: load the `cartoagent` skill first; it sets the ground rules and routes to
  the other skills.
- Work stays in this folder: personal Runbooks in `personal/`, group repositories in `groups/<repo>/runbooks/`,
  the cache in `cache/`. Public Runbooks exist only in the checkout, by Promotion.
- Never run `git clone`, `fetch`, `pull` or `push` here: the user does, with `https://github.com/...` URLs; give
  them the commands. `cartoagent runbook commit` (local) only when asked.
- The cartoagent checkout is {home}. Read its docs there; do not edit it from this folder.
- Exact options: `cartoagent <command> --help`; never invent one.
""", """# cartoagent Workspace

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


def _is_template(text, templates):
    for tpl in templates:
        pieces = tpl.split("{home}")
        if re.fullmatch(r"\S+".join(re.escape(p) for p in pieces), text):
            return True
    return False


def is_template_claude_md(text):
    """True when `text` is a CLAUDE.md that init wrote and nobody edited: the pointer `@AGENTS.md`, or one of the
    earlier templates for any checkout path."""
    return text.strip() == agents.IMPORT_LINE or _is_template(text, _OLD_CLAUDE_MD)


def is_template_agents_md(text):
    """True when `text` is one of the AGENTS.md templates for any checkout path (nobody edited it)."""
    return _is_template(text, (AGENTS_MD, *_OLD_AGENTS_MD))


def skill_names(home):
    return agents.skill_names(home)


def _has_copies(dest):
    return dest.is_dir() and any(p.is_dir() and not p.is_symlink() and agents.read_marker(p) is not None
                                 for p in dest.iterdir())


def _unedited_copy(entry):
    marker = agents.read_marker(entry)
    return marker is not None and agents.tree_hashes(entry) == marker["files"]


def fill_skill_folder(home, folder, rel=agents.LINK_ONLY_DIR, copy=False):
    """Put each checkout skill into <folder>/<rel>/: a link to it, or with `copy` a real copy. Links into another
    checkout and unedited copies are replaced; links whose target is gone and unedited copies of a skill the
    checkout no longer has are dropped. A real folder of the user's own, and a copy edited by hand, are left
    alone and reported."""
    dest = folder / rel
    dest.mkdir(parents=True, exist_ok=True)
    names = skill_names(home)
    linked, copied, kept, removed = [], [], [], []
    for name in names:
        entry, target = dest / name, home / "skills" / name
        if not entry.is_symlink() and entry.exists() and not _unedited_copy(entry):
            kept.append(name)
            continue
        if entry.is_symlink():
            entry.unlink()
        elif entry.exists():
            shutil.rmtree(entry)
        if copy:
            agents.copy_skill(target, entry)
            copied.append(name)
        else:
            entry.symlink_to(target, target_is_directory=True)
            linked.append(name)
    for entry in sorted(dest.iterdir()):
        if entry.name in names:
            continue
        if entry.is_symlink() and not entry.exists():
            entry.unlink()
            removed.append(entry.name)
        elif entry.is_dir() and not entry.is_symlink() and _unedited_copy(entry):
            shutil.rmtree(entry)
            removed.append(entry.name)
    return {"mode": "copies" if copy else "links", "linked": linked, "copied": copied, "kept_own": kept,
            "removed_stale": removed}


def link_skills(home, folder):
    """Link each checkout skill into <folder>/.claude/skills/ (see `fill_skill_folder`)."""
    res = fill_skill_folder(home, folder, agents.LINK_ONLY_DIR, copy=False)
    return {k: res[k] for k in ("linked", "kept_own", "removed_stale")}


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

_OURS = ("linked", "copied", "out of date", "edited")
_USABLE = ("linked", "copied", "edited", "own")


def workspace_status(folder, home):
    """For `cartoagent doctor`: is `folder` a Workspace of `home`, and are its skills current in the three folders
    the coding agents look in? `skills`, `missing` and `stale` are those of `.claude/skills`, as before there were
    other folders: how many skills are there (linked, or the user's own), which are absent, which have a link to
    nothing or no skill behind them. `folders` gives the same three for each folder (there a skill may also be a
    copy, and `stale` includes a copy of an earlier version); `not_set_up` names the folders that hold no skill
    at all, as in a Workspace made before cartoagent worked with other coding agents."""
    if home is None or _inside(folder, home):
        return None
    states = {rel: agents.skill_folder_state(folder, home, rel) for rel in SKILL_DIRS}
    if not any(s["extra"] or any(v in _OURS or v == "dangling" for v in s["states"].values())
               for s in states.values()):
        return None
    folders = {}
    for rel, s in states.items():
        folders[rel] = {
            "skills": sum(1 for v in s["states"].values() if v in _USABLE),
            "missing": [n for n, v in s["states"].items() if v in ("missing", "other-link")],
            "stale": sorted({n for n, v in s["states"].items() if v in ("dangling", "out of date")}
                            | set(s["extra"]))}
    first = folders[agents.LINK_ONLY_DIR]
    return {"folder": str(folder), "skills": first["skills"], "missing": first["missing"], "stale": first["stale"],
            "folders": folders,
            "not_set_up": [rel for rel, f in folders.items() if not f["skills"] and not f["stale"]]}


def describe_status(ws):
    """The Workspace line of `cartoagent doctor`, from `workspace_status`: how many skills each folder holds, and
    what to run when a folder is empty or behind."""
    by_count = {}
    for rel, f in ws["folders"].items():
        if rel not in ws["not_set_up"]:
            by_count.setdefault(f["skills"], []).append(rel)
    parts = [f"{n} skills in {', '.join(rels)}" for n, rels in by_count.items()]
    if ws["not_set_up"]:
        parts.append(f"none in {', '.join(ws['not_set_up'])} (run `cartoagent workspace init` here to set up "
                     "the other coding agents)")
    line = f"workspace: {ws['folder']}  " + "; ".join(parts)
    behind = sorted({n for rel, f in ws["folders"].items() if rel not in ws["not_set_up"]
                     for n in f["missing"] + f["stale"]})
    if behind:
        shown = ", ".join(behind[:5]) + (f" and {len(behind) - 5} more" if len(behind) > 5 else "")
        line += (f"  (out of date: {shown}; run `cartoagent workspace init`; `cartoagent agents check` says what "
                 "each coding agent finds)")
    return line


def _write_md(path, text, is_template):
    """Write an instructions file that init owns: 'written' when there was none, 'refreshed' when the one there is
    an unedited template with other text, else 'kept' (the same text, or the user's own file)."""
    if not path.exists():
        how = "written"
    else:
        have = path.read_text()
        how = "refreshed" if is_template(have) and have != text else "kept"
    if how != "kept":
        path.write_text(text)
    return how


def cmd_init(args):
    home = paths.require_home()
    folder = Path(args.dir).expanduser().resolve()
    if _inside(folder, home):
        raise UserFixableError(f"{folder} is inside the checkout {home}: an agent started there already has the "
                               "instructions and the skills, so it needs no Workspace")
    if _inside(home, folder):
        raise UserFixableError(f"the checkout {home} is inside {folder}: pick a Workspace folder that does not "
                               "contain the checkout")
    folder.mkdir(parents=True, exist_ok=True)
    claude_dir = folder / ".claude"
    before = paths.workspace_env(folder).get("CARTOAGENT_HOME")

    skill_folders = {}
    for rel in SKILL_DIRS:
        if rel == agents.LINK_ONLY_DIR:
            copy = False
        elif args.copy_skills is None:
            copy = _has_copies(folder / rel)          # a re-run keeps what the folder holds: links or copies
        else:
            copy = bool(args.copy_skills)
        skill_folders[rel] = fill_skill_folder(home, folder, rel, copy=copy)
    skills = {k: skill_folders[agents.LINK_ONLY_DIR][k] for k in ("linked", "kept_own", "removed_stale")}
    env = update_settings(claude_dir / SETTINGS, home, folder, args)
    ignored = update_gitignore(claude_dir / ".gitignore")
    for rel in OTHER_SKILL_DIRS:
        ignored += update_gitignore((folder / rel).parent / ".gitignore", SKILLS_GITIGNORE_LINES)
    for d in ("personal", "groups"):
        (folder / d).mkdir(exist_ok=True)
    ignored += update_gitignore(folder / ".gitignore", ROOT_GITIGNORE_LINES)
    agents_md = _write_md(folder / agents.INSTRUCTIONS, AGENTS_MD.format(home=home), is_template_agents_md)
    md = _write_md(folder / agents.CLAUDE_FILE, CLAUDE_POINTER, is_template_claude_md)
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
    for rel, res in skill_folders.items():
        for name in res["kept_own"]:
            warnings.append(f"{rel}/{name} is your own folder (or a copy you edited), not a link; left as it is")
    if agents_md == "kept" and not is_template_agents_md((folder / agents.INSTRUCTIONS).read_text()):
        warnings.append(f"AGENTS.md is your own file and was kept; for cartoagent work add to it: read "
                        f"`{home}/skills/cartoagent/SKILL.md` first")
    if md == "kept" and not agents.instructions_state(folder)["claude_md_imports"]:
        warnings.append("CLAUDE.md is your own file and was kept; add the line `@AGENTS.md` to it so that Claude "
                        "Code reads AGENTS.md")

    cli.echo(f"Workspace {folder}  (checkout {home})")
    for rel, res in skill_folders.items():
        n, how = (len(res["copied"]), "copied") if res["mode"] == "copies" else (len(res["linked"]), "linked")
        cli.echo(f"  skills: {n} {how} into {rel}/"
                 + (f"; removed stale: {', '.join(res['removed_stale'])}" if res["removed_stale"] else ""))
    cli.echo(f"  .claude/{SETTINGS}: " + ", ".join(f"{k}={v}" for k, v in env.items())
             + "   (cartoagent reads it itself, under any agent)")
    groups = sorted(d.name for d in (folder / "groups").iterdir() if d.is_dir())
    cli.echo(f"  personal Runbooks: {folder / 'personal'}   group repositories: {folder / 'groups'} "
             f"({', '.join(groups) if groups else 'none yet: git clone https://github.com/<org>/<repository>.git groups/<repository>'})   "
             f"cache: {folder / 'cache'}")
    cli.echo(f"  AGENTS.md: {agents_md}   CLAUDE.md: {md}")
    for w in warnings:
        cli.echo(f"  note: {w}")
    cli.echo(f"Start your agent in it: cd {folder}, then claude / codex / agy ... (see docs/coding-agents.md); start a new "
             "session of the agent after changing settings. `cartoagent agents check` says what each tool finds.")
    return {"folder": str(folder), "home": str(home), "skills": skills, "skill_folders": skill_folders, "env": env,
            "groups": groups, "settings": str(claude_dir / SETTINGS), "gitignore_added": ignored,
            "agents_md": agents_md, "claude_md": md, "claude_md_written": md != "kept", "warnings": warnings}


def _remove_gitignore_lines(path, lines, done, name, dry_run):
    if not path.is_file():
        return
    rest = [line for line in path.read_text().splitlines() if line not in lines]
    empty = not any(line.strip() for line in rest)
    if not dry_run:
        if empty:
            path.unlink()
        else:
            path.write_text("".join(f"{line}\n" for line in rest))
    if empty:
        done["files"].append(name)


def remove_workspace(folder, home, dry_run=False):
    """Undo `workspace init` in `folder` for checkout `home`: the skill links into the checkout and the unedited
    skill copies in the three skill folders, the cartoagent settings, the .gitignore lines init added beside the
    skill folders, and an unedited AGENTS.md and CLAUDE.md. Runbooks, the cache and everything else stay.
    Returns what was (or, with dry_run, would be) removed."""
    folder = Path(folder).expanduser().resolve()
    done = {"folder": str(folder), "skill_links": [], "skill_folders": {}, "settings": [], "files": [], "kept": []}
    for rel in SKILL_DIRS:
        dest = folder / rel
        gone = []
        if dest.is_dir():
            for entry in sorted(dest.iterdir()):
                if entry.is_symlink():
                    if _inside(Path(os.readlink(entry)), home / "skills") or not entry.exists():
                        gone.append(entry.name)
                        if not dry_run:
                            entry.unlink()
                elif entry.is_dir() and agents.read_marker(entry) is not None:
                    if _unedited_copy(entry):
                        gone.append(entry.name)
                        if not dry_run:
                            shutil.rmtree(entry)
                    else:
                        done["kept"].append(f"{rel}/{entry.name} (a copy you edited)")
        if gone:
            done["skill_folders"][rel] = gone
    done["skill_links"] = sorted({n for names in done["skill_folders"].values() for n in names})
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
    _remove_gitignore_lines(folder / ".claude" / ".gitignore", GITIGNORE_LINES, done, ".claude/.gitignore", dry_run)
    for rel in OTHER_SKILL_DIRS:
        top = Path(rel).parent
        _remove_gitignore_lines(folder / top / ".gitignore", SKILLS_GITIGNORE_LINES, done, f"{top}/.gitignore",
                                dry_run)
    for name, is_template in ((agents.INSTRUCTIONS, is_template_agents_md),
                              (agents.CLAUDE_FILE, is_template_claude_md)):
        md = folder / name
        if md.is_file():
            if is_template(md.read_text()):
                done["files"].append(name)
                if not dry_run:
                    md.unlink()
            else:
                done["kept"].append(f"{name} (edited)")
    if not dry_run:
        for rel in SKILL_DIRS:
            for d in (folder / rel, (folder / rel).parent):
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
    per = done.get("skill_folders") or {}
    if per:
        parts.append(f"{sum(len(v) for v in per.values())} skill links or copies ({', '.join(per)})")
    elif done["skill_links"]:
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
        cli.echo("Start a new session of your agent in that folder; `cartoagent workspace init` sets it up again.")
    return {**done, "dry_run": bool(args.dry_run)}


# ---------------------------------------------------------------- workspace cache: the extract cache

def _size(n):
    """Bytes in plain units (B, KB, MB, GB, TB; 1 KB = 1000 B)."""
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


def _cache_target(ref, sample, runbook):
    """(Dataset folder name in the extract cache, Sample folder name or None, Dataset or None) for a Dataset
    reference or for a folder name the listing printed."""
    from cartoagent import molecules as M
    from cartoagent.dataset import open_dataset
    if "/" not in ref and (M.cache_root() / ref).is_dir():
        return ref, (M.safe_name(sample) if sample else None), None
    ds = open_dataset(ref, sample=sample, runbook=runbook)
    return M.dataset_key(ds), M.safe_name(ds.sample), ds


def cmd_cache(args):
    from cartoagent import molecules as M
    from cartoagent import tools
    root = M.cache_root()
    ref = args.clear or args.dataset
    if args.clear and args.dataset and args.clear != args.dataset:
        raise UserFixableError(f"--clear names {args.clear} but --dataset names {args.dataset}; name one Dataset "
                               "(--clear alone is enough)")
    if args.region and not args.clear:
        raise UserFixableError("--region picks what --clear removes; list a Dataset's extracts with --dataset")
    if not ref:
        rows = M.cached_datasets()
        cli.echo(f"extract cache: {root}")
        for r in rows:
            cli.echo(f"  {r['folder']:<40} {_size(r['bytes']):>10}  {r['files']:>5} files  "
                     f"Sample(s): {', '.join(r['samples']) or '-'}")
        if not rows:
            cli.echo("  (empty)")
        else:
            cli.echo("List one: cartoagent workspace cache -d DATASET (or a folder name above); remove one: "
                     "cartoagent workspace cache --clear DATASET")
        return {"cache": str(root), "datasets": rows, "bytes": sum(r["bytes"] for r in rows)}
    folder, sample, ds = _cache_target(ref, args.sample, args.runbook)
    rows = [r for r in M.cached_extracts(folder) if sample is None or r["sample"] in (sample, "")]
    if args.region:
        keys = sorted({r["region"] for r in rows if r["region"]})
        if args.region not in keys:
            raise UserFixableError(f"no cached region '{args.region}' for {ref}; cached regions: "
                                   f"{', '.join(keys) or '(none)'}")
        rows = [r for r in rows if r["region"] == args.region]
    if args.clear and args.region:
        rows = [r for r in rows if r["sample"]]
    total = sum(r["bytes"] for r in rows)
    cli.echo(f"extract cache of {ref}" + (f" (Sample {ds.sample})" if ds is not None else "") +
             f": {root / folder}" + (f"/{sample}" if sample else ""))
    for r in rows:
        where = f"{r['sample']}/{r['region']}" if r["region"] else (r["sample"] or ".")
        cli.echo(f"  {where:<40} {_size(r['bytes']):>10}  {r['what']}")
        for f in r["files"]:
            cli.echo(f"      {f['file']:<52} {_size(f['bytes']):>10}")
    cli.echo(f"total {_size(total)} in {sum(len(r['files']) for r in rows)} files" if rows else "  (nothing cached)")
    out = {"cache": str(root), "folder": folder, "sample": sample, "regions": rows, "bytes": total}
    if not args.clear:
        return out
    dry = bool(args.dry_run) or tools.is_dry_run()
    if args.region:            # one region folder of the Sample
        targets = [root / folder / r["sample"] / r["region"] for r in rows]
        freed = total
    elif sample is not None:   # one Sample's extracts (the Dataset's own check file stays)
        targets = [root / folder / sample]
        freed = sum(r["bytes"] for r in rows if r["sample"] == sample)
    else:                      # the whole Dataset folder
        targets = [root / folder]
        freed = total
    targets = [t for t in targets if t.exists()]
    if not dry:
        for t in targets:
            shutil.rmtree(t)
    cli.echo(("would remove " if dry else "removed ") + (", ".join(str(t) for t in targets) or "nothing") +
             (f" ({_size(freed)})" if targets else ""))
    return dict(out, cleared=[str(t) for t in targets], freed_bytes=freed if targets else 0, dry_run=dry)


def register(subparsers):
    sub = cli.add_group(subparsers, "workspace", help="a folder outside the checkout, ready for your coding agent")
    p = sub.add_parser(
        "init", help="link the skills into DIR and write its instructions and cartoagent settings (re-run to "
                     "refresh or change)",
        description="Make DIR a Workspace: link the checkout's skills into DIR/.claude/skills/, DIR/.agents/skills/ "
                    "and DIR/.github/skills/ (where Claude Code, Codex, Antigravity, Cursor, Gemini CLI and Copilot "
                    f"look), set the cartoagent environment in DIR/.claude/{SETTINGS} (personal, not committed; "
                    "cartoagent reads it itself, under any agent), and write a short DIR/AGENTS.md and a "
                    "DIR/CLAUDE.md that imports it, if there are none. The Workspace holds its own work: personal "
                    "Runbooks in "
                    "DIR/personal/, group repositories in DIR/groups/ (cloned there by the user with git), the cache in "
                    "DIR/cache/. Re-running "
                    "refreshes the skill links (or copies) after skills are added or renamed, switches the Workspace "
                    "to the "
                    "checkout it is run from, and changes only the settings given; an empty value removes one. "
                    "`cartoagent workspace remove DIR` undoes it.")
    p.add_argument("dir", nargs="?", default=".", help="the folder (default: the current one)")
    p.add_argument("--runbook", help="the Runbook this folder works on (sets CARTOAGENT_RUNBOOK; '' removes it)")
    p.add_argument("--threads", help="threads for the tools (sets CARTOAGENT_THREADS; '' removes it)")
    p.add_argument("--offline", action=argparse.BooleanOptionalAction, default=None,
                   help="no network: cached Catalog files and Extracts only (sets or removes CARTOAGENT_OFFLINE)")
    p.add_argument("--copy-skills", action=argparse.BooleanOptionalAction, default=None,
                   help="write real copies of the skills into DIR/.agents/skills/ and DIR/.github/skills/ in place "
                        "of links, for a coding agent that does not follow links (DIR/.claude/skills/ always holds "
                        "links); re-run init to refresh the copies after the skills change; --no-copy-skills goes "
                        "back to links. A copy you edited is left alone")
    p.set_defaults(func=cmd_init)
    p = sub.add_parser(
        "remove", help="undo `workspace init` in DIR; its Runbooks, group clones and cache stay",
        description="Undo `workspace init` in DIR: remove the skill links into this checkout and the unedited "
                    "skill copies (DIR/.claude/skills/, DIR/.agents/skills/, DIR/.github/skills/), the cartoagent "
                    f"settings in DIR/.claude/{SETTINGS}, the lines init added to the .gitignore beside each skill "
                    "folder, and the AGENTS.md and CLAUDE.md init wrote (only if unedited). DIR/personal/, "
                    "DIR/groups/, DIR/cache/ and all other files "
                    "stay. "
                    "Use --dry-run to see what would be removed.")
    p.add_argument("dir", nargs="?", default=".", help="the folder (default: the current one)")
    p.set_defaults(func=cmd_remove)
    p = sub.add_parser(
        "cache", help="list the cached molecule extracts (sizes per Dataset, or one Dataset's files) or clear one "
                      "Dataset's",
        description="The extract cache (<cache>/extracts/, the cache `cartoagent doctor` prints) keeps every "
                    "molecule table, hexagon, cell and boundary extract a command made, one folder per Dataset "
                    "Sample and region (all = the whole Sample, else one ROI), so that later commands are fast. "
                    "Without options: each Dataset folder with its size. -d DATASET: that Dataset's extracts, file "
                    "by file with sizes. --clear DATASET: remove that Dataset's extracts (one Sample with -s, one "
                    "region with --region); the next command that needs them extracts them again. A folder name "
                    "the listing prints may stand for the Dataset (no Catalog needed). --dry-run shows what would "
                    "be removed.")
    p.add_argument("--dataset", "-d", type=cli.stripped, metavar="DATASET",
                   help="list this Dataset's extracts (an Alias, a CartoStore id, a Catalog or Run directory, as "
                        "for other commands, or a folder name the plain listing prints)")
    p.add_argument("--sample", "-s", type=cli.stripped,
                   help="only this Sample of a Multi-sample dataset (required to open one with several Samples)")
    p.add_argument("--runbook", type=cli.stripped, default=None, help="Runbook whose Aliases name Datasets")
    p.add_argument("--clear", type=cli.stripped, metavar="DATASET",
                   help="remove this Dataset's cached extracts; the Dataset is named in the flag itself, so "
                        "nothing is removed by a listing")
    p.add_argument("--region", type=cli.stripped, metavar="KEY",
                   help="with --clear: remove only this region folder (all, or an ROI's key as the listing prints)")
    p.set_defaults(func=cmd_cache)
