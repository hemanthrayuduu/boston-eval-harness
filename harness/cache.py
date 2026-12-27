"""Response cache: never pay twice for the same model call.

Write-through: a response is committed before the loop acts on it, so a kill
after that point loses nothing that was paid for. A kill *before* the commit --
the response has arrived but is not yet written -- costs that one request again
on resume; no harness can do better (spec §4, Stage 1).

The key is everything that decides the answer: provider, model, sampling
params, ``tool_choice``, the full conversation and the full tool specs. When the
cache is bypassed for variance runs, the replicate index joins the key, so each
replicate gets its own entries and a resumed replicate still finds its own.
Without that, five "independent" runs replay the first and report a standard
deviation of 0.

One SQLite file in WAL mode, shared by concurrent runs and processes.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from env.loop import Message, Model, ModelResponse, ToolRequest
from env.tools import ToolSpec
from harness import failpoints
from harness.config import canonical_json, sha256_of

__all__ = ["CURRENT_KEY", "cache_key", "ResponseCache", "CachedModel"]

CURRENT_KEY: ContextVar[str | None] = ContextVar("harness_cache_current_key", default=None)
"""The cache key of the model call in flight, so the request log can tie every
HTTP request to the call it served."""


def cache_key(
    identity: Mapping[str, Any],
    messages: Sequence[Message],
    tools: Sequence[ToolSpec],
    tool_choice: str | None,
    replicate_index: int | None,
) -> str:
    return sha256_of(canonical_json({
        "identity": dict(identity),
        "tool_choice": tool_choice,
        "messages": [m.canonical() for m in messages],
        "tools": [t.as_function() for t in tools],
        "replicate_index": replicate_index,
    }))


def _dump(response: ModelResponse) -> str:
    payload = asdict(response)
    payload.pop("cached")
    return json.dumps(payload, separators=(",", ":"), default=str)  # never sorted: a tool may use the order


def _load(text: str) -> ModelResponse:
    payload = json.loads(text)
    payload["tool_calls"] = tuple(ToolRequest(**call) for call in payload["tool_calls"])
    payload["provider_content"] = tuple(payload.get("provider_content") or ())
    return ModelResponse(**payload, cached=True)


class ResponseCache:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # Autocommit (isolation_level=None): each put is durable when it returns.
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30.0)

        # Retry the WAL pragma and table creation in case of a fresh-file race.
        # Two processes opening a new cache path simultaneously race on PRAGMA journal_mode=WAL.
        deadline = time.time() + 30.0
        while True:
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute(
                    "CREATE TABLE IF NOT EXISTS responses ("
                    "key TEXT PRIMARY KEY, response TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
                )
                break
            except sqlite3.OperationalError as e:
                if "locked" not in str(e):
                    raise
                if time.time() >= deadline:
                    raise
                time.sleep(0.05)

    def get(self, key: str) -> ModelResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT response FROM responses WHERE key = ?", (key,)).fetchone()
        return _load(row[0]) if row else None

    def put(self, key: str, response: ModelResponse) -> None:
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO responses (key, response) VALUES (?, ?)", (key, _dump(response)))

    def __len__(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT count(*) FROM responses").fetchone()[0]

    def close(self) -> None:
        self._conn.close()


@dataclass
class CachedModel:
    """Wraps any Model. Hits never reach the provider."""

    inner: Model
    cache: ResponseCache
    identity: Mapping[str, Any]
    replicate_index: int | None = None
    """Set only when the cache is bypassed for variance runs (see the module docstring)."""
    hits: int = field(default=0, init=False)
    misses: int = field(default=0, init=False)

    def respond(self, messages: Sequence[Message], tools: Sequence[ToolSpec], tool_choice: str | None = None) -> ModelResponse:
        key = cache_key(self.identity, messages, tools, tool_choice, self.replicate_index)
        hit = self.cache.get(key)
        if hit is not None:
            self.hits += 1
            return hit
        token = CURRENT_KEY.set(key)
        try:
            response = self.inner.respond(messages, tools, tool_choice=tool_choice)
        finally:
            CURRENT_KEY.reset(token)
        self.cache.put(key, replace(response, cached=False))
        failpoints.hit("cache_committed")
        self.misses += 1
        return response
