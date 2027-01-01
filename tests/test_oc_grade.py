"""Right or wrong, decided by code: how close is close enough, which names are the same,
and what a wrong answer most likely comes from."""

from __future__ import annotations

from datetime import date

import pytest

from harness.trace import AnswerItem, SubmittedAnswer, Termination, ToolCall, Trajectory
from opencontext_eval.answers import AnswerSheet, Worked
from opencontext_eval.client import Reply
from opencontext_eval.environment import ReplyLog
from opencontext_eval.grade import Cause, grade, interval, name_key, sign_test, suggest_cause
from opencontext_eval.questions import Question, Reading

HAD_IT = "had the right numbers and still got it wrong"
ANY = (Reading(reading="as asked", sql="SELECT 1"),)


def question(kind: str = "count", form: str = "number", **more) -> Question:
    accept = () if kind == "cannot" else ANY
    return Question(**{"id": "q", "kind": kind, "form": form, "topic": "permits", "ask": "How many?", "accept": accept, **more})


def sheet(*accept: Worked, trap: tuple[Worked, ...] = ()) -> AnswerSheet:
    return AnswerSheet(day=date(2026, 12, 26), set_id="test-1", accept={"q": accept}, trap={"q": trap})


def number(value: float, reading: str = "as asked") -> Worked:
    return Worked(reading, value, ())


def listed(*items: tuple[str, float | None], reading: str = "as asked") -> Worked:
    return Worked(reading, None, items)


def gave(value: float | None = None, items: tuple[tuple[str, float | None], ...] = (), can_answer: bool = True) -> SubmittedAnswer:
    return SubmittedAnswer(can_answer=can_answer, value=value, items=tuple(AnswerItem(name=n, value=v) for n, v in items))


# -- numbers ---------------------------------------------------------------------------


@pytest.mark.parametrize("given, right", [(38513, True), (38513.0, True), (38898, True), (38899, False), (38128, True), (38127, False)])
def test_a_count_is_right_within_one_percent(given, right) -> None:
    assert grade(question(), gave(given), [sheet(number(38513))]).right is right


@pytest.mark.parametrize("given, right", [(99, True), (98, False), (99.4, False)])
def test_a_count_below_100_must_be_exact(given, right) -> None:
    assert grade(question(), gave(given), [sheet(number(99))]).right is right


@pytest.mark.parametrize("given, right", [(12.8, True), (13.7, True), (13.9, False), (-12.8, False)])
def test_a_change_is_right_within_a_point_and_the_right_way(given, right) -> None:
    assert grade(question("change", "change"), gave(given), [sheet(number(12.8))]).right is right


def test_a_small_change_the_wrong_way_is_wrong() -> None:
    graded = grade(question("change", "change"), gave(-0.3), [sheet(number(0.3))])
    assert not graded.right
    assert "direction" in graded.why


def test_a_list_given_for_a_number_is_wrong() -> None:
    graded = grade(question(), gave(items=(("a", 38513),)), [sheet(number(38513))])
    assert not graded.right
    assert "number" in graded.why


# -- names and lists -------------------------------------------------------------------


@pytest.mark.parametrize("one, other", [("  east boston", "East Boston"), ("Arts & Crafts", "arts and crafts"), ("Good intent call, Other ", "good intent call other"),
                                        ("O'Bryant School", "OBryant School"), ("Café", "CAFÉ")])
def test_names_match_despite_case_spaces_punctuation_and_ampersands(one, other) -> None:
    assert name_key(one) == name_key(other)


def test_different_names_stay_different() -> None:
    assert name_key("South Boston") != name_key("South Boston Waterfront")


PETS = listed(("Dogs", 1200), ("Cats", 450), ("Birds", 12))


