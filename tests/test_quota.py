"""The quota gate: refuse what can never be sent, stop on a spent day, wait out a minute."""

from __future__ import annotations

import json
import threading
import time

import pytest

from harness.errors import ProviderError
from harness.quota import Limits, QuotaGate, load_limits


class Clock:
    def __init__(self, t: float = 1_790_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def gate(tmp_path, clock, **limits) -> QuotaGate:
    return QuotaGate(Limits(**limits), tmp_path / "q.json", clock=clock, sleep=clock.sleep)


def test_a_request_larger_than_the_minute_cap_is_never_sent(tmp_path) -> None:
    with pytest.raises(ProviderError) as info:
        gate(tmp_path, Clock(), tpm=8000).before_request(9000)
    assert info.value.kind == "request_rejected"


def test_a_spent_daily_request_quota_stops_with_the_reset_time(tmp_path) -> None:
    g = gate(tmp_path, Clock(), rpd=2)
    for _ in range(2):
        g.record(10, g.before_request(10))
    with pytest.raises(ProviderError, match="resets") as info:
        g.before_request(10)
    assert info.value.kind == "quota_exhausted"


def test_daily_counts_survive_a_restart_the_same_day_and_reset_the_next(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpd=1)
    g.record(1, g.before_request(1))
    with pytest.raises(ProviderError):
        gate(tmp_path, clock, rpd=1).before_request(1)
    clock.t += 86400
    gate(tmp_path, clock, rpd=1).before_request(1)


def test_what_is_left_of_the_day(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpd=3)
    g.before_request(1)
    assert g.left_today() == 2
    clock.t += 86400
    assert g.left_today() == 3  # a new day, though nothing has been sent in it yet
    assert gate(tmp_path, clock).left_today() is None  # no daily limit


def test_a_request_the_provider_turned_away_is_not_one_of_the_days(tmp_path) -> None:
    g = gate(tmp_path, Clock(), rpd=2)
    g.record(0, g.before_request(10), refused=True)
    assert g.left_today() == 2
    g.record(0, g.before_request(10))  # a dropped connection: it may have been answered
    assert g.left_today() == 1


def test_the_daily_token_quota(tmp_path) -> None:
    g = gate(tmp_path, Clock(), tpd=100)
    g.record(60, g.before_request(60))
    with pytest.raises(ProviderError):
        g.before_request(50)


def test_a_per_minute_limit_waits_instead_of_failing(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpm=2)
    for _ in range(2):
        g.record(1, g.before_request(1))
    start = clock.t
    g.before_request(1)
    assert clock.t - start >= 60


def test_the_run_budget(tmp_path) -> None:
    g = QuotaGate(Limits(max_requests=3), tmp_path / "q.json", run_requests=3, clock=Clock())
    with pytest.raises(ProviderError) as info:
        g.before_request(1)
    assert info.value.kind == "quota_exhausted"


def test_state_is_written_atomically_and_a_corrupt_file_says_what_to_do(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpd=10)
    g.record(1, g.before_request(1))
    assert json.loads((tmp_path / "q.json").read_text())["requests"] == 1
    assert not list(tmp_path.glob("*.tmp"))
    (tmp_path / "q.json").write_text('{"day": "2026-')
    with pytest.raises(ValueError, match="delete it"):
        gate(tmp_path, clock, rpd=10)


def test_the_committed_limits_parse() -> None:
    assert load_limits("groq", "openai/gpt-oss-20b") == Limits(rpm=30, rpd=1000, tpm=8000, tpd=200000)
    assert load_limits("openrouter", "anything:free") == Limits(rpm=20, rpd=1000, shared=True)
    assert load_limits("ollama", "llama3.2:3b") == Limits()


def test_per_model_overrides_and_typos(tmp_path) -> None:
    path = tmp_path / "limits.toml"
    path.write_text('[p]\nrpm = 10\n[p."big-model"]\nrpm = 2\n[x]\nrpmm = 1\n')
    assert load_limits("p", "big-model", path).rpm == 2
    assert load_limits("p", "other", path).rpm == 10
    with pytest.raises(TypeError):
        load_limits("x", "m", path)


def test_two_threads_cannot_both_take_the_last_slot(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpm=1)
    admitted = []

    def take() -> None:
        g.before_request(1)
        admitted.append(clock.t)

    threads = [threading.Thread(target=take) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(admitted) == 2 and max(admitted) - min(admitted) >= 60


def test_record_is_not_blocked_while_another_request_waits(tmp_path) -> None:
    clock = Clock()
    sleeping, release = threading.Event(), threading.Event()

    def slow_sleep(seconds: float) -> None:
        sleeping.set()
        release.wait(5)
        clock.t += seconds

    g = QuotaGate(Limits(rpm=1), tmp_path / "q.json", clock=clock, sleep=slow_sleep)
    reserved = g.before_request(1)
    waiter = threading.Thread(target=g.before_request, args=(1,))
    waiter.start()
    assert sleeping.wait(5)
    started = time.monotonic()
    g.record(1, reserved)
    assert time.monotonic() - started < 1
    release.set()
    waiter.join(5)
