"""`cartoagent notebook open`: the JupyterLab call it builds, and what it says when it cannot start.

Nothing is started here: `start` (the one function that runs JupyterLab) is replaced in every test that
reaches it, and a test fails if the real one is called. No network, no kernel, no browser.
"""

import json
import sys
from pathlib import Path

import pytest

from cartoagent import notebook as NBK
from cartoagent.commands._notebook import open as OPEN
from helpers import notebooks as NB

TILES = "common/01-tiles/notebooks/01-tiles.ipynb"


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


@pytest.fixture
def started(monkeypatch):
    """Stand in for JupyterLab: keep the call, the environment and the settings file; start nothing."""
    calls = []

    def fake(argv, env):
        folder = next(a.split("=", 1)[1] for a in argv if a.startswith("--LabApp.app_settings_dir="))
        tabs = Path(next(a.split("=", 1)[1] for a in argv if a.startswith("--LabApp.workspaces_dir=")))
        calls.append({"argv": argv, "env": env, "tabs": tabs, "tabs_empty": tabs.is_dir() and not list(tabs.iterdir()),
                      "overrides": json.loads((Path(folder) / "overrides.json").read_text())})
        return 0

    monkeypatch.setattr(OPEN, "start", fake)
    monkeypatch.setattr(OPEN, "lab_installed", lambda: True)
    monkeypatch.setattr(OPEN, "free_port", lambda: 54321)
    return calls


@pytest.fixture
def never_started(monkeypatch):
    def boom(argv, env):
        raise AssertionError("JupyterLab must not be started here")
    monkeypatch.setattr(OPEN, "start", boom)


def _value(argv, name):
    return next(a.split("=", 1)[1] for a in argv if a.startswith(name + "="))


# ---------------------------------------------------------------- the call

def test_build_uses_this_python_the_runbook_folder_and_this_computer(tmp_path):
    argv = OPEN.build(tmp_path, TILES, port=9001)
    assert argv[:3] == [sys.executable, "-m", "jupyterlab"]
    assert _value(argv, "--ServerApp.root_dir") == str(tmp_path)
    assert _value(argv, "--ServerApp.ip") == "127.0.0.1"
    assert _value(argv, "--ServerApp.port") == "9001"
    assert _value(argv, "--ServerApp.port_retries") == "0"
    assert _value(argv, "--LabApp.default_url") == "/lab/tree/" + TILES
    assert "--no-browser" not in argv
    assert not any("0.0.0.0" in a or "ip=*" in a or "allow_remote_access=True" in a for a in argv)
    assert not any("token" in a.lower() for a in argv), "the password must not be on the command line"


def test_build_without_a_notebook_and_without_a_browser(tmp_path):
    argv = OPEN.build(tmp_path, None, port=9001, browser=False)
    assert _value(argv, "--LabApp.default_url") == "/lab"
    assert "--no-browser" in argv


def test_build_names_the_folder_for_the_list_of_open_tabs(tmp_path):
    argv = OPEN.build(tmp_path, TILES, port=9001, settings_dir=tmp_path / "s", workspaces_dir=tmp_path / "w")
    assert _value(argv, "--LabApp.workspaces_dir") == str(tmp_path / "w")
    assert _value(argv, "--LabApp.default_url") == "/lab/tree/" + TILES      # the address is as before
    assert not any(a.startswith("--LabApp.workspaces_dir") for a in OPEN.build(tmp_path, TILES))


def test_each_start_has_its_own_empty_list_of_open_tabs(fx, started, run_json):
    """The tabs of an earlier JupyterLab session (another folder) must not be opened again: the list of open tabs
    is kept in an empty folder made for this start, never in the person's own Jupyter folder."""
    code, _ = run_json("notebook", "open", "01-tiles", "--runbook", str(fx.root), "--no-browser")
    assert code == 0
    (call,) = started
    assert call["tabs_empty"]
    assert ".jupyter" not in call["tabs"].parts and Path.home() / ".jupyter" not in call["tabs"].parents
    assert call["tabs"] != Path(_value(call["argv"], "--LabApp.app_settings_dir"))
    assert not call["tabs"].exists(), "the folder is removed when JupyterLab has stopped"


def test_a_dry_run_starts_nothing_and_says_so(fx, never_started, monkeypatch, capsys):
    from cartoagent import cli
    monkeypatch.setattr(OPEN, "lab_installed", lambda: True)
    monkeypatch.setattr(OPEN, "free_port", lambda: 54321)
    with pytest.raises(SystemExit) as e:
        cli.main(["--dry-run", "notebook", "open", "01-tiles", "--runbook", str(fx.root)])
    assert e.value.code == 0
    text = capsys.readouterr().out
    assert "JupyterLab was not started" in text and "Starting JupyterLab" not in text
    assert f"http://127.0.0.1:54321/lab/tree/{TILES}" in text and "token=" not in text
    assert "Ctrl+C twice" in text and str(fx.root) in text


