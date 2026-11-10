import json
import subprocess

from cartoagent import paths
from cartoagent.commands import doctor, workspace


def _skills(home, *names):
    for n in names:
        d = home / "skills" / n
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {n}\n---\n")


def test_init_links_skills_and_writes_settings(run_json, checkout, tmp_path):
    _skills(checkout, "cartoagent", "define-regions")
    ws = tmp_path / "analysis"
    code, payload = run_json("workspace", "init", str(ws), "--threads", "4")
    assert code == 0
    links = ws / ".claude" / "skills"
    assert sorted(p.name for p in links.iterdir()) == ["cartoagent", "define-regions"]
    assert (links / "cartoagent").resolve() == (checkout / "skills" / "cartoagent").resolve()
    env = json.loads((ws / ".claude" / "settings.local.json").read_text())["env"]
    assert env == {"CARTOAGENT_HOME": str(checkout), "CARTOAGENT_WORKSPACE": str(ws), "CARTOAGENT_THREADS": "4"}
    assert not (ws / ".claude" / "settings.json").exists()
    assert (ws / ".claude" / ".gitignore").read_text().splitlines() == ["skills/", "settings.local.json"]
    assert "cartoagent" in (ws / "CLAUDE.md").read_text()
    assert (ws / "personal").is_dir() and (ws / "groups").is_dir()
    assert {"cache/", "groups/", "personal/*/results/"} <= set((ws / ".gitignore").read_text().splitlines())


def test_rerun_refreshes_links_and_keeps_unspecified_settings(run_json, checkout, tmp_path):
    _skills(checkout, "cartoagent", "old-skill")
    ws = tmp_path / "analysis"
    run_json("workspace", "init", str(ws), "--threads", "4", "--offline")
    (ws / "CLAUDE.md").write_text("mine\n")
    settings = ws / ".claude" / "settings.local.json"
    cfg = json.loads(settings.read_text())
    cfg["permissions"] = {"allow": ["Bash(ls:*)"]}           # the user's own settings survive a re-run
    settings.write_text(json.dumps(cfg))
    (checkout / "skills" / "old-skill" / "SKILL.md").unlink()
    (checkout / "skills" / "old-skill").rmdir()
    _skills(checkout, "new-skill")

    code, payload = run_json("workspace", "init", str(ws), "--no-offline", "--runbook", "kidney")
    assert code == 0
    assert sorted(p.name for p in (ws / ".claude" / "skills").iterdir()) == ["cartoagent", "new-skill"]
    assert payload["result"]["skills"]["removed_stale"] == ["old-skill"]
    cfg = json.loads(settings.read_text())
    assert cfg["permissions"] == {"allow": ["Bash(ls:*)"]}
    assert cfg["env"]["CARTOAGENT_THREADS"] == "4" and cfg["env"]["CARTOAGENT_RUNBOOK"] == "kidney"
    assert "CARTOAGENT_OFFLINE" not in cfg["env"]
    assert (ws / "CLAUDE.md").read_text() == "mine\n"
    assert any("no Runbook named kidney" in w for w in payload["result"]["warnings"])

    run_json("workspace", "init", str(ws), "--runbook", "")
    assert "CARTOAGENT_RUNBOOK" not in json.loads(settings.read_text())["env"]


def test_own_skill_folder_is_left_alone(run_json, checkout, tmp_path):
    _skills(checkout, "cartoagent")
    own = tmp_path / "analysis" / ".claude" / "skills" / "cartoagent"
    own.mkdir(parents=True)
    (own / "SKILL.md").write_text("my own\n")
    code, payload = run_json("workspace", "init", str(tmp_path / "analysis"))
    assert code == 0 and (own / "SKILL.md").read_text() == "my own\n"
    assert payload["result"]["skills"]["kept_own"] == ["cartoagent"]


def test_folder_inside_checkout_is_refused(run_json, checkout):
    _skills(checkout, "cartoagent")
    code, payload = run_json("workspace", "init", str(checkout / "sub"))
    assert code == 4 and payload["error"] == "UserFixableError"


def test_doctor_reports_an_out_of_date_workspace(run_json, checkout, tmp_path, monkeypatch):
    _skills(checkout, "cartoagent")
    ws = tmp_path / "analysis"
    run_json("workspace", "init", str(ws))
    _skills(checkout, "added-later")
    monkeypatch.chdir(ws)
    monkeypatch.setattr(doctor, "_probe", lambda url, timeout=10: (True, "HTTP 200"))
    code, payload = run_json("doctor", "--offline")
    assert code == 0
    assert payload["result"]["workspace"] == {"folder": str(ws.resolve()), "skills": 1,
                                              "missing": ["added-later"], "stale": []}


