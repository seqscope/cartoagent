"""The time limit of a `network` test (tests/helpers/time_limit.py, set up in tests/conftest.py): it guards the
suite against one stalled connection. The other shared helpers are tested by the many tests that use them."""

import sys

import pytest


def test_a_stalled_wait_is_stopped_by_the_time_limit():
    """A wait for an external tool that never answers ends when the limit is over, and the tool is stopped."""
    import signal
    import subprocess
    import time
    from helpers.time_limit import time_limit
    if not hasattr(signal, "SIGALRM"):
        pytest.skip("no alarm signal on this system")
    started = time.monotonic()
    with pytest.raises(pytest.fail.Exception, match="ran longer than 0.3 s and was stopped"):
        with time_limit(0.3, "a stalled read"):
            subprocess.run([sys.executable, "-c", "import time; time.sleep(60)"])
    assert time.monotonic() - started < 20
    assert signal.getitimer(signal.ITIMER_REAL)[0] == 0          # the alarm is off again
    with time_limit(0.2):                                         # a block that ends in time is left alone
        pass
    time.sleep(0.3)
    with time_limit(0):                                           # 0: no limit
        assert signal.getitimer(signal.ITIMER_REAL)[0] == 0


@pytest.mark.network
def test_a_network_test_runs_under_the_time_limit():
    """Nothing is read here: the marker alone puts the test under the limit (tests/conftest.py)."""
    import signal
    from helpers.time_limit import network_limit
    if not hasattr(signal, "SIGALRM") or not network_limit():
        pytest.skip("no alarm signal on this system, or the limit was taken away")
    left = signal.getitimer(signal.ITIMER_REAL)[0]
    assert 0 < left <= network_limit()
