"""What the agent is told to judge must be what the label tests."""

from __future__ import annotations

from datetime import date

import pytest

from claims.corpus import load_corpus
from claims.judging import judging_rule
from env.loop import ReactScaffold, SingleShotScaffold, Task

CLAIMS = load_corpus()
SNAPSHOT = date(2026, 12, 24)


def rule(claim_id: str) -> str:
    return judging_rule(CLAIMS[claim_id])


@pytest.mark.parametrize("claim_id", [i for i, c in CLAIMS.items() if c.assertion.kind in ("change", "level")])
def test_the_accepted_range_is_exactly_what_the_label_accepts(claim_id) -> None:
    """If the two drift apart, the agent is told one rule and marked on another."""
    assertion = CLAIMS[claim_id].assertion
    low, low_strict, high, high_strict = assertion.accepted()
    for value in [n / 4 for n in range(-3000, 3001)] + [edge + step for edge in (low, high) for step in (-1e-6, 1e-6)]:
        above = value > low if low_strict else value >= low
        below = value < high if high_strict else value <= high
        if abs(value) != float("inf"):
            assert assertion.holds(value) == (above and below), value


def test_a_claim_with_counts_is_judged_on_the_percent_change_alone() -> None:
    text = rule("bpd-55042-part-one-totals-a01")  # 2,174, down from 2,258 (-4.0%)
    assert "percent change" in text
    assert "at least -9%" in text and "below -1%" in text
    assert "do not judge" in text and "counts" in text


def test_each_shape_of_change_claim_states_its_own_limits() -> None:
    assert "between +4.8% and +14.8%" in rule("bpd-24164-part-one-robbery-attempted-city")  # +9.8%
    assert "between -1% and +1%" in rule("hand-wbur-20241227-major-crime-up-1")  # "flat"
    shootings = rule("hand-bostongov-20251219-shooting-victims-vs-5yr")  # "more than 30%" below the average
    assert "at most -30%" in shootings and "five-year average" in shootings
    assert "above +1%" in rule("bpd-55042-part-one-homicide-a07")  # up from 0, no percentage


def test_a_claim_that_only_says_up_counts_a_rise_from_zero() -> None:
    """The label accepts it (an infinite change is above +1%), but Haiku was told only
    "above +1%" and called all three such claims undecidable."""
    for claim_id, claim in CLAIMS.items():
        only_says_up = claim.assertion.kind == "change" and claim.assertion.direction == "up" and claim.assertion.stated_pct is None
        assert ("A rise from zero counts" in rule(claim_id)) == only_says_up, claim_id
    assert CLAIMS["bpd-55042-part-one-homicide-a07"].assertion.holds(float("inf"))


def test_other_kinds_say_which_number_to_report() -> None:
    assert "between 18.05 and 19.95" in rule("hand-bostoncom-20260112-gun-homicides-19")
    threshold = rule("hand-bostoncom-20260112-survived-over-100")
    assert "minus 100" in threshold and "above 0" in threshold
    yearly = rule("hand-bostoncom-20241229-under-200-victims")
    assert "highest" in yearly and "minus 200" in yearly and "below 0" in yearly
    rank = rule("hand-gbh-20251215-second-lowest-20yr")
    assert "2006" in rank and "2025" in rank and "1 is the lowest" in rank and "is 2" in rank


@pytest.mark.parametrize("claim_id", list(CLAIMS))
def test_every_claim_has_a_rule_and_it_gives_no_method_away(claim_id) -> None:
    text = rule(claim_id)
    assert "computed_value" in text
    for giveaway in ("distinct", "incident_number", "offense_code", "lim-", "unverifiable", "underdetermined"):
        assert giveaway not in text.lower()


@pytest.mark.parametrize("scaffold", [ReactScaffold(), SingleShotScaffold()])
def test_the_agent_is_shown_the_rule(scaffold, tmp_path) -> None:
    from shakedown_helpers import make_env

    claim = CLAIMS["bpd-55042-part-one-totals-a01"]
    opening = scaffold.opening(Task.from_claim(claim, SNAPSHOT), make_env(tmp_path / "b.duckdb"), 12)
    assert claim.paraphrase in opening[1].content and judging_rule(claim) in opening[1].content
