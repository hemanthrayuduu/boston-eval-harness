"""A hard dollar cap on paid API calls, across every run, resume and process.

Each request reserves the most it could cost *before* it is sent, and is settled
to what it did cost once the response arrives. If the reservation would pass the
cap, the request is not sent and the run stops cleanly, like a spent quota. So
the total can approach the cap but not pass it.

A request that was sent but never settled -- the process was killed, the
connection dropped mid-answer -- may have been billed, so it stays on the ledger
at its worst case. The ledger can overstate what was spent; it does not
understate it.

The ledger is one SQLite file under ``runs/budget/``. Deleting it forgets what
was spent. The provider's own spend limit (Claude Console -> Spend limits) is the
second lock, and the only one that covers calls made outside this harness.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.errors import ProviderError

__all__ = ["Price", "PRICES", "cost_usd", "worst_case_usd", "SpendLedger", "SpendMeter"]


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    cache_write: float
    """5-minute writes, the only kind the adapter asks for."""
    cache_read: float
    output: float


# https://platform.claude.com/docs/en/about-claude/pricing, checked 2026-12-24.
PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.125, 0.01, 0.50),
    "claude-sonnet-5-6": Price(2.00, 2.50, 0.10, 10.00),
    "claude-opus-5-6": Price(4.00, 5.00, 0.20, 20.00),
}
# Haiku 5.5 charges more for the whole request once its prompt -- cached tokens
# included -- passes 100,000 tokens. Sonnet and Opus have one price at any length.
_LONG_PROMPT_TOKENS = 100_000
_LONG_PRICES: dict[str, Price] = {"claude-haiku-5-5": Price(0.50, 0.625, 0.05, 2.50)}


def _price(model: str, prompt_tokens: int) -> Price:
    if model not in PRICES:
        raise ValueError(f"no price for {model!r} in harness.budget.PRICES, so the dollar cap could not hold; add it first")
    if prompt_tokens > _LONG_PROMPT_TOKENS:
        return _LONG_PRICES.get(model, PRICES[model])
    return PRICES[model]


def cost_usd(model: str, usage: Mapping[str, Any]) -> float:
    """What one response cost, from its own ``usage``. ``input_tokens`` is only the
    uncached remainder; cache writes and reads are counted apart from it."""
    fresh = int(usage.get("input_tokens") or 0)
    written = int(usage.get("cache_creation_input_tokens") or 0)
    read = int(usage.get("cache_read_input_tokens") or 0)
    price = _price(model, fresh + written + read)
    return (fresh * price.input + written * price.cache_write + read * price.cache_read
            + int(usage.get("output_tokens") or 0) * price.output) / 1e6


def worst_case_usd(model: str, payload: Mapping[str, Any]) -> float:
    """The most this request could cost: nothing cached, and an answer that runs to
    ``max_tokens``. The first real run measured 2.3 to 2.7 characters a token (tool
    schemas and results are dense), so 1.5 leaves room: an estimate that is too low
    breaks the cap, one that is too high only stops a run a few cents early."""
    prompt_tokens = len(json.dumps(payload, separators=(",", ":"), default=str)) * 2 // 3
    price = _price(model, prompt_tokens)
    return (prompt_tokens * price.cache_write + int(payload["max_tokens"]) * price.output) / 1e6


class SpendLedger:
    def __init__(self, path: str | Path, *, cap_usd: float) -> None:
        self.path, self.cap_usd = Path(path), cap_usd
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30.0)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS spend (id INTEGER PRIMARY KEY, ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "run TEXT NOT NULL, model TEXT NOT NULL, reserved_usd REAL NOT NULL, actual_usd REAL)"
        )

    def _spent(self) -> float:
        return self._conn.execute("SELECT coalesce(sum(coalesce(actual_usd, reserved_usd)), 0) FROM spend").fetchone()[0]

    def reserve(self, usd: float, *, model: str, run: str) -> int:
        with self._lock:
            # IMMEDIATE takes the write lock before reading the total, so two
            # processes cannot both see room for the last few cents.
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                spent = self._spent()
                if spent + usd > self.cap_usd:
                    raise ProviderError(
                        f"dollar cap: ${spent:.2f} of ${self.cap_usd:.2f} is spent or reserved, and the next request "
                        f"could cost up to ${usd:.4f}. Nothing was sent.",
                        kind="quota_exhausted",
                    )
                hold = self._conn.execute("INSERT INTO spend (run, model, reserved_usd) VALUES (?, ?, ?)", (run, model, usd)).lastrowid
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")
            return int(hold)

    def settle(self, hold: int, usd: float) -> None:
        with self._lock:
            self._conn.execute("UPDATE spend SET actual_usd = ? WHERE id = ?", (usd, hold))

    def release(self, hold: int) -> None:
        """For a request that was certainly not billed."""
        with self._lock:
            self._conn.execute("DELETE FROM spend WHERE id = ?", (hold,))

    def spent(self) -> float:
        """Settled costs, plus the worst case of every request never settled."""
        with self._lock:
            return self._spent()

    def by_model(self) -> dict[str, tuple[int, float, float]]:
        """model -> (requests, settled USD, USD held for requests never settled)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT model, count(*), coalesce(sum(actual_usd), 0.0), "
                "coalesce(sum(CASE WHEN actual_usd IS NULL THEN reserved_usd END), 0.0) FROM spend GROUP BY model ORDER BY model"
            ).fetchall()
        return {model: (n, settled, held) for model, n, settled, held in rows}

    def by_run(self) -> dict[str, float]:
        """run label -> USD, counted as in ``spent``."""
        with self._lock:
            return dict(self._conn.execute("SELECT run, sum(coalesce(actual_usd, reserved_usd)) FROM spend GROUP BY run ORDER BY run").fetchall())

    def close(self) -> None:
        self._conn.close()


@dataclass(frozen=True)
class SpendMeter:
    """One run's view of the ledger: what ``harness.runlog.instrument`` calls."""

    ledger: SpendLedger
    model: str
    run: str

    def reserve(self, payload: Mapping[str, Any]) -> int:
        return self.ledger.reserve(worst_case_usd(self.model, payload), model=self.model, run=self.run)

    def settle(self, hold: int, usage: Mapping[str, Any]) -> float:
        usd = cost_usd(self.model, usage)
        self.ledger.settle(hold, usd)
        return usd

    def failed(self, hold: int, err: BaseException) -> None:
        """Keep the reservation unless the failure says the request was not billed."""
        if not getattr(err, "may_be_billed", True):
            self.ledger.release(hold)
