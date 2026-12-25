"""What a claim is judged on, in words: the rule its label tests, told to the agent.

Most claims state more than one number ("at 2,174, down from 2,258 (-4.0%)"), and
the label tests one of them within a tolerance. The first Claude runs were told
neither, so an agent whose percent change matched ours still rejected claims
because the counts did not reproduce (experiments/SHAKEDOWN.md, section 8).

The limits come from the assertion's own ``accepted()`` range, so the rule cannot
say one thing while the label tests another. It says which number and how close,
never how to count or which pitfalls apply: finding those is the task.
"""

from __future__ import annotations

from claims.schema import Claim

__all__ = ["judging_rule"]


def _range(accepted: tuple[float, bool, float, bool], fmt: str, unit: str = "") -> str:
    low, low_strict, high, high_strict = accepted
    lo, hi = f"{low:{fmt}}{unit}", f"{high:{fmt}}{unit}"
    if low == high:
        return lo
    bounded = [abs(x) != float("inf") for x in (low, high)]
    if all(bounded) and not low_strict and not high_strict:
        return f"between {lo} and {hi}"
    parts = []
    if bounded[0]:
        parts.append(f"{'above' if low_strict else 'at least'} {lo}")
    if bounded[1]:
        parts.append(f"{'below' if high_strict else 'at most'} {hi}")
    return " and ".join(parts)


def judging_rule(claim: Claim) -> str:
    assertion, window = claim.assertion, claim.window
    if assertion.kind == "change":
        base = "five-year average" if window.kind == "vs_five_year_average" else "earlier period"
        from_zero = "A rise from zero counts. " if assertion.stated_pct is None and assertion.direction == "up" else ""
        return (
            f"The percent change from the {base} to the current period, as you compute it from this data. "
            f"The claim holds if that change is {_range(assertion.accepted(), '+g', '%')}. "
            f"{from_zero}"
            "Any counts in the claim are context: do not judge them. "
            "Report the percent change as computed_value, or leave it out if the earlier figure is zero."
        )
    if assertion.kind == "level":
        return (
            "The figure the claim states, as you compute it from this data. "
            f"The claim holds if it is {_range(assertion.accepted(), 'g')}. Report it as computed_value."
        )
    if assertion.kind == "comparison":
        reference = claim.stated.get("reference")
        subject = "The highest yearly count in the claim's period" if claim.stated.get("per_year_max") else "The count the claim is about"
        against = f"minus {reference:g}" if reference is not None else "minus the figure it is compared with"
        return (
            f"{subject}, {against}, as you compute it from this data. "
            f"The claim holds if the difference is {_range(assertion.accepted(), 'g')}. Report the difference as computed_value."
        )
    among = "the places compared"
    if window.reference_years:
        first, last = window.reference_years
        among = f"the same period in each year from {first} to {last}"
    return (
        f"The rank among {among}, where 1 is the lowest, as you compute it from this data. "
        f"The claim holds if the rank is {_range(assertion.accepted(), 'g')}. Report the rank as computed_value."
    )
