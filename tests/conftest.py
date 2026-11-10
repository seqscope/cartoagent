import json
import os
import subprocess

import pytest

from cartoagent import cli


def pytest_collection_modifyitems(config, items):
    """Opt-in markers: `llm` tests need ANTHROPIC_API_KEY and CARTOAGENT_LLM_TESTS=1 (they spend API credit);
    `browser` tests need CARTOAGENT_BROWSER_TESTS=1; `appsync` tests (a live CartoScope Bookmark read) need
    CARTOAGENT_APPSYNC_ENDPOINT, CARTOAGENT_COGNITO_IDENTITY_POOL and CARTOAGENT_TEST_BOOKMARK; `localdata` tests
    (a real local Run directory, ADR 0010) need CARTOAGENT_TEST_RUN_DIR naming one. Without them those tests are
    skipped."""
    llm_on = bool(os.environ.get("ANTHROPIC_API_KEY")) and os.environ.get("CARTOAGENT_LLM_TESTS") == "1"
    browser_on = os.environ.get("CARTOAGENT_BROWSER_TESTS") == "1"
    appsync_on = all(os.environ.get(v) for v in ("CARTOAGENT_APPSYNC_ENDPOINT", "CARTOAGENT_COGNITO_IDENTITY_POOL",
                                                   "CARTOAGENT_TEST_BOOKMARK"))
    skip_appsync = pytest.mark.skip(reason="appsync test: set CARTOAGENT_APPSYNC_ENDPOINT, "
                                           "CARTOAGENT_COGNITO_IDENTITY_POOL and CARTOAGENT_TEST_BOOKMARK to run")
    skip_llm = pytest.mark.skip(reason="llm test: set ANTHROPIC_API_KEY and CARTOAGENT_LLM_TESTS=1 to run")
    skip_browser = pytest.mark.skip(reason="browser test: set CARTOAGENT_BROWSER_TESTS=1 to run")
    run_dir = os.environ.get("CARTOAGENT_TEST_RUN_DIR")
    localdata_on = bool(run_dir) and os.path.isdir(run_dir)
    skip_localdata = pytest.mark.skip(reason="localdata test: set CARTOAGENT_TEST_RUN_DIR to a local Run directory "
                                             "(fic/ and cartl/) to run")
    for item in items:
        if item.get_closest_marker("localdata") and not localdata_on:
            item.add_marker(skip_localdata)
        if item.get_closest_marker("llm") and not llm_on:
            item.add_marker(skip_llm)
        if item.get_closest_marker("browser") and not browser_on:
            item.add_marker(skip_browser)
        if item.get_closest_marker("appsync") and not appsync_on:
            item.add_marker(skip_appsync)


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A fake cartoagent checkout (tmp_path/checkout) and a Workspace using it (tmp_path/ws, with personal/ and
    groups/, named by CARTOAGENT_WORKSPACE), isolated from the real ones. No group repository is attached, so
    `runbook new` makes personal Runbooks."""
    home = tmp_path / "checkout"
    (home / "runbooks").mkdir(parents=True)
    ws = tmp_path / "ws"
    (ws / "personal").mkdir(parents=True)
    (ws / "groups").mkdir()
    monkeypatch.setenv("CARTOAGENT_HOME", str(home))
    monkeypatch.setenv("CARTOAGENT_WORKSPACE", str(ws))
    monkeypatch.delenv("CARTOAGENT_PRIVATE", raising=False)
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    return home


@pytest.fixture
def workspace(checkout):
    """The Workspace of the `checkout` fixture."""
    return checkout.parent / "ws"


def _reject(token):
    raise AssertionError(f"--json output contains the non-JSON token {token}")


@pytest.fixture
def run_json(capsys):
    """Run `cartoagent --json ARGS` in-process; returns (exit_code, payload)."""
    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", *args])
        out = capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, f"--json must print exactly one line on stdout, got: {out}"
        return e.value.code, json.loads(out[0], parse_constant=_reject)  # strict JSON: no NaN/Infinity
    return _run
