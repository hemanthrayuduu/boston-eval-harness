"""The question files: what one may hold, and the rules the 60 must follow."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from opencontext_eval.answers import AnswerSheet, Worked
from opencontext_eval.questions import PRACTICE, QUESTIONS, Question, Reading, broken_rules, load_questions, set_id

ONE = (Reading(reading="as asked", sql="SELECT 1"),)
TWO = (*ONE, Reading(reading="another way", sql="SELECT 2"))


def sixty() -> list[Question]:
    """A set that keeps every rule."""
    made = []
    plan = [("count", "number")] * 15 + [("list", "list")] * 8 + [("list", "ranking")] * 4 + [("change", "change")] * 12 + [("care", "number")] * 12 + [("cannot", "number")] * 9
    for i, (kind, form) in enumerate(plan):
        several = kind == "care" and i % 2 == 0
        made.append(Question(
            id=f"q{i}", kind=kind, form=form, topic=f"topic {i % 12}", several_fair_answers=several,
            ask=f"By what percent did number {i} change from 2022 to 2023?" if form == "change" else f"How many of number {i} were there in 2023?",
            accept=() if kind == "cannot" else TWO if several else ONE, note="searched for it" if kind == "cannot" else ""))
    return made


def test_a_set_that_keeps_every_rule_has_nothing_broken() -> None:
    assert broken_rules(sixty()) == []


def changed(index: int, **values) -> list[Question]:
    made = sixty()
    made[index] = made[index].model_copy(update=values)
    return made


@pytest.mark.parametrize("questions, named", [
    ([*sixty(), sixty()[0].model_copy(update={"id": "extra", "ask": "How many more in 2023?"})], "16 count"),
    ([q.model_copy(update={"topic": "topic 0"}) if q.id in ("q1", "q2", "q3", "q4") else q for q in sixty()], "9 on topic 0"),
    ([q.model_copy(update={"topic": f"topic {int(q.id[1:]) % 11}"}) for q in sixty()], "11 topics"),
    (changed(3, ask="How many permits were issued this year?"), "q3.*this year"),
    (changed(3, ask="How many permits are there currently?"), "q3.*currently"),
    (changed(3, id="q4"), "q4.*twice"),
    (changed(3, ask=sixty()[4].ask), "q3.*q4|q4.*q3"),
    (changed(3, accept=()), "q3.*no answer"),
    (changed(3, form="list"), "q3.*count"),
    (changed(3, several_fair_answers=True), "q3.*several"),
    (changed(30, ask="How did number 30 change from 2022 to 2023?"), "q30.*percent"),
    (changed(55, accept=ONE), "q55.*cannot"),
    (changed(55, note=""), "q55.*searched"),
    ([q.model_copy(update={"several_fair_answers": False}) if q.kind == "care" else q for q in sixty()], "0 of 12"),
])
def test_broken_rules_are_named(questions, named) -> None:
    broken = "\n".join(broken_rules(questions))
    assert broken, "nothing was reported"
    import re

    assert re.search(named, broken), broken


def lists_of(length: int, how_many: int) -> AnswerSheet:
    """A sheet where this many of the 12 lists have this many items, and the rest have 3."""
    accept = {}
    lists = [q.id for q in sixty() if q.kind == "list"]
    for q in sixty():
        size = length if q.id in lists[:how_many] else 3
        accept[q.id] = (Worked("as asked", None, tuple((str(i), 1.0) for i in range(size))),) if q.kind == "list" else ()
    return AnswerSheet(day=date(2026, 12, 26), set_id="x", accept=accept, trap={})


def test_at_least_half_the_lists_must_be_short() -> None:
    assert broken_rules(sixty(), lists_of(11, 6)) == []
    assert "10 items" in "\n".join(broken_rules(sixty(), lists_of(11, 7)))


# -- the files -----------------------------------------------------------------------------


def test_a_question_reads_from_toml_and_a_typo_is_refused(tmp_path) -> None:
    text = '''
[[question]]
id = "pets"
kind = "care"
form = "list"
topic = "pets"
ask = "Which pets?"
several_fair_answers = true
accept = [{ reading = "one", sql = "SELECT 1" }, { reading = "two", sql = "SELECT 2" }]
with_numbers = true
spellings = { Kitties = "Cats" }
'''
    (tmp_path / "q.toml").write_text(text)
    [question] = load_questions(tmp_path / "q.toml")
    assert question.accept[1] == Reading(reading="two", sql="SELECT 2")
    assert question.spellings == {"Kitties": "Cats"}
    (tmp_path / "q.toml").write_text(text.replace("several_fair_answers", "several_fair_anwsers"))
    with pytest.raises(ValueError, match="pets.*several_fair_anwsers"):
        load_questions(tmp_path / "q.toml")


def test_a_set_is_named_after_its_file_and_changes_with_it(tmp_path) -> None:
    (tmp_path / "questions.toml").write_text("a = 1\n")
    first = set_id(tmp_path / "questions.toml")
    assert first.startswith("questions-") and len(first) == len("questions-") + 12
    (tmp_path / "questions.toml").write_text("a = 2\n")
    assert set_id(tmp_path / "questions.toml") != first


def test_the_practice_file_loads_and_covers_every_kind() -> None:
    practice = load_questions(PRACTICE)
    assert Counter(q.kind for q in practice) == {"count": 2, "list": 2, "change": 1, "care": 2, "cannot": 1}
    assert {q.form for q in practice if q.kind == "list"} == {"list", "ranking"}
    assert sorted(q.several_fair_answers for q in practice if q.kind == "care") == [False, True]
    assert len({q.id for q in practice}) == 8
    assert {q.kind for q in practice[:5]} == {"count", "list", "change", "care", "cannot"}, "the trial uses the first five"


def test_the_60_questions_break_no_rule() -> None:
    assert broken_rules(load_questions(QUESTIONS)) == []


def test_the_page_people_read_has_exactly_the_questions_that_are_asked() -> None:
    page = Path("experiments/opencontext/QUESTIONS.md").read_text(encoding="utf-8")
    assert re.findall(r"^\d+\. \*\*(.+)\*\*$", page, re.M) == [q.ask for q in load_questions(QUESTIONS)]
