"""The dollar cap: money is reserved before a request goes out, and never forgotten."""

from __future__ import annotations

import threading

import pytest

from harness.budget import SpendLedger, cost_usd, worst_case_usd
from harness.errors import ProviderError

HAIKU, OPUS = "claude-haiku-5-5", "claude-opus-5-6"


def test_cost_counts_every_kind_of_token_at_its_own_price() -> None:
    usage = {"input_tokens": 1_000, "cache_creation_input_tokens": 10_000, "cache_read_input_tokens": 50_000,
             "output_tokens": 2_000}
    assert cost_usd(HAIKU, usage) == pytest.approx((1_000 * 0.10 + 10_000 * 0.125 + 50_000 * 0.01 + 2_000 * 0.50) / 1e6)
    assert cost_usd(OPUS, usage) == pytest.approx((1_000 * 4 + 10_000 * 5 + 50_000 * 0.20 + 2_000 * 20) / 1e6)


def test_haiku_costs_five_times_more_once_the_whole_prompt_passes_100k_tokens() -> None:
    at = {"input_tokens": 0, "cache_read_input_tokens": 100_000, "output_tokens": 1_000}
    over = {"input_tokens": 1, "cache_read_input_tokens": 100_000, "output_tokens": 1_000}
    assert cost_usd(HAIKU, at) == pytest.approx((100_000 * 0.01 + 1_000 * 0.50) / 1e6)
    assert cost_usd(HAIKU, over) == pytest.approx((1 * 0.50 + 100_000 * 0.05 + 1_000 * 2.50) / 1e6)


def test_a_model_without_a_price_is_refused_since_the_cap_could_not_hold() -> None:
    with pytest.raises(ValueError, match="no price"):
        cost_usd("claude-mystery-9", {})
    with pytest.raises(ValueError, match="no price"):
        worst_case_usd("claude-mystery-9", {"max_tokens": 1})


def test_the_worst_case_is_a_full_length_answer_to_an_uncached_prompt() -> None:
    worst = worst_case_usd(OPUS, {"max_tokens": 8192, "messages": [{"role": "user", "content": "x" * 40_000}]})
    likely = cost_usd(OPUS, {"cache_creation_input_tokens": 13_000, "output_tokens": 8192})
    assert likely < worst < 2 * likely  # above any real prompt, without reserving the whole budget


def test_a_request_that_could_pass_the_cap_is_never_sent(tmp_path) -> None:
    ledger = SpendLedger(tmp_path / "s.sqlite", cap_usd=1.0)
    ledger.settle(ledger.reserve(0.6, model=OPUS, run="r"), 0.5)
    with pytest.raises(ProviderError, match=r"\$1\.00") as info:
        ledger.reserve(0.51, model=OPUS, run="r")
    assert info.value.kind == "quota_exhausted"  # the runner stops the run on this kind
    ledger.reserve(0.49, model=OPUS, run="r")


def test_spend_survives_a_restart_and_an_unsettled_request_counts_in_full(tmp_path) -> None:
    first = SpendLedger(tmp_path / "s.sqlite", cap_usd=1.0)
    first.settle(first.reserve(0.4, model=HAIKU, run="a"), 0.1)
    first.reserve(0.3, model=OPUS, run="b")  # killed in flight: it may have been billed
    first.close()
    second = SpendLedger(tmp_path / "s.sqlite", cap_usd=1.0)
    assert second.spent() == pytest.approx(0.4)
    assert second.by_model() == {HAIKU: (1, pytest.approx(0.1), 0.0), OPUS: (1, 0.0, pytest.approx(0.3))}


def test_a_released_request_costs_nothing(tmp_path) -> None:
    ledger = SpendLedger(tmp_path / "s.sqlite", cap_usd=1.0)
    ledger.release(ledger.reserve(0.9, model=OPUS, run="r"))
    assert ledger.spent() == 0.0


def test_parallel_runs_cannot_pass_the_cap_together(tmp_path) -> None:
    """Two ledgers on one file stand in for two processes."""
    ledgers = [SpendLedger(tmp_path / "s.sqlite", cap_usd=1.0) for _ in range(2)]
    admitted = []

    def spend(ledger: SpendLedger) -> None:
        for _ in range(10):
            try:
                ledger.reserve(0.1, model=OPUS, run="r")
                admitted.append(1)
            except ProviderError:
                pass

    threads = [threading.Thread(target=spend, args=(ledger,)) for ledger in ledgers for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(admitted) == 10 and ledgers[0].spent() <= 1.0 + 1e-9


def test_spending_can_be_told_apart_by_run(tmp_path) -> None:
    ledger = SpendLedger(tmp_path / "s.sqlite", cap_usd=1.0)
    ledger.settle(ledger.reserve(0.2, model=HAIKU, run="a/1"), 0.01)
    ledger.settle(ledger.reserve(0.2, model=OPUS, run="a/1"), 0.02)
    ledger.reserve(0.2, model=OPUS, run="b/2")  # sent and never settled: it stays at its worst case
    assert ledger.by_run() == {"a/1": pytest.approx(0.03), "b/2": pytest.approx(0.2)}
