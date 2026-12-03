"""The files through which a coding agent gets cartoagent's instructions and skills in the checkout: AGENTS.md (the
one source), CLAUDE.md (one line that imports it), the skill links in the three folders agents look in, and the
front-matter limits every agent accepts. Offline; reads the checkout only."""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SKILLS = REPO / "skills"
SKILL_DIRS = (".claude/skills", ".agents/skills", ".github/skills")
MAX_INSTRUCTIONS_BYTES = 24_000      # the smallest per-file limit among the agents that read AGENTS.md
MAX_DESCRIPTION_CHARS = 450          # one skill
MAX_DESCRIPTIONS_TOTAL = 16_000      # all skills: about what Codex (2% of the context window) gives its list on a
                                     # 200,000-token window; Claude Code gives 1% and then drops descriptions of the
                                     # least used skills (docs/adr/0017-any-coding-agent.md)
INSTRUCTION_NAMES = {"agents.md", "claude.md", "gemini.md"}
SKIP_DIRS = {".git", ".venv", "site", "extern", "node_modules", "__pycache__", ".pytest_cache"}
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _skill_names():
    return sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md"))


def _front_matter(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path}: no front matter"
    end = text.index("\n---", 4)
    return yaml.safe_load(text[4:end]), text


def test_agents_md_is_the_instructions_and_fits_every_agent():
    path = REPO / "AGENTS.md"
    assert path.is_file() and not path.is_symlink()
    data = path.read_bytes()
    assert len(data) < MAX_INSTRUCTIONS_BYTES, f"AGENTS.md is {len(data)} bytes; keep it under {MAX_INSTRUCTIONS_BYTES}"
    text = data.decode("utf-8")
    assert text.startswith("# cartoagent: instructions for the agent\n")
    for heading in ("## Skills", "## Rules", "## How to work with the user", "## Development"):
        assert f"\n{heading}\n" in text, heading
    # an agent that loads no skills is told where they are
    assert "skills/cartoagent/SKILL.md" in text and "cartoagent agents skills" in text


def test_claude_md_only_imports_agents_md():
    path = REPO / "CLAUDE.md"
    assert path.is_file() and not path.is_symlink()
    assert path.read_text(encoding="utf-8") == "@AGENTS.md\n"


def test_no_second_copy_of_the_instructions():
    for name in ("GEMINI.md", ".github/copilot-instructions.md", ".cursor/rules", ".agents/rules"):
        assert not (REPO / name).exists(), f"{name} would be a copy of AGENTS.md"


def test_no_other_file_is_taken_for_instructions():
    """A coding agent also reads AGENTS.md (CLAUDE.md, GEMINI.md) in the folders below the root, and on a file
    system that ignores letter case docs/agents.md is such a file: a page for people must not carry one of
    these names in any letter case. The one exception is lite/AGENTS.md.
    There is no lite/CLAUDE.md: Claude Code would read it as well whenever it works on a file under lite/."""
    found = []
    for folder, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        found += [str(Path(folder, f).relative_to(REPO)) for f in files if f.lower() in INSTRUCTION_NAMES]
    # lite/AGENTS.md is cartoagent-lite's own (the submodule is a repository that Codex also opens by itself); it
    # is read only by an agent started inside lite/, and it sends that agent to this checkout's AGENTS.md.
    assert sorted(found) == ["AGENTS.md", "CLAUDE.md"] + (["lite/AGENTS.md"] if (REPO / "lite" / "AGENTS.md").is_file()
                                                           else []), found


def test_the_pointer_is_not_tracked_without_what_it_points_to():
    """CLAUDE.md is one line that imports AGENTS.md. Once that line is staged or committed, AGENTS.md and the
    skill links of the three folders must be in the index too: a commit of the tracked files only would give
    a clone no instructions."""
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")

    def git(*args):
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)

    staged = git("show", ":CLAUDE.md")
    if staged.returncode != 0 or staged.stdout.strip() != "@AGENTS.md":
        pytest.skip("the one-line CLAUDE.md is not staged or committed yet")
    tracked = set(git("ls-files", "AGENTS.md", *SKILL_DIRS).stdout.split("\n"))
    need = ["AGENTS.md"] + [f"{folder}/{name}" for folder in SKILL_DIRS for name in _skill_names()]
    missing = [p for p in need if p not in tracked]
    assert not missing, f"`git add` these together with CLAUDE.md: {missing[:6]} ({len(missing)} in all)"


@pytest.mark.parametrize(
    "rule",
    [
        "Local outputs only", "ANTHROPIC_API_KEY", "Never ask for the key or print it",
        "never sign in for the user", "always Unlisted, never Public", "Private by default",
        "never run `git clone`, `fetch`, `pull` or `push`", "Never commit or push the checkout unless asked",
        "Public data only", "punkst first", "Never modify `extern/punkst`, `extern/pmpoint` or `extern/spatula`",
        "Skills are generic, by request type", "Use the glossary", "Exit code 3 means ask the user",
        "Never start a command with `cd`", "do not build file paths from variables", "not with `sed`, `awk` or",
        "If you start\n  helper agents, give them these rules", "Ask when a decision is scientific or ambiguous",
        "Targeted iteration", "Look at every figure you produce", "Never\n  describe a figure you did not see",
        "ask before `notebook\n  run --all`", "never\n  `python -c`", "`cartoagent figures accept` only on the user's word",
        "never compute from the map", "Report honestly", "never on your own judgement",
        "there is no Decisions section", "cartoagent runbook transcript <name>",
    ],
)
def test_rules_of_the_instructions_are_kept(rule):
    assert rule in (REPO / "AGENTS.md").read_text(encoding="utf-8")


