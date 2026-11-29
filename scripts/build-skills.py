#!/usr/bin/env python3
"""Copy the skills kept in cartoagent-lite into skills/.

Usage:
    python3 scripts/build-skills.py [--check] [--skills DIR] [--lite-skills DIR] [--list FILE]

A skill that both packages have is kept once, in the lite/ submodule (lite/skills/<name>/), and listed in
scripts/shared-skills.txt. The rule: every file under lite/skills/<name>/ is copied to the same path under
skills/<name>/. In that folder cartoagent owns only reference/cartoagent.md and anything under
reference/cartoagent/; such a file must not exist in lite, and must exist in cartoagent (reference/cartoagent.md).
Any other file in skills/<name>/ that lite does not have is removed. The copies are tracked files, not links, so
that Windows, a pip install and Docker get them as they are.

Default run: copy what is missing or different, remove strays, print one line each; exit 1 if a problem remains
(listed), else 0. --check writes nothing, prints what a run would do and exits 1 if there is anything to do.
Standard library only, so it runs with any python3. scripts/check-skills.py fails on a stale copy (rule
shared-copy); `make skills` runs this script, then that one.
"""

import argparse
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKIP = {"__pycache__", ".DS_Store"}
OWN_FILE = "reference/cartoagent.md"     # cartoagent's own commands page in a shared skill's folder
OWN_DIR = "reference/cartoagent/"
EMPTY_LITE = "lite/ is empty; run: git submodule update --init lite"


def shared_names(list_file):
    """Skill names of the list file: one per line, # starts a comment."""
    names = []
    for line in Path(list_file).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.append(line)
    return names


def owned(rel):
    """True for a path (relative to the skill folder, with /) that cartoagent owns."""
    return rel == OWN_FILE or rel.startswith(OWN_DIR)


def _files(folder):
    """{relative path with /: Path} of the files under folder, skipping caches."""
    folder = Path(folder)
    if not folder.is_dir():
        return {}
    return {p.relative_to(folder).as_posix(): p for p in sorted(folder.rglob("*"))
            if p.is_file() and not SKIP & set(p.relative_to(folder).parts)}


def plan(skills_dir, lite_skills_dir, names):
    """[(action, skill, rel, why)]: action is copy (missing or different bytes), remove (a file of skills/<name>/
    that lite does not have and cartoagent does not own) or problem (rel is '' or the file it is about)."""
    out = []
    for name in names:
        src, dst = Path(lite_skills_dir) / name, Path(skills_dir) / name
        if not (src / "SKILL.md").is_file():
            out.append(("problem", name, "SKILL.md", f"lite has no skills/{name}/SKILL.md"))
            continue
        have, want = _files(dst), _files(src)
        for rel in want:
            if owned(rel):
                out.append(("problem", name, rel, f"lite/skills/{name}/{rel} is cartoagent's own file: "
                                                  "it must not be in lite"))
        for rel, p in want.items():
            if owned(rel):
                continue
            if rel not in have:
                out.append(("copy", name, rel, "missing"))
            elif have[rel].read_bytes() != p.read_bytes():
                out.append(("copy", name, rel, "differs"))
        for rel in have:
            if rel not in want and not owned(rel):
                out.append(("remove", name, rel, "not in lite"))
        if OWN_FILE not in have:
            out.append(("problem", name, OWN_FILE, f"skills/{name}/{OWN_FILE} is missing: "
                                                   "cartoagent's commands page for this skill"))
    return out


def lite_is_empty(lite_skills_dir):
    d = Path(lite_skills_dir)
    return not d.is_dir() or not any(d.iterdir())


def main(argv=None):
    ap = argparse.ArgumentParser(description="Copy the skills kept in lite/skills/ into skills/ "
                                             "(the names in scripts/shared-skills.txt).")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 if a copy is stale")
    ap.add_argument("--skills", default=str(REPO / "skills"), help="cartoagent's skills folder (default: skills/)")
    ap.add_argument("--lite-skills", default=str(REPO / "lite" / "skills"),
                    help="lite's skills folder (default: lite/skills/)")
    ap.add_argument("--list", default=str(REPO / "scripts" / "shared-skills.txt"),
                    help="the list of shared skills (default: scripts/shared-skills.txt)")
    a = ap.parse_args(argv)
    if lite_is_empty(a.lite_skills):
        print(EMPTY_LITE, file=sys.stderr)
        return 1
    names = shared_names(a.list)
    steps = plan(a.skills, a.lite_skills, names)
    problems = [s for s in steps if s[0] == "problem"]
    if a.check:
        for action, name, rel, why in steps:
            print(f"[skills] {action} {name}/{rel}: {why}")
        if not steps:
            print(f"[skills] {len(names)} shared skill(s) up to date")
        return 1 if steps else 0
    for action, name, rel, why in steps:
        src, dst = Path(a.lite_skills) / name / rel, Path(a.skills) / name / rel
        if action == "copy":
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            print(f"[skills] copied {name}/{rel}")
        elif action == "remove":
            dst.unlink()
            print(f"[skills] removed {name}/{rel} ({why})")
    for _, name, rel, why in problems:
        print(f"[skills] problem: {why}", file=sys.stderr)
    if problems:
        return 1
    print(f"[skills] {len(names)} shared skill(s) up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