def test_a_list_must_have_the_same_items_no_more_and_no_fewer() -> None:
    q = question("list", "list")
    assert grade(q, gave(items=(("cats", None), ("birds", None), ("dogs", None))), [sheet(PETS)]).right
    fewer = grade(q, gave(items=(("cats", None), ("dogs", None))), [sheet(PETS)])
    assert not fewer.right and "Birds" in fewer.why
    more = grade(q, gave(items=(("cats", None), ("birds", None), ("dogs", None), ("fish", None))), [sheet(PETS)])
    assert not more.right and "fish" in more.why


def test_an_item_given_twice_is_one_too_many() -> None:
    twice = grade(question("list", "list"), gave(items=(("cats", None), ("Cats", None), ("birds", None), ("dogs", None))), [sheet(PETS)])
    assert not twice.right and "twice" in twice.why


@pytest.mark.parametrize("dogs, right", [(1200, True), (1210, True), (1213, False), (None, False)])
def test_list_numbers_must_be_within_one_percent_when_asked_for(dogs, right) -> None:
    q = question("list", "list", with_numbers=True)
    graded = grade(q, gave(items=(("Dogs", dogs), ("Cats", 450), ("Birds", 12))), [sheet(PETS)])
    assert graded.right is right
    assert right or "Dogs" in graded.why


def test_numbers_nobody_asked_for_are_not_held_against_an_answer() -> None:
    assert grade(question("list", "list"), gave(items=(("Dogs", 1), ("Cats", 2), ("Birds", 3))), [sheet(PETS)]).right


def test_a_name_people_also_use_counts_when_the_question_lists_it() -> None:
    q = question("list", "list", spellings={"Seaport": "South Boston Waterfront"})
    key = sheet(listed(("South Boston Waterfront", 5), ("Roxbury", 4)))
    assert grade(q, gave(items=(("seaport", None), ("Roxbury", None))), [key]).right
    assert not grade(question("list", "list"), gave(items=(("seaport", None), ("Roxbury", None))), [key]).right


@pytest.mark.parametrize("january", ["2023-01 (January)", "January (2023-01)", "2023-01 (Jan)", "Jan (22,501 requests)"])
def test_a_name_may_come_with_a_code_or_a_note_in_brackets(january) -> None:
    """In part A both copies got all twelve months right and called them "2023-01 (January)"."""
    q = question("list", "list", with_numbers=True, spellings={"Jan": "January"})
    key = sheet(listed(("January", 22501), ("February", 19275)))
    assert grade(q, gave(items=((january, 22501), ("February", 19275))), [key]).right
    assert not grade(q, gave(items=((january, 19275), ("February", 22501))), [key]).right


def test_a_name_with_another_in_brackets_is_one_item_and_the_first_one_counts() -> None:
    key = sheet(listed(("Dorchester", 5), ("Roxbury", 4)))
    assert grade(question("list", "ranking"), gave(items=(("Dorchester (Roxbury)", None), ("Roxbury", None))), [key]).right
    alone = grade(question("list", "ranking"), gave(items=(("Dorchester (Roxbury)", None),)), [key])
    assert not alone.right and alone.why == "left out Roxbury"


def test_ties_may_swap_in_a_ranking_and_nothing_else_may() -> None:
    q, key = question("list", "ranking"), sheet(listed(("a", 9), ("b", 5), ("c", 5), ("d", 1)))
    assert grade(q, gave(items=(("a", None), ("b", None), ("c", None), ("d", None))), [key]).right
    assert grade(q, gave(items=(("a", None), ("c", None), ("b", None), ("d", None))), [key]).right
    wrong = grade(q, gave(items=(("b", None), ("a", None), ("c", None), ("d", None))), [key])
    assert not wrong.right and "order" in wrong.why


def test_a_list_in_any_order_is_right_when_no_order_was_asked_for() -> None:
    assert grade(question("list", "list"), gave(items=(("birds", None), ("cats", None), ("dogs", None))), [sheet(PETS)]).right


# -- several readings, two days, and no answer -------------------------------------------


