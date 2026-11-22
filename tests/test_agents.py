"""`cartoagent agents check | skills` and cartoagent/agents.py: what each coding agent finds in a folder."""
import os
import shutil
from pathlib import Path

import pytest
import yaml

from cartoagent import agents, cli

REPO = Path(__file__).resolve().parents[1]
DESCRIPTION = ("Find regions of a Sample for cartoagent. Use for \"find the glomeruli\", e.g. compact structures, "
               "and before any per-region table: " + "more words " * 20)


def _skill(home, name, description=DESCRIPTION, body="# body\n"):
    d = home / "skills" / name
    d.mkdir(parents=True)
    front = yaml.safe_dump({"name": name, "description": description}, sort_keys=False, width=100)
    (d / "SKILL.md").write_text(f"---\n{front}---\n\n{body}")
    return d


def _checkout_files(home, names=("cartoagent", "define-regions")):
    """The instruction files and the tracked, relative skill links of a checkout (scripts/link-skills.sh)."""
    for n in names:
        _skill(home, n)
    (home / "pyproject.toml").write_text("[project]\nname = 'cartoagent'\n")
    (home / "AGENTS.md").write_text("# cartoagent: instructions for the agent\n")
    (home / "CLAUDE.md").write_text("@AGENTS.md\n")
    for rel in agents.SKILL_DIRS:
        (home / rel).mkdir(parents=True)
        for n in names:
            (home / rel / n).symlink_to(Path("..") / ".." / "skills" / n)


def _tool(rep, name):
    return next(t for t in rep["tools"] if t["tool"] == name)


def test_agent_name(monkeypatch):
    monkeypatch.delenv("CARTOAGENT_AGENT", raising=False)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    assert agents.agent_name() == "agent" and agents.provider() == "agent" and not agents.is_claude_code()
    assert agents.named_other_agent() is None
    monkeypatch.setenv("CLAUDECODE", "1")
    assert agents.agent_name() == "Claude Code agent" and agents.provider() == "claude-code-agent"
    monkeypatch.setenv("CARTOAGENT_AGENT", "  Codex agent ")
    assert agents.agent_name() == "Codex agent" and agents.provider() == "agent"
    assert agents.named_other_agent() == "Codex agent"
    monkeypatch.setenv("CARTOAGENT_AGENT", "Claude Code agent")
    assert agents.named_other_agent() is None and agents.is_claude_code()
    for name in ("Claude agent", "claude", "claude-code"):
        monkeypatch.setenv("CARTOAGENT_AGENT", name)
        assert agents.is_claude_code() and agents.named_other_agent() is None, name
        assert agents.provider() == "claude-code-agent"
    monkeypatch.setenv("CARTOAGENT_AGENT", "Claude in another tool")
    assert agents.named_other_agent() == "Claude in another tool" and agents.provider() == "agent"


def test_recorded_names_follow_the_agent(monkeypatch, tmp_path):
    """A candidate list and a verdict written in agent mode carry the name of the agent of the session."""
    from cartoagent.annotate import verify as V
    from cartoagent.commands._annotate import candidates
    raw = {"candidates": [{"label": "Principal Cell", "alias": "PC", "kind": "cell_type",
                           "description": "collecting duct", "canonical_markers": ["AQP2", "AQP3"]}]}
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.setenv("CARTOAGENT_AGENT", "Codex agent")
    by = candidates.ingest(raw, "human", "kidney", "either", root=tmp_path, write=False)[1]["generated_by"]
    assert (by["provider"], by["author"], V.agent()) == ("agent", "Codex agent", "Codex agent")
    monkeypatch.delenv("CARTOAGENT_AGENT")
    monkeypatch.setenv("CLAUDECODE", "1")
    by = candidates.ingest(raw, "human", "kidney", "either", root=tmp_path, write=False)[1]["generated_by"]
    assert (by["provider"], by["author"], V.agent()) == ("claude-code-agent", "Claude Code agent",
                                                         "Claude Code agent")
    by = candidates.ingest(raw, "human", "kidney", "either", author="Reviewer A", root=tmp_path,
                           write=False)[1]["generated_by"]
    assert (by["provider"], by["author"]) == ("claude-code-agent", "Reviewer A")     # as before


def test_table_of_tools():
    names = [t["name"] for t in agents.TOOLS]
    assert names == ["Claude Code", "Codex", "Antigravity", "Copilot (VS Code)", "Copilot CLI", "Cursor",
                     "Gemini CLI"]
    assert {t["program"] for t in agents.TOOLS} == {"claude", "codex", "agy", "code", "copilot", "agent", "gemini"}
    # following links to skill folders is in the documentation of these two only
    assert [t["name"] for t in agents.TOOLS if t["follows_links"]] == ["Claude Code", "Codex"]
    for t in agents.TOOLS:
        assert set(t["skills"]) <= set(agents.SKILL_DIRS) and t["skills"]
        assert t["instructions"] in ("AGENTS.md", "CLAUDE.md")
    assert [t["name"] for t in agents.TOOLS if t["instructions"] == "CLAUDE.md"] == ["Claude Code"]


