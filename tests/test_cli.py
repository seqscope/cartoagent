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


def test_doctor_says_whether_notebooks_can_run_here(run_json, monkeypatch, capsys):
    """One line, and `notebooks` in the result: yes; yes without a local connection in a shell that refuses
    them (a coding agent's sandbox); no, with what to tell the user, when the kernel is asked for there."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    import socket

    from cartoagent.notebook import runner
    monkeypatch.delenv(runner.ENV_SESSION, raising=False)
    code, payload = run_json("doctor", "--offline")
    nbs = payload["result"]["notebooks"]
    assert code == 0 and (nbs["ok"], nbs["way"], nbs["local_connection"]) == (True, "kernel", True)
    assert nbs["text"] == "notebooks can run here: yes"

    def bind(self, address):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(socket.socket, "bind", bind)
    with pytest.raises(SystemExit) as e:
        cli.main(["doctor", "--offline"])
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("notebooks can run here")]
    assert e.value.code == 0 and lines == [
        "notebooks can run here: yes (this shell may not open local connections, so notebooks run without one; "
        "the notebooks and results come out the same. JupyterLab, `cartoagent notebook open`, needs a terminal "
        "of your own)"]
    monkeypatch.setenv(runner.ENV_SESSION, "kernel")
    code, payload = run_json("doctor", "--offline")
    nbs = payload["result"]["notebooks"]
    assert code == 0 and (nbs["ok"], nbs["way"], nbs["local_connection"]) == (False, None, False)
    assert nbs["text"].startswith(
        "notebooks can run here: no: this shell may not open a local connection, which a notebook session needs "
        "(your coding agent runs its commands in a sandbox). Do not work around it, and do not write the Report "
        "or the notebooks another way. Tell the user to allow local network access for commands in their tool, "
        "or to run this themselves in a terminal: cartoagent notebook run --out-of-date --all --runbook NAME")
    # without the notebook extra: no, with the way to install it
    monkeypatch.setitem(__import__("sys").modules, "nbclient", None)
    nbs = run_json("doctor", "--offline")[1]["result"]["notebooks"]
    assert nbs["ok"] is False and nbs["text"] == (
        "notebooks can run here: no (install the notebook extra: pip install 'cartoagent[notebook]')")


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