def test_any_fair_reading_is_right_and_a_trap_is_named() -> None:
    q = question("care", several_fair_answers=True)
    key = sheet(number(12416, "by licence and time"), number(11148, "only those that passed or failed"), trap=(number(43964, "rows of the table"),))
    assert grade(q, gave(11150), [key]).reading == "only those that passed or failed"
    trapped = grade(q, gave(43964), [key])
    assert not trapped.right and trapped.reading is None
    assert trapped.trap == "rows of the table"
    assert not grade(q, gave(11800), [key]).right  # between two fair answers is not one of them


def test_either_days_answer_is_accepted() -> None:
    before, after = sheet(number(1000)), sheet(number(1100))
    assert grade(question(), gave(1000), [before, after]).right
    assert grade(question(), gave(1100), [before, after]).right
    assert not grade(question(), gave(1050), [before, after]).right


def test_saying_it_cannot_be_answered_is_right_only_when_the_data_cannot() -> None:
    assert grade(question("cannot"), gave(can_answer=False), [sheet()]).right
    assert not grade(question("cannot"), gave(4200), [sheet()]).right
    refused = grade(question(), gave(can_answer=False), [sheet(number(38513))])
    assert not refused.right and "can't be answered" in refused.why


def test_a_trap_is_named_for_a_question_the_data_cannot_answer_too() -> None:
    assert grade(question("cannot"), gave(4200), [sheet(trap=(number(4200, "dogs in another table"),))]).trap == "dogs in another table"


def test_no_answer_is_wrong() -> None:
    assert grade(question(), None, [sheet(number(1))]).right is False
    assert grade(question("cannot"), None, [sheet()]).right is False


def test_a_question_missing_from_an_answer_sheet_is_an_error_not_a_wrong_answer() -> None:
    with pytest.raises(KeyError, match="another"):
        grade(question(id="another"), gave(1), [sheet(number(1))])


# -- statistics --------------------------------------------------------------------------


def test_the_sign_test_is_exact() -> None:
    assert sign_test(8, 1) == pytest.approx(0.0390625)
    assert sign_test(1, 8) == pytest.approx(0.0390625)
    assert sign_test(5, 5) == 1.0
    assert sign_test(0, 0) == 1.0


def test_the_interval_is_wilsons() -> None:
    assert interval(0, 10) == (0.0, pytest.approx(0.27753, abs=1e-5))
    assert interval(10, 10) == (pytest.approx(0.72247, abs=1e-5), pytest.approx(1.0))
    low, high = interval(30, 51)
    assert (low, high) == (pytest.approx(0.4517, abs=1e-3), pytest.approx(0.7124, abs=1e-3))


# -- the likely cause ----------------------------------------------------------------------


def ran(*calls: ToolCall, answer: SubmittedAnswer | None = None) -> Trajectory:
    return Trajectory(claim_id="q", run_id="r", config_hash="c", tool_calls=calls, answer=answer,
                      termination=Termination.SUBMITTED if answer else Termination.STEP_BUDGET)


def rows(*numbers: str) -> str:
    return "SQL Query Results: %d record(s)\n\n" % len(numbers) + "\n".join(f"Record {i}:\n  n: {n}\n" for i, n in enumerate(numbers, 1))


def replies(tmp_path, **by_sql: Reply) -> ReplyLog:
    log = ReplyLog(tmp_path / "replies.jsonl")
    for sql, reply in by_sql.items():
        log.save("ckan__execute_sql", {"sql": sql}, reply)
    return log


def asked(step: int, sql: str, ok: bool = True) -> ToolCall:
    return ToolCall(step=step, tool="ckan__execute_sql", args={"sql": sql}, ok=ok, error_class=None if ok else "copy_error")


