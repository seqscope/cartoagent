import os
import subprocess
import sys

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


# ---------------------------------------------------------------- no network, no writable home folder

from cartoagent.dataset import NO_NETWORK_ADVICE as ADVICE   # noqa: E402


def test_doctor_without_network_says_what_to_do(run_json, monkeypatch, capsys):
    monkeypatch.setattr(doctor, "_probe", lambda url, timeout=10: (
        False, "[Errno 8] nodename nor servname provided, or not known"))
    code, payload = run_json("doctor")
    assert code == 0 and payload["result"]["network"] == {
        "cartostore": False, "detail": "[Errno 8] nodename nor servname provided, or not known", "advice": ADVICE}
    with pytest.raises(SystemExit):
        cli.main(["doctor"])
    lines = capsys.readouterr().out.splitlines()
    at = lines.index("CartoStore: NOT reachable ([Errno 8] nodename nor servname provided, or not known)")
    assert lines[at + 1] == "  " + ADVICE
    # the server answered, with an error: the network is there, so the advice would be wrong
    monkeypatch.setattr(doctor, "_probe", lambda url, timeout=10: (False, "HTTP 503"))
    assert "advice" not in run_json("doctor")[1]["result"]["network"]
    monkeypatch.setattr(doctor, "_probe", lambda url, timeout=10: (True, "HTTP 200"))
    assert "advice" not in run_json("doctor")[1]["result"]["network"]


@pytest.fixture
def locked_home(tmp_path, monkeypatch, checkout):
    """A home folder that cannot be written (what a coding agent's sandbox gives), with neither variable set."""
    home = tmp_path / "locked-home"
    home.mkdir()
    home.chmod(0o555)
    if os.access(home, os.W_OK):
        home.chmod(0o755)
        pytest.skip("this user may write everywhere")
    monkeypatch.setenv("HOME", str(home))
    for var in ("MPLCONFIGDIR", "IPYTHONDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(var, "")
    yield home
    home.chmod(0o755)


def test_config_folders_go_under_the_cache_when_home_is_not_writable(locked_home, workspace, tmp_path, monkeypatch):
    cache = tmp_path / "cache"                                     # CARTOAGENT_CACHE of the `checkout` fixture
    applied = cli.use_writable_config_folders()
    assert applied == {"MPLCONFIGDIR": str(cache / "config" / "matplotlib"),
                       "IPYTHONDIR": str(cache / "config" / "ipython")}
    assert all(os.environ[k] == v and os.path.isdir(v) for k, v in applied.items())
    assert cli.use_writable_config_folders() == {}                 # a variable that is set is left alone
    # without CARTOAGENT_CACHE the folders are under the Workspace's cache
    for var in ("MPLCONFIGDIR", "IPYTHONDIR"):
        monkeypatch.setenv(var, "")
    monkeypatch.delenv("CARTOAGENT_CACHE")
    assert cli.use_writable_config_folders()["MPLCONFIGDIR"] == str(workspace.resolve() / "cache" / "config"
                                                                    / "matplotlib")
    # one that the user set is kept, the other is still set
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mine"))
    monkeypatch.setenv("IPYTHONDIR", "")
    assert list(cli.use_writable_config_folders()) == ["IPYTHONDIR"]
    assert os.environ["MPLCONFIGDIR"] == str(tmp_path / "mine")


def test_config_folders_are_left_alone_when_home_is_writable(tmp_path, monkeypatch, checkout):
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("MPLCONFIGDIR", "IPYTHONDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(var, "")
    assert cli.use_writable_config_folders() == {}
    assert os.environ["MPLCONFIGDIR"] == "" and not (tmp_path / "cache" / "config").exists()
    assert not (tmp_path / ".matplotlib").exists()                 # looking creates nothing


def test_matplotlib_and_child_processes_use_the_folders(locked_home, tmp_path):
    """In a fresh process, as `cartoagent` starts: matplotlib takes the folder with no warning, and a process the
    command starts (a notebook session, a step) inherits both variables."""
    pytest.importorskip("matplotlib")
    code = ("import os, subprocess, sys, warnings\n"
            "warnings.simplefilter('error')\n"
            "from cartoagent import cli\n"
            "assert 'matplotlib' not in sys.modules\n"
            "cli.use_writable_config_folders()\n"
            "import matplotlib\n"
            "print(matplotlib.get_configdir())\n"
            "print(subprocess.run([sys.executable, '-c', 'import os; print(os.environ[\"IPYTHONDIR\"])'],\n"
            "                     capture_output=True, text=True).stdout.strip())\n")
    res = subprocess.run([sys.executable, "-P", "-c", code], capture_output=True, text=True, env=dict(os.environ))
    assert res.returncode == 0, res.stderr
    assert res.stdout.split() == [str(tmp_path / "cache" / "config" / "matplotlib"),
                                  str(tmp_path / "cache" / "config" / "ipython")]
    assert "not a writable directory" not in res.stderr


# ---------------------------------------------------------------- an option without its value

def test_option_without_its_value_says_what_it_takes(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["info", "some-dataset", "--genes"])
    err = capsys.readouterr().err
    assert e.value.code == 2
    assert "error: argument --genes/-g: expected one argument" in err
    assert "--genes/-g needs a value after it. It takes: comma list of genes, e.g. --genes NPHS1,PODXL" in err
    # another usage error is as before
    with pytest.raises(SystemExit) as e:
        cli.main(["doctor", "--no-such-option"])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "unrecognized arguments: --no-such-option" in err and "needs a value" not in err
