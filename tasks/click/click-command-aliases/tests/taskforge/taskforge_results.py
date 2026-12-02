"""Pytest plugin used by the TaskForge grader.

* Streams one JSON record per test phase to ``$TF_RESULTS_PATH`` (JSON lines,
  flushed after every record), so results survive even if the run is killed.
* Enforces a per-test timeout (``$TF_PER_TEST_TIMEOUT`` seconds) with SIGALRM,
  so an implementation that loops forever fails its tests instead of hanging
  the verifier.
"""

from __future__ import annotations

import json
import os
import signal
import threading

import pytest

_PATH = os.environ.get("TF_RESULTS_PATH")
_TIMEOUT = float(os.environ.get("TF_PER_TEST_TIMEOUT") or 0)
_handle = None


class TaskForgeTestTimeout(BaseException):
    """Raised inside a test that exceeds the per-test timeout.

    Derives from BaseException so ``except Exception`` blocks in the code under
    test cannot swallow it.
    """


def _emit(record: dict) -> None:
    global _handle
    if not _PATH:
        return
    if _handle is None:
        _handle = open(_PATH, "a", encoding="utf-8")
    _handle.write(json.dumps(record) + "\n")
    _handle.flush()


def pytest_collectreport(report):
    if report.failed:
        _emit(
            {
                "event": "collect_error",
                "nodeid": report.nodeid,
                "longrepr": str(report.longrepr)[-2000:],
            }
        )


def pytest_runtest_logreport(report):
    record = {
        "event": "test",
        "nodeid": report.nodeid,
        "when": report.when,
        "outcome": report.outcome,
    }
    if hasattr(report, "wasxfail"):
        record["wasxfail"] = True
    if report.failed and report.longrepr is not None:
        record["longrepr"] = str(report.longrepr)[-1500:]
    _emit(record)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    use_alarm = (
        _TIMEOUT > 0
        and hasattr(signal, "SIGALRM")
        and threading.current_thread() is threading.main_thread()
    )
    previous = None
    if use_alarm:

        def _on_timeout(signum, frame):
            raise TaskForgeTestTimeout(
                f"test exceeded the {_TIMEOUT:g}s per-test timeout"
            )

        previous = signal.signal(signal.SIGALRM, _on_timeout)
        signal.setitimer(signal.ITIMER_REAL, _TIMEOUT)
    try:
        yield
    finally:
        if use_alarm:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)


def pytest_sessionfinish(session, exitstatus):
    global _handle
    _emit({"event": "session_finish", "exitstatus": int(exitstatus)})
    if _handle is not None:
        _handle.close()
        _handle = None