def test_a_dry_run_result_says_nothing_was_stopped(fx, never_started, monkeypatch, run_json):
    monkeypatch.setattr(OPEN, "lab_installed", lambda: True)
    code, out = run_json("--dry-run", "notebook", "open", "--runbook", str(fx.root), "--no-browser")
    assert code == 0 and out["ok"]
    res = out["result"]
    assert res["stopped"] is None and res["dry_run"] is True and res["notebook"] is None
    assert "--no-browser" in res["command"]


def test_a_space_in_the_notebook_path_is_written_for_an_address():
    assert OPEN.lab_path("common/01 a/notebooks/x.ipynb") == "/lab/tree/common/01%20a/notebooks/x.ipynb"


def test_environment_carries_the_password_and_prefers_this_python():
    env = OPEN.environment("abc")
    assert env["JUPYTER_TOKEN"] == "abc"
    assert env["JUPYTER_PREFER_ENV_PATH"] == "1"


def test_free_port_is_a_port_number():
    assert 1024 <= OPEN.free_port() <= 65535


def test_automatic_saving_is_turned_off_in_a_settings_folder_made_for_this_start(fx, started, run_json):
    """JupyterLab writes a notebook again two minutes after it was only opened unless this setting is off. It is
    given in a folder made for this one start, so the person's own JupyterLab settings are not changed."""
    code, _ = run_json("notebook", "open", "01-tiles", "--runbook", str(fx.root), "--no-browser")
    assert code == 0
    (call,) = started
    assert call["overrides"] == {"@jupyterlab/docmanager-extension:plugin": {"autosave": False}}
    folder = Path(_value(call["argv"], "--LabApp.app_settings_dir"))
    assert ".jupyter" not in folder.parts and Path.home() / ".jupyter" not in folder.parents
    assert fx.root not in folder.parents, "nothing is written into the Runbook"
    assert not folder.exists(), "the folder is removed when JupyterLab has stopped"


def test_the_lines_about_saving_are_plain_and_one_line_each():
    for line in (OPEN.SAVING, OPEN.CLOSING):
        assert "\n" not in line and line.startswith("  ")
        assert "autosave" not in line and "docmanager" not in line and "metadata" not in line
    assert "only when you choose Save" in OPEN.SAVING
    assert "Discard" in OPEN.CLOSING and "stays as it is" in OPEN.CLOSING


def test_a_dry_run_says_how_saving_works_too(fx, never_started, monkeypatch, capsys):
    from cartoagent import cli
    monkeypatch.setattr(OPEN, "lab_installed", lambda: True)
    with pytest.raises(SystemExit):
        cli.main(["--dry-run", "notebook", "open", "--runbook", str(fx.root)])
    text = capsys.readouterr().out
    assert OPEN.SAVING in text and OPEN.CLOSING in text


# ---------------------------------------------------------------- the command

def test_open_a_notebook_by_unit_name(fx, started, run_json, capsys):
    code, out = run_json("notebook", "open", "01-tiles", "--runbook", str(fx.root), "--no-browser")
    assert code == 0 and out["ok"]
    (call,) = started
    argv = call["argv"]
    assert argv[:3] == [sys.executable, "-m", "jupyterlab"]
    assert _value(argv, "--ServerApp.root_dir") == str(fx.root)
    assert _value(argv, "--ServerApp.ip") == "127.0.0.1"
    assert _value(argv, "--ServerApp.port") == "54321"
    assert _value(argv, "--LabApp.default_url") == "/lab/tree/" + TILES
    assert "--no-browser" in argv
    assert len(call["env"]["JUPYTER_TOKEN"]) >= 32
    assert call["overrides"] == {"@jupyterlab/docmanager-extension:plugin": {"autosave": False}}
    res = out["result"]
    assert res["notebook"] == TILES and res["port"] == 54321 and res["host"] == "127.0.0.1"
    assert call["env"]["JUPYTER_TOKEN"] not in json.dumps(out)


def test_open_prints_the_address_and_how_to_stop(fx, started, capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["notebook", "open", TILES, "--runbook", str(fx.root)])
    assert e.value.code == 0
    text = capsys.readouterr().out
    token = started[0]["env"]["JUPYTER_TOKEN"]
    assert f"http://127.0.0.1:54321/lab/tree/{TILES}?token={token}" in text
    assert "Ctrl+C twice" in text
    assert "on this computer only" in text
    assert "Automatic saving is off: your changes are saved only when you choose Save" in text
    assert text.count("Automatic saving is off") == 1
    assert '"Save changes before closing?" and you changed nothing, choose Discard' in text
    assert "--no-browser" not in started[0]["argv"]
    assert "index.html" not in text          # no Front page in this Runbook yet


