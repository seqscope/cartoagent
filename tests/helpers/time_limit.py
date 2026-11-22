"""A time limit for a test that reads over the network.

    time_limit(seconds, what)    a `with` block that fails the test when it runs longer than `seconds`
    network_limit()              the limit for one `network` test, in seconds (0: no limit)

tests/conftest.py puts every test that carries the `network` marker (its fixtures included) inside such a
block, so that one stalled connection fails one test after a few minutes and no longer holds the whole suite.
The limit is CARTOAGENT_TEST_NETWORK_TIMEOUT seconds (default 300; 0 takes the limit away).

How it works: an alarm of the operating system (SIGALRM) interrupts the test where it waits, whether that is a
read from a socket in Python or a wait for an external tool; `subprocess.run` then stops the tool it started.
No plugin is needed. Where there is no such alarm (Windows), or outside the main thread, the block does
nothing.
"""
import contextlib
import os
import signal
import threading

import pytest

ENV_LIMIT = "CARTOAGENT_TEST_NETWORK_TIMEOUT"
DEFAULT_LIMIT = 300.0


def network_limit():
    """The limit for one `network` test in seconds, from CARTOAGENT_TEST_NETWORK_TIMEOUT; 0 means no limit. A
    value that is not a number counts as the default."""
    raw = (os.environ.get(ENV_LIMIT) or "").strip()
    if not raw:
        return DEFAULT_LIMIT
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_LIMIT


def _can_limit():
    return hasattr(signal, "SIGALRM") and hasattr(signal, "setitimer") \
        and threading.current_thread() is threading.main_thread()


@contextlib.contextmanager
def time_limit(seconds, what="this test"):
    """Fail the test (pytest.fail) when the block runs longer than `seconds`. 0 or None: no limit."""
    if not seconds or seconds <= 0 or not _can_limit():
        yield
        return

    def too_long(signum, frame):
        pytest.fail(f"{what} ran longer than {seconds:g} s and was stopped: a read over the network stalled, or "
                    f"the network is very slow. Run it again; to allow more time set {ENV_LIMIT} (seconds; 0 "
                    "takes the limit away).", pytrace=False)

    before = signal.signal(signal.SIGALRM, too_long)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
