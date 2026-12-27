"""The day's answers: worked out from the City's data, and refused when a query gives
something that can't be an answer."""

from __future__ import annotations

import json
from datetime import date

import pytest

from opencontext_eval.answers import AnswerSheet, BadReading, Worked, number, page, work_out
from opencontext_eval.portal import Portal
from opencontext_eval.questions import Question, Reading
from opencontext_eval.recorder import PortalOutage, PortalReply

TODAY = date(2026, 12, 26)


def city(**results) -> Portal:
    """A City that knows these queries, by name, and refuses all others."""

    def answer(action: str, body: bytes) -> PortalReply:
        sql = json.loads(body)["sql"]
        if sql not in results:
            return PortalReply(409, "application/json", b'{"success": false, "error": {"message": "no such column"}}')
        return PortalReply(200, "application/json", json.dumps({"success": True, "result": {"records": results[sql]}}).encode())

    return Portal(answer)


def ask(form: str = "number", accept: tuple[str, ...] = ("a",), trap: tuple[str, ...] = (), kind: str = "count", **more) -> Question:
    def readings(names):
        return tuple(Reading(reading=f"reading {n}", sql=n) for n in names)

    return Question(**{"id": "q", "kind": kind, "form": form, "topic": "t", "ask": "How many?", "accept": readings(accept), "trap": readings(trap), **more})


def test_numbers_the_city_sends_as_text_become_numbers() -> None:
    assert number("38513") == 38513.0
    assert number("9.0724518804208087") == pytest.approx(9.07245188)
    assert number("0E-8") == 0.0
    assert number(12) == 12.0
    for not_one in ("", "n/a", None, "NaN", "inf", True):
        with pytest.raises(ValueError):
            number(not_one)


def test_a_number_is_the_one_value_of_the_one_row() -> None:
    sheet = work_out([ask()], city(a=[{"count": "38513"}]), TODAY)
    assert sheet.accept == {"q": (Worked("reading a", 38513.0, ()),)}
    assert sheet.trap == {"q": ()}
    assert sheet.day == TODAY


def test_a_change_is_worked_out_from_before_and_after() -> None:
    sheet = work_out([ask("change", kind="change")], city(a=[{"before": "272931", "after": "307791"}]), TODAY)
    [worked] = sheet.accept["q"]
    assert worked.value == pytest.approx(12.77, abs=0.005)
    assert worked.items == (("before", 272931.0), ("after", 307791.0))


def test_a_list_keeps_its_order_and_its_numbers_and_loses_only_loose_spaces() -> None:
    sheet = work_out([ask("ranking", kind="list")], city(a=[{"name": "Dorchester ", "n": "5"}, {"name": "Roxbury", "n": "3"}]), TODAY)
    assert sheet.accept["q"][0].items == (("Dorchester", 5.0), ("Roxbury", 3.0))
    plain = work_out([ask("list", kind="list")], city(a=[{"name": "Dorchester"}, {"name": "Roxbury"}]), TODAY)
    assert plain.accept["q"][0].items == (("Dorchester", None), ("Roxbury", None))


@pytest.mark.parametrize("form, more, rows, why", [
    ("number", {}, [], "no rows"),
    ("number", {}, [{"n": 1}, {"n": 2}], "2 rows"),
    ("number", {}, [{"n": 1, "m": 2}], "n, m"),
    ("number", {}, [{"n": None}], "None"),
    ("number", {}, [{"n": "9.07"}], "whole"),
    ("change", {}, [{"n": 1}], "before"),
    ("change", {}, [{"before": 0, "after": 5}], "zero"),
    ("list", {}, [], "no rows"),
    ("list", {}, [{"neighborhood": "Roxbury"}], "name"),
    ("list", {}, [{"name": "Roxbury"}, {"name": None}], "no name"),
    ("list", {}, [{"name": "Roxbury"}, {"name": "roxbury "}], "twice"),
    ("list", {"with_numbers": True}, [{"name": "Roxbury"}], "n"),
    ("ranking", {}, [{"name": "Roxbury"}, {"name": "Dorchester"}], "n"),
])
def test_a_reading_that_returns_nothing_or_the_wrong_columns_is_an_error(form, more, rows, why) -> None:
    kind = {"number": "count", "change": "change"}.get(form, "list")
    with pytest.raises(BadReading, match=why) as err:
        work_out([ask(form, kind=kind, **more)], city(a=rows), TODAY)
    assert "q" in str(err.value) and "reading a" in str(err.value)


