"""Named points where a test can kill the process, to prove that a resume pays
at most once per kill.

    HARNESS_FAILPOINT=cache_committed:3 python ...   # SIGKILL on the 3rd hit

Unset -- always, outside tests -- it costs one environment lookup. SIGKILL rather
than an exception: nothing gets to clean up, which is what a crash, an OOM kill
or a closed laptop lid looks like.
"""

from __future__ import annotations

import os
import signal
import threading
from collections import Counter

__all__ = ["POINTS", "hit"]

POINTS = ("response_received", "cache_committed", "trajectory_written")
_hits: Counter[str] = Counter()


def hit(name: str) -> None:
    spec = os.environ.get("HARNESS_FAILPOINT")
    if not spec:
        return
    target, _, count = spec.partition(":")
    if target != name:
        return
    _hits[name] += 1
    if _hits[name] == int(count or 1):
        os.kill(os.getpid(), signal.SIGKILL)
        # The signal may land a moment later when a worker thread sends it (macOS), and
        # the caller must not do any more work in the meantime.
        threading.Event().wait()