def test_check_marks_links_for_tools_not_known_to_follow_them(run_json, checkout, tmp_path, capsys):
    """Links in the folder of a tool whose documentation does not say it follows links are marked, with the
    way out; copies are not marked; a CLAUDE.md of an earlier `workspace init` is not called the user's own."""
    from cartoagent.commands import workspace
    _skill(checkout, "cartoagent")
    ws = tmp_path / "ws2"
    run_json("workspace", "init", str(ws))
    rep = run_json("agents", "check", str(ws))[1]["result"]
    marked = [t["tool"] for t in rep["tools"] if t["links_not_documented"]]
    assert marked == ["Antigravity", "Copilot (VS Code)", "Copilot CLI", "Cursor", "Gemini CLI"]
    capsys.readouterr()
    with pytest.raises(SystemExit):
        cli.main(["agents", "check", str(ws)])
    out = capsys.readouterr().out
    assert "linked (.agents/skills) *" in out and "linked (.claude/skills) *" not in out
    assert "* Antigravity, Copilot (VS Code)" in out and "workspace init --copy-skills` here" in out
    run_json("workspace", "init", str(ws), "--copy-skills")
    rep = run_json("agents", "check", str(ws))[1]["result"]
    assert not any(t["links_not_documented"] for t in rep["tools"])
    # a Workspace made by an earlier version: CLAUDE.md held the instructions, there is no AGENTS.md
    old = tmp_path / "old"
    (old / ".claude" / "skills").mkdir(parents=True)
    (old / ".claude" / "skills" / "cartoagent").symlink_to(checkout / "skills" / "cartoagent")
    (old / "CLAUDE.md").write_text(workspace._OLD_CLAUDE_MD[0].format(home=checkout))
    rep = agents.check(old, checkout)
    assert rep["instructions"]["claude_md_earlier"]
    assert _tool(rep, "Claude Code")["instructions"] == "CLAUDE.md (written by an earlier cartoagent)"
    (old / "CLAUDE.md").write_text("# my own notes\n")
    assert _tool(agents.check(old, checkout), "Claude Code")["instructions"].startswith("CLAUDE.md (your own")


def test_kernel_connection_file_stays_in_the_cache(tmp_path, monkeypatch):
    """`notebook run` starts a kernel; its connection file goes to the cartoagent cache (in a Workspace,
    <Workspace>/cache/kernels), not to Jupyter's folder under the user's home, so that an agent whose commands
    may write only inside its folder can run a notebook."""
    pytest.importorskip("nbclient")
    from cartoagent.notebook import runner
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    one, two = runner._kernel_manager(), runner._kernel_manager()
    for km in (one, two):
        path = Path(km.connection_file)
        assert path.parent == (tmp_path / "cache" / "kernels").resolve() and path.name.startswith("kernel-")
    assert one.connection_file != two.connection_file


def test_skills_equals_the_folders(run_json, checkout):
    _skill(checkout, "cartoagent", description="Core skill for cartoagent: sets the ground rules. Load it first.")
    _skill(checkout, "define-regions")
    (checkout / "skills" / "not-a-skill").mkdir()                # no SKILL.md: not listed
    code, payload = run_json("agents", "skills")
    assert code == 0
    rows = payload["result"]["skills"]
    assert [r["name"] for r in rows] == ["cartoagent", "define-regions"]
    for r in rows:
        assert r["path"] == str(checkout / "skills" / r["name"] / "SKILL.md") and Path(r["path"]).is_file()
        assert len(r["summary"]) <= agents.SUMMARY_CHARS and "\n" not in r["summary"]
    assert rows[0]["summary"] == "Core skill for cartoagent: sets the ground rules."
    assert rows[1]["summary"] == "Find regions of a Sample for cartoagent."
    assert rows[1]["description_chars"] == len(" ".join(DESCRIPTION.split()))
    code, payload = run_json("agents", "skills", "define-regions")
    assert code == 0 and [r["name"] for r in payload["result"]["skills"]] == ["define-regions"]
    code, payload = run_json("agents", "skills", "nothing")
    assert code == 4 and "cartoagent, define-regions" in payload["message"]


def test_first_sentence_is_cut():
    long = "word " * 80
    cut = agents.first_sentence(long)
    assert len(cut) == agents.SUMMARY_CHARS and cut.endswith("...")
    assert agents.first_sentence("One.\nTwo.") == "One."
    assert agents.first_sentence("") == ""