def test_a_query_the_city_refuses_is_named_too() -> None:
    with pytest.raises(BadReading, match="reading b.*no such column"):
        work_out([ask(accept=("a", "b"))], city(a=[{"n": 1}]), TODAY)


def test_every_bad_reading_is_reported_at_once() -> None:
    with pytest.raises(BadReading) as err:
        work_out([ask(id="first"), ask(id="second", accept=("b",))], city(a=[], b=[]), TODAY)
    assert "first" in str(err.value) and "second" in str(err.value)


def test_a_trap_that_would_be_marked_right_is_an_error() -> None:
    with pytest.raises(BadReading, match="trap.*reading t"):
        work_out([ask(trap=("t",))], city(a=[{"n": 1000}], t=[{"n": 1009}]), TODAY)
    assert work_out([ask(trap=("t",))], city(a=[{"n": 1000}], t=[{"n": 1011}]), TODAY).trap["q"][0].value == 1011


def test_a_question_the_data_cannot_answer_has_nothing_to_work_out() -> None:
    sheet = work_out([ask(kind="cannot", accept=())], city(), TODAY)
    assert sheet.accept == {"q": ()}


def test_a_sheet_reads_back_as_it_was_saved_and_has_one_hash(tmp_path) -> None:
    sheet = work_out([ask(accept=("a", "b")), ask("ranking", kind="list", id="r", accept=("l",))],
                     city(a=[{"n": 10}], b=[{"n": "2000"}], l=[{"name": "Café", "n": "5"}, {"name": "Bar", "n": 5}]), TODAY, set_id="test-1")
    sheet.save(tmp_path / "answers.json")
    again = AnswerSheet.load(tmp_path / "answers.json")
    assert again == sheet
    assert again.sha256 == sheet.sha256 and len(sheet.sha256) == 64
    moved = AnswerSheet(day=sheet.day, set_id=sheet.set_id, accept={**sheet.accept, "q": (Worked("reading a", 11.0, ()),)}, trap=sheet.trap)
    assert moved.sha256 != sheet.sha256


def test_an_outage_is_not_a_bad_reading() -> None:
    def down(action, body):
        return PortalReply(503, "text/html", b"<html>Service Unavailable</html>")

    with pytest.raises(PortalOutage, match="503"):
        work_out([ask()], Portal(down), TODAY)


def test_the_page_gives_every_question_with_its_answers_in_plain_words() -> None:
    questions = [ask(id="one", ask="How many permits?", accept=("a",), trap=("t",), note="One row is one permit."),
                 ask(id="average", ask="How many people a day?", accept=("v",)),
                 ask(id="ranked", ask="Which two?", kind="list", form="ranking", accept=("l",)),
                 ask(id="named", ask="Which are they?", kind="list", form="list", accept=("m",)),
                 ask(id="up", ask="By what percent?", kind="change", form="change", accept=("u",)),
                 ask(id="down", ask="And by what percent?", kind="change", form="change", accept=("d",)),
                 ask(id="either", ask="How many playgrounds?", kind="care", accept=("a", "b"), several_fair_answers=True),
                 ask(id="none", ask="How many dogs?", kind="cannot", accept=(), note="Searched for: dog.")]
    data = city(a=[{"n": 38513}], t=[{"n": "99"}], v=[{"n": "17395.721"}], b=[{"n": 133}],
                l=[{"name": "Roxbury", "n": 27440}, {"name": "Dorchester", "n": 12}], m=[{"name": "Ash"}, {"name": "Elm"}],
                u=[{"before": 200, "after": 225.6}], d=[{"before": 1000, "after": 932}])
    text = page(questions, work_out(questions, data, TODAY))
    assert "December 26, 2026" in text
    assert "1. **How many permits?**\n   38,513. One row is one permit.\n   Easy to get wrong: 99 (reading t).\n" in text
    assert "2. **How many people a day?**\n   17,396.\n" in text
    assert "3. **Which two?**\n   Roxbury 27,440; Dorchester 12.\n" in text
    assert "4. **Which are they?**\n   Ash; Elm.\n" in text
    assert "5. **By what percent?**\n   Up 12.8%, from 200 to 226.\n" in text
    assert "6. **And by what percent?**\n   Down 6.8%, from 1,000 to 932.\n" in text
    assert "7. **How many playgrounds?**\n   Any of these: 38,513 (reading a) or 133 (reading b).\n" in text
    assert "8. **How many dogs?**\n   The City's data can't answer this. Searched for: dog.\n" in text
    assert [line for line in text.splitlines() if line.startswith("## ")] == ["## Counts", "## Lists", "## Changes", "## Questions that need care", "## Questions the data can't answer"]
