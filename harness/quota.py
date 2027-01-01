"""Declared provider limits, checked before a request is sent (spec R6).

The provider enforces its limits anyway. Checking first means a request that can
never succeed is not sent (an 8K-tokens-a-minute tier cannot take a 9K-token
prompt, ever), a spent day stops the run cleanly instead of failing claim after
claim, and a per-minute limit is waited out instead of burning retries.

Limits live in ``provider_limits.toml``, dated. Daily counts persist in a small
JSON file per provider (or per provider and model), written atomically, so a
restart the same day remembers what was spent. Days are UTC.
"""

from __future__ import annotations

import json
import os
import threading
import time
import tomllib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from harness.errors import ProviderError

__all__ = ["LIMITS_PATH", "Limits", "load_limits", "QuotaGate"]

LIMITS_PATH = Path(__file__).resolve().parent / "provider_limits.toml"


@dataclass(frozen=True)
class Limits:
    rpm: int | None = None
    rpd: int | None = None
    tpm: int | None = None
    tpd: int | None = None
    max_requests: int | None = None
    """Per run, across resumes."""
    shared: bool = False
    """Daily counts are account-wide (per provider), not per model."""
    max_usd: float | None = None
    """For a paid provider: the most to spend, in all, ever. Enforced by
    ``harness.budget``, not by the gate."""


def load_limits(provider: str, model: str, path: str | Path = LIMITS_PATH) -> Limits:
    table = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    section: dict[str, Any] = dict(table.get(provider, {}))
    override = section.get(model) if isinstance(section.get(model), dict) else {}
    base = {k: v for k, v in section.items() if not isinstance(v, dict)}
    return Limits(**{**base, **override})  # an unknown key is a TypeError: a typo, caught


def _utc_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).date().isoformat()


def _next_utc_midnight(ts: float) -> str:
    return f"{(datetime.fromtimestamp(ts, timezone.utc).date() + timedelta(days=1)).isoformat()}T00:00Z"


class QuotaGate:
    def __init__(
        self,
        limits: Limits,
        state_path: str | Path,
        *,
        run_requests: int = 0,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.limits = limits
        self.state_path = Path(state_path)
        self.run_requests = run_requests
        self.clock, self.sleep = clock, sleep
        self._lock = threading.Lock()
        self._window: deque[tuple[float, int]] = deque()
        self._state = self._load()

    def _fresh(self) -> dict[str, Any]:
        return {"day": _utc_day(self.clock()), "requests": 0, "tokens": 0}

    def _load(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return self._fresh()
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as err:
            raise ValueError(
                f"{self.state_path} is unreadable ({err}). It only holds today's request "
                "counts: delete it to start today's count from zero."
            ) from err
        return state if state.get("day") == _utc_day(self.clock()) else self._fresh()

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.state_path)  # atomic: a kill leaves the old file or the new one

    def left_today(self) -> int | None:
        """How many requests the day still allows. None: no daily limit."""
        if self.limits.rpd is None:
            return None
        with self._lock:
            used = self._state["requests"] if self._state["day"] == _utc_day(self.clock()) else 0
        return max(0, self.limits.rpd - used)

    def before_request(self, est_tokens: int) -> int:
        limits = self.limits
        while True:
            wait = None
            with self._lock:
                now = self.clock()
                if self._state["day"] != _utc_day(now):
                    self._state = self._fresh()
                if limits.tpm is not None and est_tokens > limits.tpm:
                    raise ProviderError(
                        f"request of about {est_tokens} tokens exceeds this tier's {limits.tpm} tokens a minute; "
                        "it can never be sent here",
                        kind="request_rejected",
                    )
                if limits.max_requests is not None and self.run_requests >= limits.max_requests:
                    raise ProviderError(f"run budget of {limits.max_requests} requests used", kind="quota_exhausted")
                if limits.rpd is not None and self._state["requests"] >= limits.rpd:
                    raise ProviderError(
                        f"daily quota of {limits.rpd} requests used; resets {_next_utc_midnight(now)}",
                        kind="quota_exhausted",
                    )
                if limits.tpd is not None and self._state["tokens"] + est_tokens > limits.tpd:
                    raise ProviderError(
                        f"daily quota of {limits.tpd} tokens would be exceeded; resets {_next_utc_midnight(now)}",
                        kind="quota_exhausted",
                    )
                while self._window and now - self._window[0][0] >= 60:
                    self._window.popleft()
                rpm_ok = limits.rpm is None or len(self._window) < limits.rpm
                tpm_ok = limits.tpm is None or sum(t for _, t in self._window) + est_tokens <= limits.tpm
                if rpm_ok and tpm_ok:
                    # Reserve now, under the lock: admission and accounting must
                    # not be separated by a gap another thread can race into.
                    self._window.append((now, est_tokens))
                    self._state["requests"] += 1
                    self._state["tokens"] += est_tokens
                    self.run_requests += 1
                    self._save()
                    return est_tokens
                wait = max(0.5, 60 - (now - self._window[0][0]))
            self.sleep(wait)  # outside the lock: record() must not block on this

    def record(self, tokens: int, reserved: int, *, refused: bool = False) -> None:
        """Correct a prior reservation from ``before_request`` to the tokens the
        response actually used. Admission already counted the request; ``refused``, when
        the provider only said it was too busy, takes it off the day again. OpenRouter
        doesn't count those either (seen on 2026-12-29). If a provider does, it says so
        itself, and that stops the run."""
        with self._lock:
            self._state["tokens"] += tokens - reserved
            if refused:
                self._state["requests"] = max(0, self._state["requests"] - 1)
            self._save()
