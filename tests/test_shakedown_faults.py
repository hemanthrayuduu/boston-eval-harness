"""Tier 1 (spec §2.2, §4 Stage 1): every fault class through the production model
stack, replay through the real sandbox, and SIGKILL at every failpoint."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from env.loop import ReactScaffold
from harness.errors import ProviderError
from harness.quota import Limits, QuotaGate
from harness.runlog import JsonlLog, duplicate_fetches
from harness.runner import run
from harness.trace import read_trajectories
from shakedown_helpers import QUERY_AGENT, ScriptPoster, http_stack, identity, make_env, tasks


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("snapshot") / "boston.duckdb")


def outcome_of(env, out, poster, n=1, gate=None):
    model, cache = http_stack(out, poster, gate=gate)
    try:
        return run(identity(), tasks(n), model=model, env=env, scaffold=ReactScaffold(), out_dir=out)
    finally:
        cache.close()


def attempts(out):
    return list(JsonlLog(out / "attempts.jsonl").read())


def requests_log(out):
    return list(JsonlLog(out / "requests.jsonl").read())


@pytest.mark.parametrize("fault", [
    ProviderError("HTTP 429: Rate limit exceeded: limit_rpm", status=429, retry_after=1),
    ProviderError("transport failure: read timed out", transient=True),
    {"error": {"code": 502, "message": "upstream overloaded"}},
], ids=["rate-limit", "transport", "error-in-200"])
def test_transient_faults_are_retried_and_the_claim_completes(env, tmp_path, fault) -> None:
    poster = ScriptPoster(faults={1: fault})
    outcome = outcome_of(env, tmp_path, poster)
    assert outcome.complete and poster.calls == 3  # the fault, then two turns
    log = requests_log(tmp_path)
    assert [r["outcome"] for r in log] == ["error", "ok", "ok"]
    assert log[0]["error_class"] == "infra:transient"


@pytest.mark.parametrize("fault,error_class", [
    (ProviderError("HTTP 429: Rate limit exceeded: free-models-per-day", status=429), "infra:quota_exhausted"),
    (ProviderError("HTTP 402: You have exceeded your monthly included credits", status=402), "infra:quota_exhausted"),
    (ProviderError("HTTP 413: Request too large for model on tokens per minute (TPM)", status=413), "infra:request_rejected"),
    ({"id": "x", "model": "m"}, "infra:provider_malformed"),
], ids=["daily-quota", "credits", "too-large", "no-choices"])
def test_permanent_faults_are_classified_not_retried_and_never_scored(env, tmp_path, fault, error_class) -> None:
    poster = ScriptPoster(faults={1: fault})
    outcome = outcome_of(env, tmp_path, poster)
    assert poster.calls == 1 and outcome.scorable == 0
    [attempt] = attempts(tmp_path)
    assert attempt["error_class"] == error_class
    assert (outcome.stopped is not None) == (error_class == "infra:quota_exhausted")


def test_exhausted_retries_leave_the_claim_incomplete(env, tmp_path) -> None:
    poster = ScriptPoster(faults={i: ProviderError("HTTP 503", status=503) for i in range(1, 6)})  # max_retries=4
    outcome = outcome_of(env, tmp_path, poster)
    assert poster.calls == 5 and outcome.incomplete == ("c0",)
    assert attempts(tmp_path)[0]["error_class"] == "infra:transient"


def test_a_request_too_big_for_the_tier_is_never_sent(env, tmp_path) -> None:
    poster = ScriptPoster()
    outcome_of(env, tmp_path, poster, gate=QuotaGate(Limits(tpm=50), tmp_path / "quota.json"))
    assert poster.calls == 0
    assert attempts(tmp_path)[0]["error_class"] == "infra:request_rejected"
    assert requests_log(tmp_path)[0]["outcome"] == "not_sent"


def test_agent_mistakes_stay_in_the_scored_trajectory(env, tmp_path) -> None:
    script = [("query", {"sql": "SELECT * FROM read_csv('/etc/passwd')"}), ("submit_verdict", {"verdict": "supported"})]
    outcome = outcome_of(env, tmp_path, ScriptPoster(script=script))
    [trajectory] = list(read_trajectories(tmp_path / "trajectories.jsonl"))
    assert outcome.complete and trajectory.tool_calls[0].error_class.startswith("guard:")
    assert not attempts(tmp_path)


def test_unparseable_tool_arguments_are_the_agents_mistake(env, tmp_path) -> None:
    bad = {"id": "gen-bad", "model": "m", "usage": {}, "choices": [{"finish_reason": "tool_calls", "message": {
        "content": "", "tool_calls": [{"id": "call-0", "type": "function",
                                       "function": {"name": "query", "arguments": "{sql: SELECT"}}]}}]}
    outcome = outcome_of(env, tmp_path, ScriptPoster(faults={1: bad}))
    [trajectory] = list(read_trajectories(tmp_path / "trajectories.jsonl"))
    assert outcome.complete and trajectory.tool_calls[0].error_class == "bad_arguments"
    assert not attempts(tmp_path)


def test_a_resumed_run_replays_query_turns_from_the_cache(tmp_path) -> None:
    """End to end through the sandbox, on a table big enough for DuckDB to
    parallelize an unordered GROUP BY. If the rows came back in a different order,
    the replayed prompt would miss the cache and pay again."""
    env = make_env(tmp_path / "big.duckdb", rows=1_000_000)
    out = tmp_path / "run"
    outcome_of(env, out, ScriptPoster(script=QUERY_AGENT), n=2)
    (out / "trajectories.jsonl").unlink()  # as if killed after every response was cached
    poster = ScriptPoster(script=QUERY_AGENT)
    assert outcome_of(env, out, poster, n=2).complete
    assert poster.calls == 0 and duplicate_fetches(out / "requests.jsonl") == {}


# -- kill and resume, in a real child process ---------------------------------

CHILD = Path(__file__).resolve().parent / "shakedown_kill_child.py"
KILL_POINTS = (
    [f"response_received:{n}" for n in range(1, 7)]
    + [f"cache_committed:{n}" for n in range(1, 7)]
    + [f"trajectory_written:{n}" for n in range(1, 4)]
)  # 3 claims x 2 model calls: every position of every failpoint


def child(work: Path, failpoint: str | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HARNESS_FAILPOINT"}
    if failpoint:
        env["HARNESS_FAILPOINT"] = failpoint
    return subprocess.run([sys.executable, str(CHILD), str(work)], env=env, capture_output=True, text=True, timeout=180)


def comparable(path: Path) -> list[dict]:
    """Trajectories minus what legitimately differs between runs: latencies, and
    whether a call was served from the cache. A list in file order, not a dict
    keyed by claim ID -- a claim scored twice after a bad resume must not
    silently overwrite its earlier record and disappear from the comparison."""
    out = []
    for trajectory in read_trajectories(path):
        record = trajectory.model_dump(mode="json")
        for call in record["llm_calls"]:
            call.pop("latency_ms")
            call.pop("cached")
        for call in record["tool_calls"]:
            call.pop("latency_ms")
        out.append(record)
    return out


@pytest.fixture(scope="module")
def uninterrupted(tmp_path_factory) -> list[dict]:
    work = tmp_path_factory.mktemp("uninterrupted")
    result = child(work)
    assert result.returncode == 0, result.stderr
    return comparable(work / "run" / "trajectories.jsonl")


@pytest.mark.slow
@pytest.mark.parametrize("failpoint", KILL_POINTS)
def test_kill_then_resume_matches_an_uninterrupted_run(tmp_path, uninterrupted, failpoint) -> None:
    killed = child(tmp_path, failpoint)
    assert killed.returncode == -signal.SIGKILL, killed.stderr
    resumed = child(tmp_path)
    assert resumed.returncode == 0, resumed.stderr
    trajectories_path = tmp_path / "run" / "trajectories.jsonl"
    assert [t.claim_id for t in read_trajectories(trajectories_path)] == ["c0", "c1", "c2"]
    assert comparable(trajectories_path) == uninterrupted
    extra = sum(n - 1 for n in duplicate_fetches(tmp_path / "run" / "requests.jsonl").values())
    # Only a kill between a response arriving and its cache commit can cost a repeat.
    assert extra == (1 if failpoint.startswith("response_received") else 0)
