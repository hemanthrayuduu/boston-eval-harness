"""A run's operational logs: every HTTP request, and every episode that did not
end as a scorable trajectory. They are the evidence for the error taxonomy and
for the duplicate check, and are kept apart from the trace, which holds only
what is scored.

Append-only JSONL, flushed per line, read back tolerating a torn final line (a
kill mid-write). ``truncate_torn_tail`` repairs that tail before a resumed run
appends; without it the next record would be glued onto the fragment and the
file would stop parsing.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from env.models import estimate_tokens
from harness import failpoints
from harness.budget import SpendMeter
from harness.cache import CURRENT_KEY
from harness.errors import ProviderError, classify_exception, classify_provider_failure
from harness.quota import QuotaGate

__all__ = ["JsonlLog", "truncate_torn_tail", "instrument", "duplicate_fetches"]


def truncate_torn_tail(path: str | Path) -> bool:
    """Cut a partial final line left by a kill. Returns whether anything was cut."""
    file = Path(path)
    if not file.exists():
        return False
    data = file.read_bytes()
    if not data or data.endswith(b"\n"):
        return False
    with file.open("r+b") as handle:
        handle.truncate(data.rfind(b"\n") + 1)
    return True


class JsonlLog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()

    def read(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            return
        lines = self.path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                if index == len(lines) - 1:
                    return  # torn tail from a kill
                raise


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


def _tokens(data: dict[str, Any]) -> dict[str, int]:
    """Prompt and output tokens from any of the three response shapes. Claude reports
    cached prompt tokens apart from ``input_tokens``; the prompt is all of them."""
    usage = data.get("usage") or {}
    if "input_tokens" in usage:
        read, written = (int(usage.get(f"cache_{k}_input_tokens") or 0) for k in ("read", "creation"))
        return {"tokens_in": int(usage["input_tokens"] or 0) + read + written, "tokens_out": int(usage.get("output_tokens") or 0),
                "cache_read_tokens": read, "cache_write_tokens": written}
    return {"tokens_in": int(usage.get("prompt_tokens") or data.get("prompt_eval_count") or 0),
            "tokens_out": int(usage.get("completion_tokens") or data.get("eval_count") or 0)}


def instrument(
    post: Callable[..., dict[str, Any]],
    *,
    log: JsonlLog,
    provider: str,
    model: str,
    gate: QuotaGate | None = None,
    spend: SpendMeter | None = None,
) -> Callable[..., dict[str, Any]]:
    """Wrap an adapter's HTTP function so every request is gated, charged, logged,
    and a failpoint. Works for ``post_chat(url, payload, headers, timeout)``,
    ``post_json(url, payload, timeout)`` and Claude's ``post_message``: the payload is
    the second argument of all three."""

    def wrapped(url: str, payload: dict[str, Any], *rest: Any) -> dict[str, Any]:
        base = {"ts": round(time.time(), 3), "provider": provider, "model": model,
                "cache_key": CURRENT_KEY.get(), "est_tokens": estimate_tokens(payload)}
        empty = {"tokens_in": 0, "tokens_out": 0}
        reserved, hold = 0, None
        try:
            if spend is not None:
                hold = spend.reserve(payload)
            if gate is not None:
                reserved = gate.before_request(base["est_tokens"])
        except ProviderError as err:
            if spend is not None and hold is not None:
                spend.ledger.release(hold)
            log.write({**base, **empty, "outcome": "not_sent", "status": None,
                       "error_class": f"infra:{err.kind}", "body_head": str(err)[:500], "latency_ms": 0.0})
            raise
        started = time.perf_counter()
        try:
            data = post(url, payload, *rest)
        except Exception as err:
            if gate is not None:
                # Turned away with a status, it was never one of the day's. A timeout or a
                # dropped connection may have been answered, so that one stays counted.
                gate.record(0, reserved, refused=getattr(err, "status", None) is not None)
            if spend is not None and hold is not None:
                spend.failed(hold, err)
            log.write({**base, **empty, "outcome": "error", "status": getattr(err, "status", None),
                       "error_class": classify_exception(err), "body_head": str(err)[:500], "latency_ms": _ms(started)})
            raise
        tokens: dict[str, Any] = _tokens(data)
        if spend is not None and hold is not None:
            tokens["cost_usd"] = spend.settle(hold, data.get("usage") or {})
        if gate is not None:
            gate.record(tokens["tokens_in"] + tokens["tokens_out"], reserved)
        error = data.get("error")
        if error:
            code = error.get("code") if isinstance(error, dict) else None
            status = code if isinstance(code, int) else None
            log.write({**base, **tokens, "outcome": "error", "status": status,
                       "error_class": "infra:" + classify_provider_failure(status, str(error)),
                       "body_head": json.dumps(error, default=str)[:500], "latency_ms": _ms(started)})
            return data
        if not data.get("choices") and "message" not in data and "stop_reason" not in data:
            log.write({**base, **tokens, "outcome": "error", "status": 200, "error_class": "infra:provider_malformed",
                       "body_head": json.dumps(data, default=str)[:500], "latency_ms": _ms(started)})
            return data
        log.write({**base, **tokens, "outcome": "ok", "status": 200, "error_class": None,
                   "body_head": None, "latency_ms": _ms(started)})
        failpoints.hit("response_received")
        return data

    return wrapped


def duplicate_fetches(path: str | Path) -> dict[str, int]:
    """Cache keys fetched successfully more than once. With the cache on, the only
    legitimate duplicate is the request in flight when a run was killed: its
    response arrived, but its cache write never committed."""
    counts = Counter(r["cache_key"] for r in JsonlLog(path).read() if r.get("outcome") == "ok" and r.get("cache_key"))
    return {key: n for key, n in sorted(counts.items()) if n > 1}
