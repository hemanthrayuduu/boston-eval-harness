"""Failpoints: SIGKILL on the n-th hit of a named point, and nothing otherwise."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

CODE = "from harness import failpoints\nfor _ in range(3):\n    failpoints.hit('x')\nprint('survived')"


def child(spec: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HARNESS_FAILPOINT"}
    if spec:
        env["HARNESS_FAILPOINT"] = spec
    return subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=60)


def test_kills_on_the_nth_hit() -> None:
    result = child("x:2")
    assert result.returncode == -signal.SIGKILL and "survived" not in result.stdout


def test_other_points_and_unset_do_nothing() -> None:
    assert "survived" in child("y:1").stdout
    assert "survived" in child("x:5").stdout
    assert "survived" in child(None).stdout