def test_real_skill_index_matches_the_real_folders():
    """The printed index is read from the files, so it cannot drift from skills/: one row per folder with a
    SKILL.md, the name of the folder, a one-line summary and the path of the file."""
    rows = agents.skill_index(REPO)
    folders = sorted(d.name for d in (REPO / "skills").iterdir() if (d / "SKILL.md").is_file())
    assert [r["name"] for r in rows] == folders and folders
    for r in rows:
        assert r["summary"] and r["description_chars"] <= 1024 and r["lines"] < 500, r["name"]
        assert agents._front_matter(Path(r["path"]).read_text()).get("name") == r["name"]


def test_check_in_the_checkout(run_json, checkout, monkeypatch):
    _checkout_files(checkout)
    monkeypatch.chdir(checkout / "skills")                        # anywhere inside the checkout
    monkeypatch.setattr(shutil, "which", lambda prog: f"/usr/local/bin/{prog}" if prog == "codex" else None)
    code, payload = run_json("agents", "check")
    assert code == 0
    rep = payload["result"]
    assert set(rep) >= {"folder", "home", "instructions", "tools", "skills"}
    assert rep["kind"] == "checkout" and Path(rep["folder"]) == checkout.resolve()
    ins = rep["instructions"]
    assert ins["bytes"] == (checkout / "AGENTS.md").stat().st_size and ins["within_limit"]
    assert ins["claude_md_imports"]
    assert rep["skills"] == {"count": 2, "description_chars": 2 * len(" ".join(DESCRIPTION.split())),
                             "description_limit": agents.DESCRIPTIONS_LIMIT}
    assert [t["tool"] for t in rep["tools"]] == [t["name"] for t in agents.TOOLS]
    for t in rep["tools"]:
        assert t["instructions_ok"] and t["skills_ok"], t
        assert t["skills"].startswith("2 of 2 linked")
        assert t["program_found"] == (t["program"] == "codex")
    assert _tool(rep, "Claude Code")["instructions"] == "CLAUDE.md -> AGENTS.md"
    assert _tool(rep, "Codex")["instructions"] == "AGENTS.md"
    assert _tool(rep, "Codex")["skills_folder"] == ".agents/skills"
    assert _tool(rep, "Copilot (VS Code)")["skills_folder"] == ".github/skills"
    assert "context.fileName" in _tool(rep, "Gemini CLI")["note"]


def test_check_prints_one_row_per_tool_and_runs_nothing(checkout, monkeypatch, capsys):
    _checkout_files(checkout)
    monkeypatch.chdir(checkout)
    monkeypatch.setattr(shutil, "which", lambda prog: None)
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("agents check must run nothing"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("agents check must run nothing"))
    with pytest.raises(SystemExit) as e:
        cli.main(["agents", "check"])
    out = capsys.readouterr().out
    assert e.value.code == 0
    for t in agents.TOOLS:
        assert any(line.startswith(t["name"]) and f"{t['program']}: not found" in line for line in out.splitlines())
    assert "AGENTS.md, 41 bytes; CLAUDE.md imports it" in out and "the checkout" in out
    assert "Nothing was run" in out
    assert "notebooks can run here: " in out


def test_check_says_whether_notebooks_can_run_here(run_json, checkout, monkeypatch):
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    import socket

    from cartoagent.notebook import runner
    _checkout_files(checkout)
    monkeypatch.chdir(checkout)
    monkeypatch.delenv(runner.ENV_SESSION, raising=False)
    nbs = run_json("agents", "check")[1]["result"]["notebooks"]
    assert (nbs["ok"], nbs["way"], nbs["text"]) == (True, "kernel", "notebooks can run here: yes")

    def bind(self, address):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(socket.socket, "bind", bind)        # a shell that may not open a local connection
    nbs = run_json("agents", "check")[1]["result"]["notebooks"]
    assert (nbs["ok"], nbs["way"], nbs["local_connection"]) == (True, "pipes", False)
    assert nbs["text"].startswith("notebooks can run here: yes (this shell may not open local connections")
    monkeypatch.setenv(runner.ENV_SESSION, "kernel")
    code, payload = run_json("agents", "check")
    nbs = payload["result"]["notebooks"]
    assert code == 0 and nbs["ok"] is False
    assert nbs["text"].startswith("notebooks can run here: no: this shell may not open a local connection")
    assert "Tell the user to allow local network access for commands in their tool" in nbs["text"]