def test_the_suggested_cause_follows_the_replies(tmp_path) -> None:
    log = replies(tmp_path, good=Reply(True, rows("38513")), other=Reply(True, rows("7")), bad=Reply(False, "HTTP 409"))
    wrong = gave(40000)

    def cause(*calls: ToolCall, answer: SubmittedAnswer | None = wrong, numbers=((38513.0,),), trap=None, crashed=False) -> Cause:
        return suggest_cause(ran(*calls, answer=answer), log, key_numbers=numbers, trap=trap, crashed=crashed)

    assert cause(asked(0, "good"), crashed=True) == Cause("tool", "a call failed", "the copy crashed")
    assert cause(asked(0, "bad", ok=False), asked(1, "good")) == Cause("AI", HAD_IT)
    assert cause(asked(0, "other"), trap="rows of the table") == Cause("AI", "wrong table, dates or counting", "fell for the trap: rows of the table")
    assert cause(asked(0, "bad", ok=False), asked(1, "other")).what == "a call failed"
    assert "HTTP 409" in cause(asked(0, "bad", ok=False)).note
    assert cause(asked(0, "other")) == Cause("AI", "wrong table, dates or counting")


def test_a_change_was_in_the_replies_only_if_both_its_numbers_were(tmp_path) -> None:
    log = replies(tmp_path, one=Reply(True, rows("272931")), two=Reply(True, rows("307,791")))
    both = [(272931.0, 307791.0)]
    assert suggest_cause(ran(asked(0, "one"), asked(1, "two"), answer=gave(5)), log, key_numbers=both, trap=None, crashed=False).what == HAD_IT
    assert suggest_cause(ran(asked(0, "one"), answer=gave(5)), log, key_numbers=both, trap=None, crashed=False).what != HAD_IT


def test_seeing_the_numbers_of_one_fair_way_is_enough(tmp_path) -> None:
    log = replies(tmp_path, one=Reply(True, rows("1389", "1326")))
    ways = [(1394.0, 1327.0), (1389.0, 1326.0)]
    assert suggest_cause(ran(asked(0, "one"), answer=gave(5)), log, key_numbers=ways, trap=None, crashed=False).what == HAD_IT
    mixed = [(1394.0, 1326.0), (1389.0, 1327.0)]  # each way half seen
    assert suggest_cause(ran(asked(0, "one"), answer=gave(5)), log, key_numbers=mixed, trap=None, crashed=False).what != HAD_IT
    assert suggest_cause(ran(asked(0, "one"), answer=gave(5)), log, key_numbers=[()], trap=None, crashed=False).what != HAD_IT


def test_a_number_in_passing_is_not_a_number_in_a_row(tmp_path) -> None:
    log = replies(tmp_path, one=Reply(True, "SQL Query Results: 12 record(s)\n\nRecord 12:\n  street: Main\n"))
    assert suggest_cause(ran(asked(0, "one"), answer=gave(5)), log, key_numbers=[(12.0,)], trap=None, crashed=False).what != HAD_IT


def test_rows_left_out_with_no_answer_in_sight_point_at_the_tool(tmp_path) -> None:
    log = replies(tmp_path, cut=Reply(True, rows("1", "2") + "\n... and 11 more record(s)"))
    cause = suggest_cause(ran(asked(0, "cut"), answer=gave(5)), log, key_numbers=[(38513.0,)], trap=None, crashed=False)
    assert (cause.whose, cause.what) == ("tool", "rows were left out") and "11" in cause.note


def test_giving_up_is_the_ais_doing_when_nothing_failed(tmp_path) -> None:
    log = replies(tmp_path, other=Reply(True, rows("7")))
    no_answer = suggest_cause(ran(asked(0, "other")), log, key_numbers=[(38513.0,)], trap=None, crashed=False)
    said_no = suggest_cause(ran(asked(0, "other"), answer=gave(can_answer=False)), log, key_numbers=[(38513.0,)], trap=None, crashed=False)
    assert no_answer == said_no == Cause("AI", "gave up")


@pytest.mark.parametrize("whose, what", [("tool", "gave up"), ("AI", "a call failed"), ("nobody", "gave up"), ("AI", "")])
def test_a_cause_is_one_of_a_few(whose, what) -> None:
    """So that they can be counted. What was special about one goes in its note."""
    assert Cause("data", "missing or mislabelled in the City's files").note == ""
    with pytest.raises(ValueError, match="cause"):
        Cause(whose, what)
