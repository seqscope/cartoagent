import subprocess

from cartoagent import lambda_handler, paths


def test_private_init_creates_untracked_repo(tmp_path, monkeypatch, run_json):
    home = tmp_path / "co"
    home.mkdir()
    monkeypatch.setenv("CARTOAGENT_HOME", str(home))
    monkeypatch.delenv("CARTOAGENT_PRIVATE", raising=False)
    code, payload = run_json("private", "init")
    assert code == 0 and payload["result"]["created"] is True
    priv = home / "private"
    assert (priv / ".git").exists() and (priv / ".gitignore").is_file()
    assert "runbooks/*/results/" in (priv / ".gitignore").read_text()
    log = subprocess.run(["git", "-C", str(priv), "log"], capture_output=True, text=True)
    assert log.returncode != 0                     # nothing committed
    code, payload = run_json("private", "init")
    assert code == 0 and payload["result"]["created"] is False


def test_cache_dir_in_lambda(monkeypatch):
    monkeypatch.delenv("CARTOAGENT_CACHE", raising=False)
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "f")
    assert str(paths.cache_dir()) == "/tmp/cartoagent-cache"


def test_lambda_handler_runs_one_command(monkeypatch, tmp_path):
    monkeypatch.setattr(lambda_handler, "WORKDIR", str(tmp_path / "work"))
    monkeypatch.chdir(tmp_path)
    out = lambda_handler.handler({"command": "doctor", "args": ["--offline"]})
    assert out["ok"] is True and out["command"] == "doctor"
    assert out["argv"][:3] == ["cartoagent", "--json", "doctor"]
    assert "log" in out


def test_lambda_handler_argv_and_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(lambda_handler, "WORKDIR", str(tmp_path / "work"))
    monkeypatch.chdir(tmp_path)
    assert lambda_handler.handler({"nothing": 1})["exit_code"] == 2
    out = lambda_handler.handler({"argv": "runbook"})
    assert out["exit_code"] == 2 and out["error"] == "UsageError"