def test_check_reports_what_is_missing(run_json, checkout, monkeypatch):
    _checkout_files(checkout)
    (checkout / "CLAUDE.md").write_text("my own rules\n")
    (checkout / ".github" / "skills" / "define-regions").unlink()
    (checkout / "AGENTS.md").write_text("x" * (agents.INSTRUCTIONS_LIMIT + 1))
    monkeypatch.chdir(checkout)
    rep = run_json("agents", "check")[1]["result"]
    assert not rep["instructions"]["within_limit"] and not rep["instructions"]["claude_md_imports"]
    assert "does not import" in _tool(rep, "Claude Code")["instructions"]
    vs = _tool(rep, "Copilot (VS Code)")
    assert not vs["skills_ok"] and vs["skills"] == "1 of 2 linked; missing: define-regions"
    assert _tool(rep, "Copilot CLI")["skills_ok"]                 # it also reads .claude/skills
    assert _tool(rep, "Copilot CLI")["skills_folder"] == ".claude/skills"
    (checkout / "AGENTS.md").unlink()
    rep = run_json("agents", "check")[1]["result"]
    assert not _tool(rep, "Codex")["instructions_ok"] and _tool(rep, "Codex")["instructions"] == "none"


def test_check_in_a_workspace_links_copies_and_copies_out_of_date(run_json, checkout, tmp_path, monkeypatch):
    for n in ("cartoagent", "define-regions"):
        _skill(checkout, n)
    ws = tmp_path / "analysis"
    assert run_json("workspace", "init", str(ws))[0] == 0
    (ws / "sub").mkdir()
    monkeypatch.delenv("CARTOAGENT_WORKSPACE")
    monkeypatch.chdir(ws / "sub")
    rep = run_json("agents", "check")[1]["result"]
    assert rep["kind"] == "workspace" and Path(rep["folder"]) == ws.resolve()
    assert rep["instructions"]["claude_md_imports"] and rep["instructions"]["within_limit"]
    assert all(t["instructions_ok"] and t["skills_ok"] and t["skills"] == "2 of 2 linked" for t in rep["tools"])

    assert run_json("workspace", "init", str(ws), "--copy-skills")[0] == 0
    rep = run_json("agents", "check", str(ws))[1]["result"]
    assert _tool(rep, "Claude Code")["skills"] == "2 of 2 linked"
    assert _tool(rep, "Codex")["skills"] == "2 of 2 copied" and _tool(rep, "Codex")["skills_ok"]
    assert _tool(rep, "Copilot (VS Code)")["skills"] == "2 of 2 copied"

    (checkout / "skills" / "cartoagent" / "SKILL.md").write_text("---\nname: cartoagent\ndescription: New.\n---\n")
    rep = run_json("agents", "check", str(ws))[1]["result"]
    codex = _tool(rep, "Codex")
    assert not codex["skills_ok"] and codex["skills"] == "1 of 2 copied; out of date: cartoagent"
    assert rep["skill_folders"][".agents/skills"]["states"] == {"cartoagent": "out of date",
                                                                "define-regions": "copied"}
    assert _tool(rep, "Claude Code")["skills_ok"]                 # links never go out of date
    assert _tool(rep, "Cursor")["skills_ok"] and _tool(rep, "Cursor")["skills_folder"] == ".claude/skills"
    assert run_json("workspace", "init", str(ws))[0] == 0         # a re-run refreshes the copies
    assert _tool(run_json("agents", "check", str(ws))[1]["result"], "Codex")["skills"] == "2 of 2 copied"


def test_check_of_a_plain_folder(run_json, checkout, tmp_path, monkeypatch):
    _skill(checkout, "cartoagent")
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.delenv("CARTOAGENT_WORKSPACE")
    code, payload = run_json("agents", "check", str(plain))
    rep = payload["result"]
    assert code == 0 and rep["kind"] == "folder"
    assert not any(t["instructions_ok"] or t["skills_ok"] for t in rep["tools"])
    assert not list(plain.iterdir())                              # nothing was written


def test_the_real_checkout_is_ready_for_every_tool(monkeypatch):
    """The repository itself: when AGENTS.md and the three link folders are there, every tool reaches them."""
    if not (REPO / "AGENTS.md").is_file() or not all((REPO / d).is_dir() for d in agents.SKILL_DIRS):
        pytest.skip("AGENTS.md or a skill folder of the checkout is not there yet")
    monkeypatch.setenv("CARTOAGENT_HOME", str(REPO))
    rep = agents.check(REPO, REPO)
    assert rep["instructions"]["within_limit"] and rep["instructions"]["claude_md_imports"]
    n = rep["skills"]["count"]
    for t in rep["tools"]:
        assert t["instructions_ok"] and t["skills_ok"] and t["skills"] == f"{n} of {n} linked", t
    assert os.path.basename(_tool(rep, "Claude Code")["skills_folder"]) == "skills"