def test_there_are_skills():
    names = _skill_names()
    assert "cartoagent" in names and len(names) >= 10


@pytest.mark.parametrize("folder", SKILL_DIRS)
def test_every_skill_is_linked_in_each_folder_and_nothing_else(folder):
    dest = REPO / folder
    assert dest.is_dir(), f"{folder} is missing: run scripts/link-skills.sh"
    names = _skill_names()
    found = sorted(p.name for p in dest.iterdir() if not p.name.startswith("."))
    assert found == names, f"{folder}: run scripts/link-skills.sh"
    for name in names:
        link = dest / name
        assert link.is_symlink(), f"{folder}/{name} is not a link"
        assert os.readlink(link) == f"../../skills/{name}", f"{folder}/{name} is not a relative link to its skill"
        assert link.resolve() == (SKILLS / name).resolve()
        assert (link / "SKILL.md").is_file()


def test_skill_links_are_not_hidden_from_git():
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    paths = [f"{folder}/{name}" for folder in SKILL_DIRS for name in _skill_names()] + ["AGENTS.md", "CLAUDE.md"]
    r = subprocess.run(["git", "-C", str(REPO), "check-ignore", "--no-index", *paths], capture_output=True, text=True)
    assert r.returncode == 1 and not r.stdout.strip(), f".gitignore hides: {r.stdout}"


@pytest.mark.parametrize("name", _skill_names())
def test_skill_front_matter_is_accepted_by_every_agent(name):
    meta, text = _front_matter(SKILLS / name / "SKILL.md")
    assert sorted(meta) == ["description", "name"], f"{name}: front matter holds only name and description"
    assert meta["name"] == name
    assert 1 <= len(name) <= 64 and NAME.match(name), f"{name}: lowercase letters, digits and single hyphens"
    description = " ".join(str(meta["description"]).split())
    assert 1 <= len(description) <= MAX_DESCRIPTION_CHARS, f"{name}: description is {len(description)} characters"
    assert len(str(meta["description"]).strip()) <= 1024
    assert 'Use for "' in description, f"{name}: the description names the requests it answers"
    assert len(text.splitlines()) < 500, f"{name}: SKILL.md has {len(text.splitlines())} lines"


def test_skill_descriptions_fit_the_list_an_agent_shows_its_model():
    """A tool gives the list of skills a budget and cuts descriptions beyond it (their ends first, where the
    requests are named). All descriptions together stay under the smallest known budget."""
    total = sum(len(" ".join(str(_front_matter(SKILLS / name / "SKILL.md")[0]["description"]).split()))
                for name in _skill_names())
    assert total < MAX_DESCRIPTIONS_TOTAL, f"the skill descriptions are {total} characters together"


def test_link_script_names_the_three_folders():
    text = (REPO / "scripts" / "link-skills.sh").read_text(encoding="utf-8")
    for folder in SKILL_DIRS:
        assert folder in text


def test_the_checkouts_gitignore_hides_the_cache_link_review_and_previews_of_a_public_runbook(tmp_path):
    """A unit of a Runbook holds a link named cache (ADR 0021). A pattern `cache/` matches folders only, so the
    link of a Public Runbook would show up as a new file; review/ and previews/ are copied but never tracked."""
    import shutil
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    repo = tmp_path / "repo"
    unit = repo / "runbooks" / "toy" / "items" / "01-panel"
    (repo / "runbooks" / "toy" / "cache" / "items" / "01-panel").mkdir(parents=True)
    (unit / "notebooks").mkdir(parents=True)
    (unit / "cache").symlink_to("../../cache/items/01-panel")
    shutil.copy(REPO / ".gitignore", repo / ".gitignore")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    hidden = ["runbooks/toy/items/01-panel/cache", "runbooks/toy/cache/items/01-panel/a.tsv",
              "runbooks/toy/summary/cache", "runbooks/toy/review/index.html",
              "runbooks/toy/items/01-panel/previews/01-panel/maps--a.png",
              "runbooks/toy/common/01-tiles/previews/01-tiles/a.png", "runbooks/toy/summary/previews/summary/a.png"]
    for rel in hidden:
        r = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", rel])
        assert r.returncode == 0, f".gitignore does not hide {rel}"
    for rel in ("runbooks/toy/items/01-panel/notebooks/01-panel.ipynb", "runbooks/toy/items/01-panel/results/a.png",
                "runbooks/toy/index.html"):
        r = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", rel])
        assert r.returncode == 1, f".gitignore hides {rel}"
