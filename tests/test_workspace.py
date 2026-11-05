import json

from cartoagent.commands import doctor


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
    assert env == {"CARTOAGENT_HOME": str(checkout), "CARTOAGENT_THREADS": "4"}
    assert not (ws / ".claude" / "settings.json").exists()
    assert (ws / ".claude" / ".gitignore").read_text().splitlines() == ["skills/", "settings.local.json"]
    assert "cartoagent" in (ws / "CLAUDE.md").read_text()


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