def _plain_terminal(monkeypatch, folder):
    """A terminal outside Claude Code: no settings environment, only the current directory."""
    for v in ("CARTOAGENT_WORKSPACE", "CARTOAGENT_CACHE", "CARTOAGENT_PRIVATE"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(folder)


def test_work_stays_in_the_workspace(run_json, checkout, tmp_path, monkeypatch):
    _skills(checkout, "cartoagent")
    ws = tmp_path / "analysis"
    run_json("workspace", "init", str(ws))
    (ws / "sub").mkdir()
    _plain_terminal(monkeypatch, ws / "sub")              # found by walking up from a subfolder
    assert paths.workspace_dir() == ws.resolve() and paths.personal_dir() == ws.resolve() / "personal"
    assert paths.cache_dir() == ws.resolve() / "cache"
    code, payload = run_json("runbook", "new", "igan-glomeruli")
    assert code == 0 and payload["result"]["location"] == "personal"
    assert (ws / "personal" / "igan-glomeruli" / "runbook.yaml").is_file()
    assert not list((checkout / "runbooks").iterdir())
    rows = run_json("runbook", "list")[1]["result"]["runbooks"]
    assert [(r["name"], r["location"]) for r in rows] == [("igan-glomeruli", "personal")]


def test_no_workspace_inside_the_checkout_or_for_another_checkout(run_json, checkout, tmp_path, monkeypatch):
    _skills(checkout, "cartoagent")
    other = tmp_path / "other"
    (other / ".claude").mkdir(parents=True)
    (other / ".claude" / "settings.local.json").write_text(json.dumps({"env": {"CARTOAGENT_HOME": "/elsewhere"}}))
    _plain_terminal(monkeypatch, other)
    assert paths.workspace_dir() is None and paths.personal_dir() is None
    assert paths.cache_dir() == checkout / "cache"
    monkeypatch.chdir(checkout)
    assert paths.workspace_dir() is None
    code, payload = run_json("workspace", "init", str(tmp_path))   # would contain the checkout
    assert code == 4


def test_init_switches_checkout_and_migrates_settings(run_json, checkout, tmp_path):
    _skills(checkout, "cartoagent")
    ws = tmp_path / "analysis"
    (ws / ".claude" / "skills").mkdir(parents=True)
    old = tmp_path / "old-checkout"
    (old / "skills" / "cartoagent").mkdir(parents=True)
    (ws / ".claude" / "skills" / "cartoagent").symlink_to(old / "skills" / "cartoagent")
    (ws / ".claude" / "settings.local.json").write_text(json.dumps(
        {"env": {"CARTOAGENT_HOME": str(old), "CARTOAGENT_PRIVATE": str(ws)}}))
    (ws / "CLAUDE.md").write_text(workspace._OLD_CLAUDE_MD[-1].format(home=old))
    (ws / "runbooks" / "early").mkdir(parents=True)                 # a Runbook made by an earlier version
    (ws / "runbooks" / "early" / "runbook.yaml").write_text("name: early\n")
    code, payload = run_json("workspace", "init", str(ws))
    assert code == 0
    res = payload["result"]
    assert (ws / ".claude" / "skills" / "cartoagent").resolve() == (checkout / "skills" / "cartoagent").resolve()
    assert res["claude_md"] == "refreshed" and str(checkout) in (ws / "CLAUDE.md").read_text()
    assert "CARTOAGENT_PRIVATE" not in res["env"] and res["env"]["CARTOAGENT_WORKSPACE"] == str(ws.resolve())
    assert any("now uses" in w for w in res["warnings"])
    assert any("earlier version" in w and "personal/" in w for w in res["warnings"])


def test_workspace_remove_keeps_the_work(run_json, checkout, tmp_path, monkeypatch):
    _skills(checkout, "cartoagent", "define-regions")
    ws = tmp_path / "analysis"
    run_json("workspace", "init", str(ws), "--threads", "2")
    settings = ws / ".claude" / "settings.local.json"
    cfg = json.loads(settings.read_text())
    cfg["permissions"] = {"allow": ["Bash(ls:*)"]}
    settings.write_text(json.dumps(cfg))
    _plain_terminal(monkeypatch, ws)
    run_json("runbook", "new", "keep-me")
    assert workspace.registered(checkout) == [str(ws.resolve())]

    code, payload = run_json("--dry-run", "workspace", "remove", str(ws))
    assert code == 0 and payload["result"]["dry_run"] and (ws / "CLAUDE.md").exists()
    code, payload = run_json("workspace", "remove", str(ws))
    assert code == 0
    res = payload["result"]
    assert sorted(res["skill_links"]) == ["cartoagent", "define-regions"]
    assert "CLAUDE.md" in res["files"] and not (ws / "CLAUDE.md").exists()
    assert json.loads(settings.read_text()) == {"permissions": {"allow": ["Bash(ls:*)"]}}
    assert (ws / "personal" / "keep-me" / "runbook.yaml").is_file()
    assert any(k.startswith("personal/ (1 Runbook)") for k in res["kept"])
    assert not (ws / ".claude" / "skills").exists()
    assert workspace.registered(checkout) == []
    assert paths.workspace_dir() is None


def test_uninstall_removes_link_and_workspaces_only(run_json, checkout, tmp_path, monkeypatch):
    _skills(checkout, "cartoagent")
    (checkout / ".venv" / "bin").mkdir(parents=True)
    (checkout / ".venv" / "bin" / "cartoagent").write_text("#!/bin/sh\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "cartoagent").symlink_to(checkout / ".venv" / "bin" / "cartoagent")
    monkeypatch.setenv("CARTOAGENT_BIN_DIR", str(bindir))
    ws1, ws2 = tmp_path / "a", tmp_path / "b"
    run_json("workspace", "init", str(ws1))
    run_json("workspace", "init", str(ws2))
    (ws2 / "CLAUDE.md").write_text("my notes\n")
    priv = checkout / "private"                                        # left by an earlier version
    (priv / "runbooks" / "old-work").mkdir(parents=True)
    (priv / "runbooks" / "old-work" / "runbook.yaml").write_text("name: old-work\n")
    subprocess.run(["git", "init", "-q", str(priv)], check=True)

    code, payload = run_json("--dry-run", "uninstall")
    assert code == 0 and (bindir / "cartoagent").is_symlink() and (ws1 / ".claude" / "skills").exists()
    code, payload = run_json("uninstall")
    assert code == 0
    res = payload["result"]
    assert res["command_link"]["action"] == "remove" and not (bindir / "cartoagent").exists()
    assert {w["folder"] for w in res["workspaces"]} == {str(ws1.resolve()), str(ws2.resolve())}
    assert not (ws1 / ".claude").exists() and (ws1 / "personal").is_dir()
    assert (ws2 / "CLAUDE.md").read_text() == "my notes\n"          # edited: kept
    assert res["private"]["runbooks"] == 1
    assert any("uncommitted" in w for w in res["warnings"])
    assert checkout.is_dir()                                           # never deletes the checkout


def test_uninstall_keeps_a_link_to_another_installation(run_json, checkout, tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "cartoagent").symlink_to(tmp_path / "elsewhere" / "cartoagent")
    monkeypatch.setenv("CARTOAGENT_BIN_DIR", str(bindir))
    code, payload = run_json("uninstall")
    assert code == 0 and payload["result"]["command_link"]["action"] == "keep"
    assert (bindir / "cartoagent").is_symlink()


def test_doctor_warns_when_another_cartoagent_comes_first_on_path(tmp_path, monkeypatch):
    import os
    import sys
    from pathlib import Path
    ours_dir = str(Path(sys.executable).parent)
    old = tmp_path / "oldvenv" / "bin"
    old.mkdir(parents=True)
    (old / "cartoagent").write_text("#!/bin/sh\n")
    (old / "cartoagent").chmod(0o755)
    shadowed = doctor.command_on_path(os.pathsep.join([str(old), ours_dir]))
    assert shadowed["first"] == str(old / "cartoagent") and not shadowed["is_ours"] and shadowed["ours_on_path"]
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "oldvenv"))
    assert "pip uninstall cartoagent" in doctor._shadow_advice(shadowed)
    fine = doctor.command_on_path(os.pathsep.join([ours_dir, str(old)]))
    assert fine["is_ours"]
    assert doctor.command_on_path(str(tmp_path / "nothing"))["first"] is None
