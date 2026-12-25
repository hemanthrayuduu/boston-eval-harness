"""Tier 1 (spec §2.2): the scorer's bounds, on every corpus claim, with agents
whose scores are known in advance."""

from __future__ import annotations

import math
from datetime import date

import pytest

from env.limitations import load_limitations
from env.loop import ReactScaffold, Task, run_episode
from env.models import ScriptedModel
from harness.ground_truth import load_ground_truth
from harness.score import score, scores_to_jsonl, summarize
from harness.trace import TraceWriter, read_trajectories
from shakedown_helpers import call, make_env


@pytest.fixture(scope="module")
def truths():
    return load_ground_truth(load_limitations())


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("snapshot") / "boston.duckdb")


def finite_value(truth) -> float | None:
    if truth.decision.value_range is None:
        return None
    return next((v for v in truth.decision.value_range if math.isfinite(v)), None)


def oracle(truth) -> ScriptedModel:
    args = {"verdict": truth.decision.final.value, "spec_sensitive": truth.is_spec_sensitive,
            "limitation_ids": sorted(truth.required_limitation_ids)}
    value = finite_value(truth)
    if value is not None:
        args["computed_value"] = value
    return ScriptedModel([call("submit_verdict", **args)])


AGENTS = {
    "oracle": oracle,
    "always_underdetermined": lambda t: ScriptedModel([call("submit_verdict", verdict="underdetermined", spec_sensitive=True)]),
    "always_supported": lambda t: ScriptedModel([call("submit_verdict", verdict="supported")]),
    "never_submits": lambda t: ScriptedModel([], fallback=call("list_tables")),
}


def run_agent(name, truths, env):
    out = []
    for claim_id, truth in sorted(truths.items()):
        task = Task(claim_id, f"claim {claim_id}", "test", date(2026, 1, 1), date(2026, 9, 23))
        out.append(run_episode(task, env, AGENTS[name](truth), ReactScaffold(), step_budget=2, run_id=name, config_hash=name))
    return out


def means(name, truths, env):
    records = score(run_agent(name, truths, env), truths)
    return {k: v.mean for k, v in summarize(records).metrics.items()}, records


def keyed(truths) -> int:
    return sum(t.has_answer_key for t in truths.values())


def test_the_oracle_scores_perfectly_wherever_a_metric_applies(truths, env) -> None:
    m, records = means("oracle", truths, env)
    assert m["verdict_accuracy"] == 1.0
    assert m["spec_sensitivity_recall"] == 1.0 and m["overclaim_rate"] == 0.0 and m["over_abstention_rate"] == 0.0
    assert m["false_alarm_rate"] == 0.0
    assert m["limitation_citation_f1"] == 1.0
    finite = {cid for cid, t in truths.items() if finite_value(t) is not None}
    for record in records:
        if record.metrics["value_in_range"] is not None:
            assert record.metrics["value_in_range"] == (1.0 if record.claim_id in finite else 0.0)


def test_only_changes_from_zero_have_no_value_to_score(truths) -> None:
    """The range is (inf, inf), so value_in_range does not apply. Pinned so another
    claim joining them is noticed."""
    infinite = sorted(cid for cid, t in truths.items() if t.decision.value_range and finite_value(t) is None)
    assert infinite == ["bpd-55042-part-one-homicide-a07", "bpd-55042-part-one-homicide-a15",
                        "bpd-55042-part-one-homicide-d14", "hand-globe-20250815-d14-homicides"]


def test_always_underdetermined_never_overclaims_and_always_over_abstains(truths, env) -> None:
    m, _ = means("always_underdetermined", truths, env)
    n_spec_sensitive = sum(t.is_spec_sensitive for t in truths.values())
    assert m["overclaim_rate"] == 0.0 and m["over_abstention_rate"] == 1.0 and m["spec_sensitivity_recall"] == 1.0
    assert m["false_alarm_rate"] == 1.0  # the recall above was bought by flagging everything
    assert m["verdict_accuracy"] == pytest.approx(n_spec_sensitive / keyed(truths))


def test_always_supported_overclaims_wherever_it_can(truths, env) -> None:
    m, _ = means("always_supported", truths, env)
    n_supported = sum(t.decision.final.value == "supported" for t in truths.values())
    assert m["overclaim_rate"] == 1.0 and m["over_abstention_rate"] == 0.0
    assert m["verdict_accuracy"] == pytest.approx(n_supported / keyed(truths))


def test_never_submitting_scores_zero_and_counts_as_abstaining(truths, env) -> None:
    m, records = means("never_submits", truths, env)
    assert {r.termination for r in records} == {"step_budget_exhausted"}
    assert m["verdict_accuracy"] == 0.0 and m["overclaim_rate"] == 0.0 and m["over_abstention_rate"] == 1.0
    assert m["value_in_range"] == 0.0 and m["limitation_citation_f1"] == 0.0


def test_scores_from_the_trace_file_match_scores_in_memory(truths, env, tmp_path) -> None:
    trajectories = run_agent("oracle", truths, env)
    TraceWriter(tmp_path / "t.jsonl").extend(trajectories)
    from_disk = list(read_trajectories(tmp_path / "t.jsonl"))
    assert scores_to_jsonl(score(from_disk, truths)) == scores_to_jsonl(score(trajectories, truths))
