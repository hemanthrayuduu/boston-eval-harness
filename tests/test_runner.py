"""The runner: resumable, never scoring infrastructure, stopping when it should."""

from __future__ import annotations

import json

import pytest

from env.loop import ReactScaffold
from harness.errors import ProviderError
from harness.runlog import JsonlLog
from harness.runner import run
from harness.trace import read_trajectories
from shakedown_helpers import TurnScript, identity, make_env, tasks


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("snapshot") / "boston.duckdb")


def go(env, out, model, n=3, **kwargs):
    return run(identity(), tasks(n), model=model, env=env, scaffold=ReactScaffold(), out_dir=out, **kwargs)


class FailOn:
    """TurnScript, except that claims whose text contains one of ``texts`` raise ``error``."""

    def __init__(self, error, texts) -> None:
        self.error, self.texts, self.inner = error, set(texts), TurnScript()

    def respond(self, messages, tools, tool_choice=None):
        claim = next(m.content for m in messages if m.role == "user")
        if any(text in claim for text in self.texts):
            raise self.error
        return self.inner.respond(messages, tools, tool_choice)


def attempts(out):
    return list(JsonlLog(out / "attempts.jsonl").read())


def test_every_claim_gets_a_trajectory_and_the_directory_records_its_run(env, tmp_path) -> None:
    outcome = go(env, tmp_path, TurnScript())
    assert outcome.complete and outcome.scorable == 3
    assert json.loads((tmp_path / "run.json").read_text())["run_id"] == identity().run_id
    assert sorted(t.claim_id for t in read_trajectories(tmp_path / "trajectories.jsonl")) == ["c0", "c1", "c2"]


def test_a_second_call_resumes_and_runs_nothing(env, tmp_path) -> None:
    go(env, tmp_path, TurnScript())
    model = TurnScript()
    assert go(env, tmp_path, model).complete and model.calls == 0


def test_an_infrastructure_failure_is_an_attempt_not_a_trajectory(env, tmp_path) -> None:
    outcome = go(env, tmp_path, FailOn(ProviderError("HTTP 503", status=503), {"number 1 "}))
    assert outcome.scorable == 2 and outcome.incomplete == ("c1",)
    [attempt] = attempts(tmp_path)
    assert (attempt["claim_id"], attempt["error_class"]) == ("c1", "infra:transient")
    assert attempt["trajectory"]["termination"] == "fatal_error"
    assert "c1" not in {t.claim_id for t in read_trajectories(tmp_path / "trajectories.jsonl")}


def test_an_exhausted_quota_stops_the_run_and_a_later_call_finishes_it(env, tmp_path) -> None:
    quota = ProviderError("HTTP 429: Rate limit exceeded: free-models-per-day", status=429)
    outcome = go(env, tmp_path, FailOn(quota, {"number 1 "}), n=4)
    assert outcome.stopped and "free-models-per-day" in outcome.stopped
    assert outcome.scorable == 1 and set(outcome.incomplete) == {"c1", "c2", "c3"}
    later = go(env, tmp_path, TurnScript(), n=4)
    assert later.complete and later.scorable == 4


def test_quota_stops_do_not_use_up_a_claims_attempts(env, tmp_path) -> None:
    quota = ProviderError("HTTP 429: Rate limit exceeded: free-models-per-day", status=429)
    for _ in range(3):  # re-run the same day, before the reset
        assert go(env, tmp_path, FailOn(quota, {"number 0 "}), n=2).stopped
    later = go(env, tmp_path, TurnScript(), n=2)
    assert later.complete and later.scorable == 2 and later.gave_up == ()


def test_a_provider_that_is_down_stops_the_run_instead_of_burning_every_claim(env, tmp_path) -> None:
    outcome = go(env, tmp_path, FailOn(ConnectionError("connection refused"), {"Claim number "}), n=10)
    assert outcome.stopped and "in a row" in outcome.stopped
    assert len(attempts(tmp_path)) == 3


def test_a_claim_that_keeps_failing_is_given_up_after_max_attempts(env, tmp_path) -> None:
    model = FailOn(ProviderError("HTTP 503", status=503), {"number 0 "})
    for _ in range(3):
        go(env, tmp_path, model, n=1)
    outcome = go(env, tmp_path, model, n=1)
    assert outcome.gave_up == ("c0",) and outcome.incomplete == ()
    assert len(attempts(tmp_path)) == 3


def test_a_harness_bug_is_recorded_with_its_traceback(env, tmp_path) -> None:
    class BrokenScaffold(ReactScaffold):
        def opening(self, task, env, budget):
            raise RuntimeError("scaffold bug")

    outcome = run(identity(), tasks(1), model=TurnScript(), env=env, scaffold=BrokenScaffold(), out_dir=tmp_path)
    [attempt] = attempts(tmp_path)
    assert attempt["error_class"] == "harness:RuntimeError" and "scaffold bug" in attempt["traceback"]
    assert outcome.incomplete == ("c0",)


def test_a_directory_belongs_to_one_run(env, tmp_path) -> None:
    go(env, tmp_path, TurnScript(), n=1)
    with pytest.raises(ValueError, match="belongs to run"):
        run(identity(step_budget=5), tasks(1), model=TurnScript(), env=env, scaffold=ReactScaffold(), out_dir=tmp_path)


def test_a_torn_trace_line_is_repaired_before_resuming(env, tmp_path) -> None:
    go(env, tmp_path, TurnScript(), n=2)
    path = tmp_path / "trajectories.jsonl"
    lines = path.read_text().splitlines()
    path.write_text(lines[0] + "\n" + lines[1][: len(lines[1]) // 2])  # killed mid-write
    outcome = go(env, tmp_path, TurnScript(), n=2)
    assert outcome.complete and len(list(read_trajectories(path))) == 2


def test_two_workers_write_each_claim_once(env, tmp_path) -> None:
    outcome = go(env, tmp_path, TurnScript(), n=8, concurrency=2)
    ids = [t.claim_id for t in read_trajectories(tmp_path / "trajectories.jsonl")]
    assert outcome.complete and len(ids) == 8 and len(set(ids)) == 8
