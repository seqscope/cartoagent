import pytest

from cartoagent import cli
from cartoagent.commands import doctor


def test_commands_are_discovered():
    p = cli.build_parser()
    sub = next(a for a in p._actions if a.dest == "command")
    assert {"doctor", "repo", "runbook", "workspace", "uninstall"} <= set(sub.choices)
    assert "private" not in sub.choices


def test_json_success_payload(run_json, monkeypatch):
    monkeypatch.setattr(doctor, "_probe", lambda url, timeout=10: (True, "HTTP 200"))
    code, payload = run_json("doctor")
    assert code == 0
    assert payload["ok"] is True and payload["command"] == "doctor"
    assert set(payload["result"]["tools"]) == {"punkst", "pmpoint", "spatula", "pmtiles"}
    assert payload["result"]["network"]["cartostore"] is True


def test_group_without_subcommand_is_usage_error(run_json):
    code, payload = run_json("runbook")
    assert code == 2 and payload["error"] == "UsageError"


def test_bad_option_is_usage_error_in_json(run_json):
    code, payload = run_json("doctor", "--no-such-option")
    assert code == 2 and payload["ok"] is False


def test_no_command_prints_help(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main([])
    assert e.value.code == 2


def test_user_fixable_error_exit_4(run_json, checkout):
    code, payload = run_json("runbook", "check", "does-not-exist")
    assert code == 4 and payload["error"] == "UserFixableError"


def test_strict_doctor_fails_without_tools(run_json, monkeypatch, tmp_path):
    from cartoagent import tools
    monkeypatch.setattr(tools, "find_binary", lambda t: None)
    code, payload = run_json("doctor", "--offline", "--strict")
    assert code == 4 and "missing tools" in payload["message"]
