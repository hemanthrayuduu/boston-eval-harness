"""Right or wrong, by code: no AI judges anything, and the wording isn't graded.

=============  =================================================================
Count          within 1% of a fair reading; exact below 100
Change         within 1 percentage point, and the right direction
List           the same items, no more and no fewer; numbers within 1% if asked for
Ranking        the same order; ties may swap
Needs care     as above, against any fair reading
Data can't say it says so
=============  =================================================================

Also here: a first guess at why an answer is wrong (a person settles it), and the two
statistics the report uses.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from harness.trace import AnswerItem, SubmittedAnswer, Trajectory
from opencontext_eval.checks import rows_left_out, rows_shown

if TYPE_CHECKING:
    from opencontext_eval.answers import AnswerSheet, Worked
    from opencontext_eval.environment import ReplyLog
    from opencontext_eval.questions import Question

__all__ = ["CAUSES", "EXACT_BELOW", "GRADER_VERSION", "Cause", "Grade", "grade", "interval", "name_key", "sign_test", "suggest_cause", "would_be_right"]

GRADER_VERSION = "1.1.0"
"""Part of a run's identity. Change it when any rule here changes."""

EXACT_BELOW = 100
_WITHIN = 0.01
_POINTS = 1.0
_ROUNDING = 1e-9


@dataclass(frozen=True)
class Grade:
    right: bool
    why: str
    reading: str | None = None
    """Which fair reading it matched."""
    trap: str | None = None
    """Which known wrong reading it fell for."""


def name_key(name: str) -> str:
    """Two names are the same if only case, spaces, punctuation or "&" differ."""
    return "".join(c for c in name.casefold().replace("&", " and ") if c.isalnum())


def _known_as(name: str) -> Iterator[str]:
    """As given, then without its brackets, then what is in them: "2023-01 (January)" is
    January, whichever of the two the City uses."""
    yield name_key(name)
    yield name_key(re.sub(r"\([^()]*\)", " ", name))
    yield from map(name_key, re.findall(r"\(([^()]*)\)", name))


def _stands_for(name: str, right: Mapping[str, object], also: Mapping[str, str]) -> str:
    """The one right item this name means, or its own key if it means none of them."""
    keys = [also.get(key, key) for key in _known_as(name)]
    return next((key for key in keys if key in right), keys[0])


def _close(given: float, key: float) -> bool:
    return abs(given - key) <= (abs(key) * _WITHIN if abs(key) >= EXACT_BELOW else 0.0) + _ROUNDING


def _wrong_with(question: Question, given: SubmittedAnswer, key: Worked) -> str | None:
    """What is wrong with this answer, held against one reading. None if it is right."""
    if question.form in ("list", "ranking"):
        return _wrong_with_list(question, given.items, key)
    if given.value is None:
        return "gave a list, and the question asks for one number"
    if question.form == "number":
        return None if _close(given.value, key.value) else f"gave {given.value:,.10g}, and it is {key.value:,.10g}"
    if given.value * key.value <= 0 and given.value != key.value:
        return f"gave {given.value:+.1f}%, the wrong direction: it is {key.value:+.1f}%"
    return None if abs(given.value - key.value) <= _POINTS + _ROUNDING else f"gave {given.value:+.1f}%, and it is {key.value:+.1f}%"


def _wrong_with_list(question: Question, given: Sequence[AnswerItem], key: Worked) -> str | None:
    if not given:
        return "gave no list"
    also = {name_key(said): name_key(meant) for said, meant in question.spellings.items()}
    right = {name_key(name): (name, n) for name, n in key.items}
    names = [_stands_for(i.name, right, also) for i in given]
    problems = []
    if missing := [name for k, (name, _) in right.items() if k not in names]:
        problems.append(f"left out {_some(missing)}")
    if extra := [i.name for i, k in zip(given, names, strict=True) if k not in right]:
        problems.append(f"added {_some(extra)}")
    if twice := [i.name for at, (i, k) in enumerate(zip(given, names, strict=True)) if k in names[:at]]:
        problems.append(f"gave {_some(twice)} twice")
    if question.with_numbers:
        off = [f"{right[k][0]} ({'no number' if i.value is None else f'{i.value:,.10g}'}, and it is {right[k][1]:,.10g})"
               for i, k in zip(given, names, strict=True) if k in right and (i.value is None or not _close(i.value, right[k][1]))]
        if off:
            problems.append(f"has the wrong number for {_some(off)}")
    if not problems and question.form == "ranking" and [right[k][1] for k in names] != [n for _, n in key.items]:
        problems.append(f"has the wrong order: it is {_some([name for name, _ in key.items])}")
    return "; ".join(problems) or None