def test_open_says_where_the_front_page_is_when_there_is_one(fx, started, capsys):
    from cartoagent import cli
    (fx.root / "index.html").write_text("<p>front</p>")
    with pytest.raises(SystemExit):
        cli.main(["notebook", "open", "--runbook", str(fx.root)])
    text = capsys.readouterr().out
    assert str(fx.root / "index.html") in text and "double-click" in text
    assert _value(started[0]["argv"], "--LabApp.default_url") == "/lab"


def test_open_finds_the_runbook_from_the_notebook_path(fx, started, run_json):
    code, out = run_json("notebook", "open", str(fx.tiles_nb))
    assert code == 0
    assert _value(started[0]["argv"], "--ServerApp.root_dir") == str(fx.root)
    assert out["result"]["notebook"] == TILES


def test_open_takes_the_path_the_front_page_prints(fx, started, run_json, monkeypatch):
    """The Front page prints `cartoagent notebook open <path from the Runbook folder>`, to be typed in the
    Runbook folder. The same path works with --runbook from anywhere, and from a folder inside the Runbook."""
    monkeypatch.chdir(fx.root)
    code, out = run_json("notebook", "open", TILES)
    assert code == 0 and out["result"]["notebook"] == TILES
    assert _value(started[-1]["argv"], "--ServerApp.root_dir") == str(fx.root)
    monkeypatch.chdir(fx.root / "common")
    code, out = run_json("notebook", "open", TILES)
    assert code == 0 and out["result"]["notebook"] == TILES
    monkeypatch.chdir(fx.root.parent.parent)
    code, out = run_json("notebook", "open", TILES, "--runbook", "toy")
    assert code == 0 and out["result"]["notebook"] == TILES
    assert _value(started[-1]["argv"], "--LabApp.default_url") == "/lab/tree/" + TILES
    assert len(started) == 3


def test_a_full_path_that_is_not_a_notebook_of_the_runbook_is_refused(fx, never_started, monkeypatch, run_json):
    monkeypatch.setattr(OPEN, "lab_installed", lambda: True)
    code, out = run_json("notebook", "open", "common/09-nothing/notebooks/09-nothing.ipynb", "--runbook",
                         str(fx.root))
    assert code == 4 and "no notebook 'common/09-nothing/notebooks/09-nothing.ipynb'" in out["message"]
    assert "common/01-tiles/notebooks/01-tiles.ipynb" in out["message"]


def test_missing_jupyterlab_gives_the_install_line_and_exit_4(fx, never_started, monkeypatch, run_json):
    monkeypatch.setattr(OPEN, "lab_installed", lambda: False)
    code, out = run_json("notebook", "open", "01-tiles", "--runbook", str(fx.root))
    assert code == 4 and not out["ok"]
    assert "pip install 'cartoagent[lab]'" in out["message"]


def test_unknown_notebook_names_the_choices_and_exit_4(fx, never_started, monkeypatch, run_json):
    monkeypatch.setattr(OPEN, "lab_installed", lambda: True)
    code, out = run_json("notebook", "open", "09-nothing", "--runbook", str(fx.root))
    assert code == 4
    assert "no notebook '09-nothing'" in out["message"]
    for name in ("01-tiles", "02-loose", "01-panel"):
        assert name in out["message"]


def test_a_failed_jupyterlab_is_reported(fx, started, monkeypatch, run_json):
    monkeypatch.setattr(OPEN, "start", lambda argv, env: 1)
    code, out = run_json("notebook", "open", "--runbook", str(fx.root))
    assert code == 5 and "JupyterLab stopped with an error" in out["message"]


def test_start_waits_and_gives_the_exit_code():
    """`start` itself, with a one-line Python program in the place of JupyterLab."""
    assert OPEN.start([sys.executable, "-c", "import sys; sys.exit(3)"], dict(OPEN.os.environ)) == 3
    assert OPEN.start([sys.executable, "-c", "pass"], dict(OPEN.os.environ)) == 0


def test_the_lab_extra_is_declared_and_installed_by_setup():
    repo = Path(__file__).resolve().parents[1]
    assert 'lab = ["jupyterlab>=4.4"' in (repo / "pyproject.toml").read_text()
    setup = (repo / "scripts" / "setup.sh").read_text()
    assert setup.count("notebook,lab]") == 2
