"""Skills kept in cartoagent-lite and copied into skills/ (docs/adr/0022-cartoagent-lite-is-the-base.md):
scripts/build-skills.py copies them, and scripts/check-skills.py (rule shared-copy) fails on a stale copy, a stray
file, a missing reference/cartoagent.md, a cartoagent.md inside lite, and a SKILL.md that does not say which
commands page to follow. Made-up folders in tmp_path; the last tests read the repository. Offline."""

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILD = REPO / "scripts" / "build-skills.py"
CHECK = REPO / "scripts" / "check-skills.py"
FOLLOW = "**Commands.** If `reference/cartoagent.md` is in this folder, follow it. Otherwise follow `reference/lite.md`."
SKILL = f"---\nname: demo\ndescription: >\n  A demo. Use for \"demo\".\n---\n\n# Demo\n\n{FOLLOW}\n"


def _run(script, *args):
    r = subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True, cwd=REPO)
    return r.returncode, r.stdout, r.stderr


def _setup(tmp_path):
    """A made-up lite/skills/demo/ and skills/demo/ holding only cartoagent's own page."""
    lite, skills = tmp_path / "lite" / "skills", tmp_path / "skills"
    (lite / "demo" / "reference").mkdir(parents=True)
    (lite / "demo" / "SKILL.md").write_text(SKILL)
    (lite / "demo" / "reference" / "lite.md").write_text("# lite commands\n")
    (lite / "demo" / "reference" / "procedure.md").write_text("# procedure\n")
    (skills / "demo" / "reference").mkdir(parents=True)
    (skills / "demo" / "reference" / "cartoagent.md").write_text("# cartoagent commands\n")
    shared = tmp_path / "shared-skills.txt"
    shared.write_text("# a comment\ndemo\n")
    return lite, skills, shared


def _build(lite, skills, shared, *extra):
    return _run(BUILD, "--skills", skills, "--lite-skills", lite, "--list", shared, *extra)


def _check(lite, skills, shared):
    code, out, _ = _run(CHECK, skills, "--lite-skills", lite, "--shared", shared, "--no-commands", "--json")
    return code, json.loads(out)["findings"]


def test_build_copies_every_file_and_leaves_cartoagent_md(tmp_path):
    lite, skills, shared = _setup(tmp_path)
    code, out, _ = _build(lite, skills, shared)
    assert code == 0, out
    assert "[skills] copied demo/SKILL.md" in out and "1 shared skill(s) up to date" in out
    for rel in ("SKILL.md", "reference/lite.md", "reference/procedure.md"):
        assert (skills / "demo" / rel).read_bytes() == (lite / "demo" / rel).read_bytes()
    assert (skills / "demo" / "reference" / "cartoagent.md").read_text() == "# cartoagent commands\n"
    code, out, _ = _build(lite, skills, shared)
    assert code == 0 and "copied" not in out and "removed" not in out
    assert _build(lite, skills, shared, "--check")[0] == 0
    assert _check(lite, skills, shared) == (0, [])


def test_a_hand_edited_copy_fails_both_checks(tmp_path):
    lite, skills, shared = _setup(tmp_path)
    _build(lite, skills, shared)
    copy = skills / "demo" / "SKILL.md"
    copy.write_text(copy.read_text() + "a hand edit\n")
    code, out, _ = _build(lite, skills, shared, "--check")
    assert code == 1 and "copy demo/SKILL.md: differs" in out
    assert copy.read_text().endswith("a hand edit\n")                 # --check writes nothing
    code, findings = _check(lite, skills, shared)
    assert code == 1 and len(findings) == 1
    assert findings[0]["rule"] == "shared-copy" and findings[0]["file"] == "skills/demo/SKILL.md"
    assert "differs from lite/skills/demo/SKILL.md" in findings[0]["text"]
    assert _build(lite, skills, shared)[0] == 0 and _check(lite, skills, shared) == (0, [])


def test_a_stray_file_is_found_and_removed(tmp_path):
    lite, skills, shared = _setup(tmp_path)
    _build(lite, skills, shared)
    stray = skills / "demo" / "reference" / "old.md"
    stray.write_text("left over\n")
    code, findings = _check(lite, skills, shared)
    assert code == 1 and [f["file"] for f in findings] == ["skills/demo/reference/old.md"]
    assert "not in lite/skills/demo/" in findings[0]["text"]
    code, out, _ = _build(lite, skills, shared)
    assert code == 0 and "removed demo/reference/old.md" in out and not stray.exists()


def test_cartoagent_md_missing_or_in_lite(tmp_path):
    lite, skills, shared = _setup(tmp_path)
    _build(lite, skills, shared)
    own = skills / "demo" / "reference" / "cartoagent.md"
    own.unlink()
    code, findings = _check(lite, skills, shared)
    assert code == 1 and [f["file"] for f in findings] == ["skills/demo/reference/cartoagent.md"]
    assert "missing" in findings[0]["text"]
    assert _build(lite, skills, shared)[0] == 1                         # a problem the build cannot fix
    own.write_text("# cartoagent commands\n")
    (lite / "demo" / "reference" / "cartoagent.md").write_text("# must not be here\n")
    code, findings = _check(lite, skills, shared)
    assert code == 1 and len(findings) == 1 and "must not be in lite" in findings[0]["text"]
    assert findings[0]["file"] == "lite/skills/demo/reference/cartoagent.md"


def test_a_skill_md_without_the_follow_line(tmp_path):
    lite, skills, shared = _setup(tmp_path)
    (lite / "demo" / "SKILL.md").write_text(SKILL.replace(FOLLOW, "Follow the commands page."))
    _build(lite, skills, shared)
    code, findings = _check(lite, skills, shared)
    assert code == 1 and [f["text"] for f in findings] == ["a shared SKILL.md must say which commands page to follow"]


def test_an_allow_comment_does_not_hide_the_rule(tmp_path):
    lite, skills, shared = _setup(tmp_path)
    _build(lite, skills, shared)
    copy = skills / "demo" / "SKILL.md"
    copy.write_text(copy.read_text() + "<!-- check-skills: allow shared-copy (a test) -->\n")
    code, findings = _check(lite, skills, shared)
    assert code == 1 and [f["rule"] for f in findings] == ["shared-copy"]


def test_an_empty_lite_folder(tmp_path):
    lite, skills, shared = _setup(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    code, _, err = _build(empty, skills, shared)
    assert code == 1 and "git submodule update --init lite" in err
    code, findings = _check(empty, skills, shared)
    assert code == 1 and "git submodule update --init lite" in findings[0]["text"]


def test_other_folders_are_not_checked_without_both_options(tmp_path):
    lite, skills, shared = _setup(tmp_path)                              # nothing copied: stale everywhere
    code, out, _ = _run(CHECK, skills, "--no-commands", "--json")
    assert code == 0 and json.loads(out)["findings"] == []
    code, out, _ = _run(CHECK, skills, "--lite-skills", lite, "--no-commands", "--json")
    assert code == 0


# ---------------------------------------------------------------- the repository

def test_repository_shared_skills_are_up_to_date():
    names = [line.split("#")[0].strip() for line in (REPO / "scripts" / "shared-skills.txt").read_text().splitlines()]
    names = [n for n in names if n]
    assert names, "scripts/shared-skills.txt lists no skill"
    for name in names:
        assert (REPO / "lite" / "skills" / name / "SKILL.md").is_file(), name
        assert (REPO / "skills" / name / "SKILL.md").is_file(), name
        assert (REPO / "skills" / name / "reference" / "cartoagent.md").is_file(), name
    code, out, _ = _run(BUILD, "--check")
    assert code == 0, out
