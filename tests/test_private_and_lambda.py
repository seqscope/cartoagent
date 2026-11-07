from cartoagent import lambda_handler, paths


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
