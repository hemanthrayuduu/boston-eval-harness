"""Failpoints: SIGKILL on the n-th hit of a named point, and nothing otherwise."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

CODE = "from harness import failpoints\nfor _ in range(3):\n    failpoints.hit('x')\nprint('survived')"

# The signal lands half a second after it is sent. macOS really does this, for less
# time, when a worker thread sends it: the runner's threads kept going long enough to
# save the response the kill was meant to lose.
LATE_KILL = """
import os, threading
from harness import failpoints
kill = os.kill
os.kill = lambda pid, sig: threading.Timer(0.5, kill, (pid, sig)).start()
failpoints.hit('x')
print('ran on', flush=True)
"""


def child(spec: str | None, code: str = CODE) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HARNESS_FAILPOINT"}
    if spec:
        env["HARNESS_FAILPOINT"] = spec
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)


def test_kills_on_the_nth_hit() -> None:
    result = child("x:2")
    assert result.returncode == -signal.SIGKILL and "survived" not in result.stdout


def test_other_points_and_unset_do_nothing() -> None:
    assert "survived" in child("y:1").stdout
    assert "survived" in child("x:5").stdout
    assert "survived" in child(None).stdout


def test_the_caller_does_not_run_on_while_the_kill_is_landing() -> None:
    result = child("x:1", LATE_KILL)
    assert result.returncode == -signal.SIGKILL and result.stdout == ""
