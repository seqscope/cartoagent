import json
import os
import subprocess

# One BLAS / OpenMP thread per test process, set before numpy is imported: the tests run in parallel workers
# (`pytest -n auto`, pytest-xdist), and numbers that depend on the thread count stay the same in a serial run.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
             "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

import pytest  # noqa: E402

from cartoagent import cli  # noqa: E402


def pytest_sessionstart(session):
    """Run from the checkout's top folder. A test that expects "no Runbook here" would otherwise find the Runbook
    the shell happens to stand in, and write into it."""
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def pytest_collection_modifyitems(config, items):
    """Opt-in markers: `network` tests (CartoStore and other live services) need CARTOAGENT_NETWORK_TESTS=1;
    `slow` tests (whole walks through notebooks and Reports, long pipelines) need CARTOAGENT_SLOW_TESTS=1; run
    both before a release. `llm` tests need ANTHROPIC_API_KEY and CARTOAGENT_LLM_TESTS=1 (they spend API credit);
    `browser` tests need CARTOAGENT_BROWSER_TESTS=1; `appsync` tests (a live CartoScope Bookmark read) need
    CARTOAGENT_APPSYNC_ENDPOINT, CARTOAGENT_COGNITO_IDENTITY_POOL and CARTOAGENT_TEST_BOOKMARK; `localdata` tests
    (a real local Run directory) need CARTOAGENT_TEST_RUN_DIR naming one. Without them those tests are
    skipped."""
    network_on = os.environ.get("CARTOAGENT_NETWORK_TESTS") == "1"
    slow_on = os.environ.get("CARTOAGENT_SLOW_TESTS") == "1"
    skip_network = pytest.mark.skip(reason="network test: set CARTOAGENT_NETWORK_TESTS=1 to run")
    skip_slow = pytest.mark.skip(reason="slow test: set CARTOAGENT_SLOW_TESTS=1 to run")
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
        if item.get_closest_marker("network") and not network_on:
            item.add_marker(skip_network)
        if item.get_closest_marker("slow") and not slow_on:
            item.add_marker(skip_slow)
        if item.get_closest_marker("localdata") and not localdata_on:
            item.add_marker(skip_localdata)
        if item.get_closest_marker("llm") and not llm_on:
            item.add_marker(skip_llm)
        if item.get_closest_marker("browser") and not browser_on:
            item.add_marker(skip_browser)
        if item.get_closest_marker("appsync") and not appsync_on:
            item.add_marker(skip_appsync)


def _limited(item, phase):
    """The time limit of a `network` test for one phase of it (helpers/time_limit.py): one stalled connection
    fails that test and no longer holds the suite. CARTOAGENT_TEST_NETWORK_TIMEOUT sets the seconds."""
    from helpers.time_limit import network_limit, time_limit
    if item.get_closest_marker("network") is None:
        return time_limit(0)
    return time_limit(network_limit(), f"the network test {item.nodeid} ({phase})")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item):
    with _limited(item, "its fixtures"):
        yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    with _limited(item, "the test itself"):
        yield


@pytest.fixture(autouse=True)
def no_pages_by_themselves(monkeypatch):
    """Most tests change a Runbook and then compare its files, so the commands do not write the pages for a web
    browser by themselves here (CARTOAGENT_PAGES=off). A test that is about that automatic writing takes the
    variable away again (tests/test_pages_refresh.py, tests/test_nav_e2e.py); the others write the pages by
    name."""
    monkeypatch.setenv("CARTOAGENT_PAGES", "off")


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


# ================================================================ shared builds, once per test process

@pytest.fixture(scope="session")
def tissue_run_one(tmp_path_factory):
    """The synthetic Sample (one Tissue section) run through home, built once per test process:
    helpers.tissue.finished_run(d) -> {d, cfg, run, cp, fit} (paths as text). Shared by many tests: never change
    its files; a test that changes the run copies it first (shutil.copytree(tissue_run_one["run"], tmp_path /
    "run"))."""
    from helpers import tissue as TH
    return TH.finished_run(tmp_path_factory.mktemp("tissue_run_one"))


@pytest.fixture(scope="session")
def tissue_run_two(tmp_path_factory):
    """The same with two Tissue sections (helpers.tissue.finished_run(d, copies=2), its detected sections
    accepted), built once per test process. Never change its files; copy it first."""
    from helpers import tissue as TH
    return TH.finished_run(tmp_path_factory.mktemp("tissue_run_two"), copies=2)
