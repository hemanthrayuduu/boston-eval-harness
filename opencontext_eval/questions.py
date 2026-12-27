"""Questions a resident might ask, and the rules for writing them.

They live in TOML: ``practice.toml`` (8, for setting up; they never count) and
``questions.toml`` (the 60). Each carries every fair way to work out its answer, as SQL
for the City's own site, and any wrong way that is easy to fall for. The answers
themselves are worked out on the day (``answers``).
"""

from __future__ import annotations

import hashlib
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

if TYPE_CHECKING:
    from opencontext_eval.answers import AnswerSheet

__all__ = ["PRACTICE", "QUESTIONS", "Question", "Reading", "broken_rules", "load_questions", "set_id"]

PRACTICE = Path(__file__).parent / "practice.toml"
QUESTIONS = Path(__file__).parent / "questions.toml"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Reading(_Frozen):
    """One way of working out the answer."""

    reading: str
    """What it counts, in plain words."""
    sql: str
    """What it gives back. A number: one row, one column. A change: one row, ``before``
    and ``after``. A list or a ranking: rows of ``name`` and, if numbers matter, ``n``."""


class Question(_Frozen):
    id: str
    kind: Literal["count", "list", "change", "care", "cannot"]
    form: Literal["number", "change", "list", "ranking"]
    """What the answer looks like."""
    topic: str
    ask: str
    """The question itself: all the AI is given."""
    several_fair_answers: bool = False
    accept: tuple[Reading, ...] = ()
    trap: tuple[Reading, ...] = ()
    with_numbers: bool = False
    """For a list: whether the question asks for each item's number."""
    spellings: Mapping[str, str] = Field(default_factory=dict)
    """Other names people use for an item: what they say -> what the data says."""
    note: str = ""
    """Why this answer, and what the City's own pages say. For a question the data can't
    answer: what was searched."""


def load_questions(path: str | Path) -> tuple[Question, ...]:
    made = []
    for given in tomllib.loads(Path(path).read_text(encoding="utf-8")).get("question", []):
        try:
            made.append(Question.model_validate(given))
        except ValidationError as err:
            why = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in err.errors())
            raise ValueError(f"{given.get('id', 'a question with no id')}: {why}") from err
    return tuple(made)


def set_id(path: str | Path) -> str:
    """A name for exactly this set of questions: it changes if a letter does."""
    path = Path(path)
    return f"{path.stem}-{hashlib.sha256(path.read_bytes()).hexdigest()[:12]}"


# -- the rules (design, section 9.1) ----------------------------------------------------------

_HOW_MANY = {"count": 15, "list": 12, "change": 12, "care": 12, "cannot": 9}
_FORMS = {"count": {"number"}, "list": {"list", "ranking"}, "change": {"change"}}
_DEPENDS_ON_THE_DAY = ("this year", "last year", "this month", "last month", "this week", "last week", "today", "yesterday", "currently", "right now",
                       "so far", "to date", "recently", "latest", "most recent")
_MOST_ON_ONE_TOPIC, _FEWEST_TOPICS, _SHORT_LIST = 8, 12, 10


def broken_rules(questions: Sequence[Question], sheet: AnswerSheet | None = None) -> list[str]:
    """Every rule the set of 60 breaks, in words. With the day's answers it also checks
    how long the lists are."""
    broken = []
    kinds = Counter(q.kind for q in questions)
    broken += [f"{kinds[kind]} {kind} questions: there should be {n}" for kind, n in _HOW_MANY.items() if kinds[kind] != n]

    topics = Counter(q.topic for q in questions)
    broken += [f"{n} on {topic}: {_MOST_ON_ONE_TOPIC} is the most" for topic, n in topics.items() if n > _MOST_ON_ONE_TOPIC]
    if len(topics) < _FEWEST_TOPICS:
        broken.append(f"{len(topics)} topics: there should be at least {_FEWEST_TOPICS}")

    broken += [f"{name}: used twice" for name, n in Counter(q.id for q in questions).items() if n > 1]
    asked: dict[str, str] = {}
    for q in questions:
        if q.ask in asked:
            broken.append(f"{asked[q.ask]} and {q.id} ask the same thing")
        asked.setdefault(q.ask, q.id)
        broken += [f"{q.id}: {why}" for why in _wrong_with(q)]

    care = [q for q in questions if q.kind == "care"]
    several = sum(q.several_fair_answers for q in care)
    if care and abs(several - len(care) / 2) > 1:
        broken.append(f"{several} of {len(care)} care questions have several fair answers: it should be about half")

    if sheet is not None:
        lengths = {q.id: len(sheet.accept[q.id][0].items) for q in questions if q.kind == "list"}
        long = [name for name, n in lengths.items() if n > _SHORT_LIST]
        if len(long) > len(lengths) / 2:
            broken.append(f"{len(long)} of {len(lengths)} lists have more than {_SHORT_LIST} items: at least half should be shorter ({', '.join(long)})")
    return broken


def _wrong_with(q: Question) -> list[str]:
    wrong = [f'says "{words}", so its answer depends on the day' for words in _DEPENDS_ON_THE_DAY if words in q.ask.casefold()]
    if q.form not in _FORMS.get(q.kind, {q.form}):
        wrong.append(f"a {q.kind} question can't have the form {q.form}")
    if q.form == "change" and "percent" not in q.ask:
        wrong.append("asks for a change, so it must ask for a percent")
    if q.kind == "cannot":
        if q.accept:
            wrong.append("a cannot question has no answer to accept")
        if not q.note:
            wrong.append("doesn't note what was searched before saying the data can't answer it")
    elif not q.accept:
        wrong.append("has no answer to accept")
    if q.several_fair_answers and len(q.accept) < 2:
        wrong.append(f"says it has several fair answers, and gives {len(q.accept)}")
    return wrong