def _some(names: Sequence[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def grade(question: Question, submitted: SubmittedAnswer | None, sheets: Sequence[AnswerSheet]) -> Grade:
    """Held against every fair reading, on each day's answers."""
    for sheet in sheets:
        if question.id not in sheet.accept:
            raise KeyError(f"{question.id} isn't on the answer sheet of {sheet.day}")
    if submitted is None:
        return Grade(False, "never handed in an answer")
    if not submitted.can_answer:
        if question.kind == "cannot":
            return Grade(True, "said the data can't answer it")
        return Grade(False, "said it can't be answered, and it can")

    trap = next((t.reading for sheet in sheets for t in sheet.trap.get(question.id, ()) if _wrong_with(question, submitted, t) is None), None)
    if question.kind == "cannot":
        return Grade(False, "gave an answer the data can't support", trap=trap)
    wrong = []
    for sheet in sheets:
        for key in sheet.accept[question.id]:
            if (why := _wrong_with(question, submitted, key)) is None:
                return Grade(True, f"right on {sheet.day}: {key.reading}", reading=key.reading)
            wrong.append(why)
    return Grade(False, wrong[0], trap=trap)


def would_be_right(question: Question, trap: Worked, accepted: Sequence[Worked]) -> str | None:
    """The fair reading a trap can't be told apart from, if there is one."""
    given = SubmittedAnswer(can_answer=True, value=trap.value,
                            items=() if question.form == "change" else tuple(AnswerItem(name=name, value=n) for name, n in trap.items))
    return next((key.reading for key in accepted if _wrong_with(question, given, key) is None), None)


# -- why it is wrong ---------------------------------------------------------------------------------


CAUSES = {
    "tool": ("a call failed", "rows were left out", "something was wrong or missing, with no warning"),
    "AI": ("had the right numbers and still got it wrong", "wrong table, dates or counting", "gave up"),
    "data": ("missing or mislabelled in the City's files",),
}
"""If more than one played a part, the first to go wrong is the cause."""


@dataclass(frozen=True)
class Cause:
    whose: Literal["tool", "AI", "data"]
    what: str
    """One of a few, so they can be counted."""
    note: str = ""
    """What was special about this one."""

    def __post_init__(self) -> None:
        if self.what not in CAUSES.get(self.whose, ()):
            raise ValueError(f"not a cause: {self.whose!r}, {self.what!r}; have {CAUSES}")


def suggest_cause(trajectory: Trajectory, replies: ReplyLog, *, key_numbers: Sequence[Sequence[float]], trap: str | None, crashed: bool) -> Cause:
    """A first guess from the saved replies, for questions and claims alike. A person
    reads every one: this only says where to look. It never says "data".

    ``key_numbers`` holds the numbers behind each fair way of counting. An AI that was
    shown all the numbers of one way had what it needed."""
    if crashed:
        return Cause("tool", "a call failed", "the copy crashed")
    seen: set[float] = set()
    failed = left_out = None
    for call in trajectory.tool_calls:
        reply = replies.find(call.tool, call.args)
        if reply is None:
            continue
        if not reply.ok:
            failed = failed or f"{call.tool.removeprefix('ckan__')}: {' '.join(reply.text.split())[:150]}"
            continue
        seen.update(n for row in rows_shown(reply.text) for value in row.values() if (n := _as_number(value)) is not None)
        left_out = left_out or rows_left_out(reply.text)
    if any(way and all(any(abs(n - key) < 0.005 for n in seen) for key in way) for way in key_numbers):
        return Cause("AI", "had the right numbers and still got it wrong")
    if trap is not None:
        return Cause("AI", "wrong table, dates or counting", f"fell for the trap: {trap}")
    if failed:
        return Cause("tool", "a call failed", failed)
    if left_out:
        return Cause("tool", "rows were left out", f"{left_out:,} in one reply")
    if trajectory.answer is None and trajectory.verdict is None or (trajectory.answer is not None and not trajectory.answer.can_answer):
        return Cause("AI", "gave up")
    return Cause("AI", "wrong table, dates or counting")


def _as_number(text: str) -> float | None:
    return float(text.replace(",", "")) if re.fullmatch(r"-?[\d,]*\d(\.\d+)?", text.strip()) else None


# -- how sure we can be --------------------------------------------------------------------------------


def sign_test(only_first: int, only_second: int) -> float:
    """How often a gap at least this big would come up by luck, when two copies answer the
    same questions and these are the ones only one of them got right. Exact, two-sided."""
    n = only_first + only_second
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(only_first, only_second) + 1)) / 2**n)


def interval(right: int, of: int) -> tuple[float, float]:
    """The 95% range for a share (Wilson)."""
    z = 1.959963984540054
    share, spread = right / of, z * z / of
    middle, half = share + spread / 2, z * math.sqrt(share * (1 - share) / of + spread / (4 * of))
    return max(0.0, (middle - half) / (1 + spread)), min(1.0, (middle + half) / (1 + spread))
