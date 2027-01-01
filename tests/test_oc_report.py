"""Collecting the results, and the report's tables. Small made-up runs; no network."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path
from shutil import rmtree

import pytest

from harness.budget import SpendLedger
from harness.trace import AnswerItem, LLMCall, SubmittedAnswer, SubmittedVerdict, Termination, ToolCall, Trajectory
from opencontext_eval import report as oc_report
from opencontext_eval.answers import AnswerSheet, Worked
from opencontext_eval.client import Reply
from opencontext_eval.environment import ReplyLog
from opencontext_eval.grade import GRADER_VERSION
from opencontext_eval.questions import set_id
from opencontext_eval.report import REPORT, RESULTS, Places, collect, fill, main, score, suggestions, tables, why_failed
from opencontext_eval.run import NotReady

FAILED = "copy_error"
SECRET = "Jane Roe, owner of 12 Main Street"
LABELS = {"c1": "supported", "c2": "contradicted", "c3": "supported"}
FOUR = """
[[question]]
id = "permits"
kind = "count"
form = "number"
topic = "permits"
ask = "How many permits?"
accept = [{ reading = "by issue date", sql = "SELECT 1" }]
trap = [{ reading = "by expiry date", sql = "SELECT 2" }]

[[question]]
id = "trees"
kind = "list"
form = "ranking"
topic = "trees"
ask = "Which two trees?"
accept = [{ reading = "by name", sql = "SELECT 3" }]

[[question]]
id = "parks"
kind = "care"
form = "number"
topic = "parks"
ask = "How many playgrounds?"
several_fair_answers = true
accept = [{ reading = "playgrounds", sql = "SELECT 4" }, { reading = "parks with one", sql = "SELECT 5" }]

[[question]]
id = "dogs"
kind = "cannot"
form = "number"
topic = "dogs"
ask = "How many dogs?"
note = "Searched for: dog."
"""


def verdict(claim: str, said: str | None, *calls: ToolCall, cost: float = 0.004, value: float | None = -3.2) -> Trajectory:
    asked = tuple(LLMCall(step=s, model="m", prompt_hash="h", cost_usd=cost / 2) for s in range(2))
    return Trajectory(claim_id=claim, run_id="r", config_hash="c", tool_calls=calls, llm_calls=asked,
                      verdict=SubmittedVerdict(verdict=said, computed_value=value, reasoning=SECRET) if said else None,
                      termination=Termination.SUBMITTED if said else Termination.STEP_BUDGET)


def answer(question: str, value: float | None = None, *calls: ToolCall, names: tuple[str, ...] = (), can: bool = True, several: bool = False, ends: bool = True,
           cost: float = 0.002) -> Trajectory:
    given = SubmittedAnswer(can_answer=can, value=value, items=tuple(AnswerItem(name=n) for n in names), several_fair_answers=several, answer="In short: that many.")
    return Trajectory(claim_id=question, run_id="r", config_hash="c", tool_calls=calls, llm_calls=(LLMCall(step=0, model="m", prompt_hash="h", cost_usd=cost),),
                      answer=given if ends else None, termination=Termination.SUBMITTED if ends else Termination.STEP_BUDGET)


def asked(sql: str, ok: bool = True) -> ToolCall:
    return ToolCall(step=0, tool="ckan__execute_sql", args={"sql": sql}, ok=ok, error_class=None if ok else FAILED, result_summary=SECRET)


@pytest.fixture
def places(tmp_path) -> Places:
    """Both parts, finished. Part B: the City's copy got c2 wrong, the active copy c3.
    Part A: the City's copy got dogs wrong, the active copy permits and trees."""
    here = Places(parts=tmp_path / "parts", key=tmp_path / "claims-key.json", december=tmp_path / "december", causes=tmp_path / "causes.toml",
                  questions=tmp_path / "questions.toml", ledger=tmp_path / "ledger.sqlite", models=tmp_path / "models")
    here.key.write_text(json.dumps({"day": "2026-12-26", "corpus": "0.2.0", "labels": LABELS, "left_out": {"c9": "was supported, is now contradicted"},
                                    "curves_sha256": "x"}))
    put(here, "claims", "city-claims", verdict("c1", "supported"), verdict("c2", "supported", asked("cut")), verdict("c3", "supported"),
        replies={"cut": Reply(True, f"SQL Query Results: 13 record(s)\n\nRecord 1:\n  owner: {SECRET}\n  n: 7\n\n... and 12 more record(s)")})
    put(here, "claims", "active-claims", verdict("c1", "supported"), verdict("c2", "contradicted"), verdict("c3", "unverifiable", asked("bad", ok=False)),
        replies={"bad": Reply(False, "HTTP 409")})
    for name, said in (("haiku-single-shot-dev", "unverifiable"), ("haiku-react-dev", "supported")):
        put(replace(here, parts=here.december), "", name, *(verdict(c, said) for c in (*LABELS, "c9", "c10")))
    here.questions.write_text(FOUR)
    sheet(here, "before")
    sheet(here, "after", playgrounds=150)
    ask(here, "alone", *(answer(q, can=False) for q in ("permits", "trees", "parks", "dogs")))
    ask(here, "city", answer("permits", 1000), answer("trees", names=("Elm", "Ash")), answer("parks", 150, several=True), answer("dogs", 9))
    ask(here, "active", answer("permits", 1500, asked("late"), several=True), answer("trees", ends=False), answer("parks", 133), answer("dogs", can=False),
        replies={"late": Reply(True, f"SQL Query Results: 1 record(s)\n\nRecord 1:\n  owner: {SECRET}\n  n: 1000")})
    ledger = SpendLedger(here.ledger, cap_usd=10)
    for label, usd in (("opencontext/trial/city-claims/1", 0.05), ("opencontext/claims/city-claims/2", 0.3), ("opencontext/claims/active-claims/3", 0.4),
                       ("opencontext/questions/alone-questions/4", 0.02), ("haiku-react-dev/5", 6.0)):
        ledger.settle(ledger.reserve(usd, model="m", run=label), usd)
    ledger.close()
    settle(here)
    curves = here.parts / "claims" / "day" / "specs" / "curves.jsonl"
    curves.parent.mkdir(parents=True)
    curves.write_text("".join(json.dumps({"claim_id": c, "outcomes": [{"counts": {"current": 90.0, "prior": 100.0}}, {"counts": None}]}) + "\n" for c in LABELS))
    return here


def put(places: Places, part: str, name: str, *ended: Trajectory, replies=None, attempts=(), run_id: str = "abc", **identity) -> None:
    folder = places.parts / part / name / run_id
    folder.mkdir(parents=True, exist_ok=True)
    about = {"replicate_index": 0, "git_sha": "g1", "git_dirty": False, "data_day": "2026-12-26", "config": {"purpose": "publish"}, **identity}
    (folder / "run.json").write_text(json.dumps({"run_id": run_id, "identity": about}))
    (folder / "trajectories.jsonl").write_text("".join(t.model_dump_json() + "\n" for t in ended))
    if attempts:
        (folder / "attempts.jsonl").write_text("".join(json.dumps({"claim_id": c, "error_class": e}) + "\n" for c, e in attempts))
    log = ReplyLog(folder / "replies.jsonl")
    for sql, reply in (replies or {}).items():
        log.save("ckan__execute_sql", {"sql": sql}, reply)


B = (("city", "c2", "tool", "rows were left out"), ("active", "c3", "tool", "a call failed"))
A = (("city", "dogs", "AI", "wrong table, dates or counting"), ("active", "permits", "AI", "had the right numbers and still got it wrong"), ("active", "trees", "AI", "gave up"))


def settle(places: Places, *claims: tuple[str, str, str, str], questions: tuple[tuple[str, str, str, str], ...] = A) -> None:
    places.causes.write_text("".join(
        f'[[cause]]\npart = "{part}"\nsetup = "{setup}"\nitem = "{item}"\nwhose = "{whose}"\nwhat = "{what}"\nnote = "why"\n\n'
        for part, causes in (("claims", claims or B), ("questions", questions)) for setup, item, whose, what in causes))


def sheet(places: Places, when: str, permits: float = 1000, playgrounds: float = 141) -> AnswerSheet:
    made = AnswerSheet(date(2026, 12, 26 if when == "before" else 27), set_id(places.questions), {
        "permits": (Worked("by issue date", permits, ()),), "trees": (Worked("by name", None, (("Elm", 5.0), ("Ash", 3.0))),),
        "parks": (Worked("playgrounds", playgrounds, ()), Worked("parks with one", 133, ())), "dogs": ()},
        {"permits": (Worked("by expiry date", 1500, ()),), "trees": (), "parks": (), "dogs": ()})
    made.save(places.parts / "questions" / f"answers-{when}.json")
    return made


def ask(places: Places, setup: str, *ended: Trajectory, **more) -> None:
    before = AnswerSheet.load(places.parts / "questions" / "answers-before.json")
    put(places, "questions", f"{setup}-questions", *ended, **{"corpus_version": set_id(places.questions), "snapshot_sha256": before.sha256, **more})


def rows(results: dict, setup: str, part: str = "claims") -> dict[str, dict]:
    return {row["item"]: row for row in results[part]["rows"] if row["setup"] == setup}


def lines(table: str) -> list[list[str]]:
    """A table's rows, cell by cell, without its head."""
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in table.splitlines()[2:] if line.startswith("|")]


# -- other AIs --------------------------------------------------------------------------


def another(places: Places, *setups: str) -> None:
    """A free model that was asked the same questions, on a day of its own."""
    there = replace(places, parts=places.models / "maker_thinker-9")
    for when in ("before", "after"):
        sheet(there, when)
    unable = {q: answer(q, can=False) for q in ("permits", "trees", "parks", "dogs")}
    said = {"alone": unable, "city": unable | {"permits": answer("permits", 1000), "trees": answer("trees", names=("Elm",))},
            "active": unable | {"permits": answer("permits", 1000), "trees": answer("trees", names=("Elm", "Ash")), "parks": answer("parks", 141, several=True)}}
    for setup in setups:
        ask(there, setup, *said[setup].values(), data_day="2026-12-30", config={"purpose": "publish", "model": "maker/thinker-9:free", "model_digest": "maker/thinker-9-20261015"})


def test_another_ai_is_graded_the_same_way_and_changes_nothing_else(places, monkeypatch) -> None:
    before = collect(places)
    assert before["others"] == [] and "others" not in tables(before)
    another(places, "alone", "city", "active")
    (places.models / "maker_tiny" / "trial").mkdir(parents=True)  # only practised: no part of this
    after = collect(places)
    [thinker] = after.pop("others")
    assert before.pop("others") == [] and after == before
    assert (thinker["model"], thinker["version"], thinker["day"]) == ("maker/thinker-9:free", "maker/thinker-9-20261015", "2026-12-30")
    monkeypatch.setattr(oc_report, "NAMELESS", {"trees"})
    claude, other = lines(tables({**after, "others": [thinker]})["others"])
    assert claude == ["Claude Haiku 5.5", "0 of 3", "3 of 3", "1 of 3", "1 of 1", "0 of 1", "1, 0 and 1 of 1"]
    assert other == ["maker/thinker-9", "0 of 3", "1 of 3", "3 of 3", "0 of 1", "1 of 1", "1, 1 and 1 of 1"]


def test_another_ai_that_has_not_finished_is_named_not_dropped(places) -> None:
    another(places, "alone", "city")
    with pytest.raises(NotReady, match="maker_thinker-9: active-questions"):
        collect(places)


def test_an_ai_that_is_still_running_is_left_out_only_by_name_and_the_results_say_so(places) -> None:
    another(places, "alone", "city")
    results = collect(replace(places, unfinished=("maker/thinker-9:free",)))
    assert results["others"] == [] and results["unfinished"] == ["maker/thinker-9:free"]


def test_another_ais_moved_answers_are_kept_with_its_run(places) -> None:
    another(places, "alone", "city", "active")
    assert collect(places)["others"][0]["moved"] == []
    sheet(replace(places, parts=places.models / "maker_thinker-9"), "after", permits=1003)
    assert collect(places)["others"][0]["moved"] == [{"item": "permits", "reading": "by issue date", "before": "1,000", "after": "1,003"}]


def test_another_ais_score_is_read_from_its_own_folder(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr("opencontext_eval.run.MODELS", tmp_path)
    assert oc_report.main(["score", "--model", "maker/thinker-9:free"]) == 1 and "answers-before.json is missing" in capsys.readouterr().err


# -- part B ---------------------------------------------------------------------------


def test_a_claim_is_right_when_the_verdict_is_the_days_answer(places) -> None:
    results = collect(places)
    assert {i: r["right"] for i, r in rows(results, "city").items()} == {"c1": True, "c2": False, "c3": True}
    assert {i: r["right"] for i, r in rows(results, "active").items()} == {"c1": True, "c2": True, "c3": False}
    assert rows(results, "city")["c2"] == {"setup": "city", "item": "c2", "right": False, "said": "supported", "answer": "contradicted", "value": -3.2,
                                           "steps": 2, "calls": 1, "failed": 0, "failed_by": {}, "cost_usd": 0.004, "cause": {"whose": "tool", "what": "rows were left out", "note": "why"}}
    assert (results["claims"]["day"], results["claims"]["left_out"]) == ("2026-12-26", {"c9": "was supported, is now contradicted"})


def test_decembers_runs_are_scored_on_the_same_claims(places) -> None:
    results = collect(places)
    assert {i: r["right"] for i, r in rows(results, "december, on its own").items()} == {"c1": False, "c2": False, "c3": False}
    assert {i: r["right"] for i, r in rows(results, "december, our tools").items()} == {"c1": True, "c2": False, "c3": True}  # c9 and c10 are not in the 81


def test_never_ending_on_a_verdict_is_wrong(places) -> None:
    put(places, "claims", "city-claims", verdict("c1", None), verdict("c2", "contradicted"), verdict("c3", "supported"))
    settle(places, ("city", "c1", "AI", "gave up"), ("active", "c3", "tool", "a call failed"))
    row = rows(collect(places), "city")["c1"]
    assert not row["right"] and row["said"] is None


def test_a_part_that_is_not_finished_is_named_not_scored(places) -> None:
    put(places, "claims", "active-claims", verdict("c1", "supported"), verdict("c3", "supported"), attempts=[("c2", "infra:timeout")] * 3)
    with pytest.raises(NotReady, match=r"active-claims.*c2"):
        collect(places)


def test_a_claim_that_crashed_the_copy_three_times_is_the_tools_failure(places) -> None:
    crash = [("c2", "harness:CopyCrashed"), ("c2", "harness:PortalDown"), ("c2", "harness:CopyCrashed"), ("c2", "harness:CopyCrashed")]
    put(places, "claims", "active-claims", verdict("c1", "supported"), verdict("c3", "supported"), attempts=crash)
    settle(places, ("city", "c2", "tool", "rows were left out"))
    row = rows(collect(places), "active")["c2"]
    assert (row["right"], row["said"], row["steps"]) == (False, None, 0)
    assert row["cause"] == {"whose": "tool", "what": "a call failed", "note": "the copy crashed, three times"}


def test_every_wrong_answer_needs_a_cause(places) -> None:
    settle(places, ("city", "c2", "tool", "rows were left out"))
    with pytest.raises(NotReady, match="active c3"):
        collect(places)


def test_a_cause_for_an_answer_that_was_right_is_a_mistake(places) -> None:
    settle(places, ("city", "c2", "tool", "rows were left out"), ("active", "c3", "tool", "a call failed"), ("city", "c1", "AI", "gave up"))
    with pytest.raises(NotReady, match="city c1"):
        collect(places)


def test_a_trial_or_an_uncommitted_run_never_counts(places) -> None:
    put(places, "claims", "city-claims", *(verdict(c, "supported") for c in LABELS), config={"purpose": "shakedown"})
    with pytest.raises(NotReady, match="city-claims"):
        collect(places)
    put(places, "claims", "city-claims", *(verdict(c, "supported") for c in LABELS), git_dirty=True)
    with pytest.raises(NotReady, match="city-claims"):
        collect(places)


def test_no_reply_text_reaches_the_results_file(places) -> None:
    assert SECRET not in json.dumps(collect(places))


# -- part A ---------------------------------------------------------------------------


def test_a_question_is_graded_against_the_answers_of_both_days(places) -> None:
    results = collect(places)["questions"]
    assert {(r["setup"], r["item"]) for r in results["rows"] if r["right"]} == {
        ("alone", "dogs"), ("city", "permits"), ("city", "trees"), ("city", "parks"), ("active", "parks"), ("active", "dogs")}
    assert (results["day"], results["again"]) == ("2026-12-26", "2026-12-27")
    assert results["moved"] == [{"item": "parks", "reading": "playgrounds", "before": "141", "after": "150"}]


def test_what_the_ai_handed_in_is_kept_with_the_grade(places) -> None:
    row = rows(collect(places), "active", "questions")["permits"]
    assert row == {
        "setup": "active", "item": "permits", "kind": "count", "several": False, "right": False, "why": "gave 1,500, and it is 1,000", "reading": None,
        "trap": "by expiry date", "steps": 1, "calls": 1, "failed": 0, "failed_by": {}, "cost_usd": 0.002,
        "said": {"can_answer": True, "value": 1500.0, "items": [], "several_fair_answers": True, "answer": "In short: that many.", "source": ""},
        "cause": {"whose": "AI", "what": "had the right numbers and still got it wrong", "note": "why"}}
    assert rows(collect(places), "active", "questions")["trees"]["said"] is None
    assert collect(places)["questions"]["grader"] == GRADER_VERSION


def test_the_days_right_answers_are_kept_next_to_what_was_said(places) -> None:
    answers = collect(places)["questions"]["answers"]
    assert answers["permits"] == [{"reading": "by issue date", "answer": "1,000"}] and answers["dogs"] == []
    assert answers["trees"] == [{"reading": "by name", "answer": "2 items: Elm 5; Ash 3"}] and len(answers["parks"]) == 2


def test_the_questions_can_be_scored_by_themselves(places) -> None:
    """For someone who runs only part A: no claims, no causes, and no second look at the answers."""
    rmtree(places.parts / "claims")
    places.causes.unlink()
    (places.parts / "questions" / "answers-after.json").unlink()
    said = score(places)
    assert lines(said)[:3] == [["AI on its own", "0 of 3 (0%)", "0% to 56%", "0", "3", "1 of 1"], ["**AI with the City's copy**", "2 of 3 (67%)", "21% to 94%", "1", "0", "0 of 1"],
                               ["**AI with the active copy**", "1 of 3 (33%)", "6% to 79%", "1", "1", "1 of 1"]]
    assert "active, trees: " in said and "city, parks: gave 150" in said and "alone, " not in said


def test_a_question_left_without_an_answer_stops_everything(places) -> None:
    ask(places, "city", answer("permits", 1000), answer("trees", names=("Elm", "Ash")), answer("dogs", 9))
    with pytest.raises(NotReady, match=r"city-questions.*parks"):
        collect(places)


def test_the_questions_must_be_the_ones_that_were_asked(places) -> None:
    places.questions.write_text(FOUR.replace("How many permits?", "How many permits in 2023?"))
    with pytest.raises(NotReady, match="changed"):
        collect(places)


def test_the_answers_must_be_worked_out_again_after_the_last_run(places) -> None:
    (places.parts / "questions" / "answers-after.json").unlink()
    with pytest.raises(NotReady, match="answers-after.json"):
        collect(places)


def test_every_wrong_answer_to_a_question_needs_a_cause_unless_there_was_no_tool(places) -> None:
    settle(places, questions=A[:2])
    with pytest.raises(NotReady, match="active trees"):
        collect(places)  # the AI on its own got three wrong, and none of them is asked for


def test_a_second_pass_is_kept_apart(places) -> None:
    assert collect(places)["questions"]["second"] is None
    again = {"replicate_index": 1, "run_id": "xyz"}
    ask(places, "alone", *(answer(q, can=False) for q in ("permits", "trees", "parks", "dogs")), **again)
    ask(places, "city", answer("permits", 7), answer("trees", names=("Elm", "Ash")), answer("parks", 141), answer("dogs", can=False), **again)
    with pytest.raises(NotReady, match="active-questions"):
        collect(places)  # begun, and not finished
    ask(places, "active", answer("permits", 1000), answer("trees", names=("Elm", "Ash")), answer("parks", 133), answer("dogs", can=False), **again)
    results = collect(places)
    assert rows(results, "city", "questions")["permits"]["right"]  # the first pass stays the headline
    assert {(r["setup"], r["item"]) for r in results["questions"]["second"] if not r["right"] and r["setup"] != "alone"} == {("city", "permits")}
    wrong = next(r for r in results["questions"]["second"] if (r["setup"], r["item"]) == ("city", "permits"))
    assert wrong["said"]["value"] == 7 and "7" in wrong["why"]  # what it said is kept too: a right answer can be luck
    assert lines(tables(results)["again"]) == [["AI on its own", "0", "0", "3 of 3"], ["**AI with the City's copy**", "3", "2", "2 of 3"], ["**AI with the active copy**", "1", "3", "1 of 3"]]


# -- causes still to settle ------------------------------------------------------------


def test_only_wrong_answers_without_a_cause_get_a_suggestion(places) -> None:
    assert suggestions(places) == ""
    places.causes.unlink()
    text = suggestions(places)
    assert text.count("[[cause]]") == 5 and 'item = "c1"' not in text
    assert 'item = "c2"\nwhose = "tool"\nwhat = "rows were left out"' in text and 'item = "c3"\nwhose = "tool"\nwhat = "a call failed"' in text
    assert '# gave 1,500, and it is 1,000\n[[cause]]\npart = "questions"\nsetup = "active"\nitem = "permits"\nwhose = "AI"\nwhat = "had the right numbers' in text
    assert 'item = "dogs"\nwhose = "AI"' in text and '# never handed in an answer\n' in text
    places.causes.write_text(text)
    assert {r["item"] for r in collect(places)["claims"]["rows"] if r["cause"]} == {"c2", "c3"}  # it reads back


# -- the tables ----------------------------------------------------------------------------


def test_the_claims_table_puts_the_copies_between_decembers_two(places) -> None:
    lines = tables(collect(places))["claims"].splitlines()
    assert [line.split("|")[1].strip() for line in lines[2:]] == [
        "AI on its own, December 24", "**AI with the City's copy**", "**AI with the active copy**", "AI with our own tools, December 24"]
    assert "| 2 of 3 (67%) |" in lines[3] and "21% to 94%" in lines[3]


def test_the_nine_cannot_questions_are_never_added_to_the_fifty_one(places) -> None:
    made = tables(collect(places))
    assert lines(made["scores"]) == [
        ["AI on its own", "0 of 3 (0%)", "0% to 56%", "0", "3", "1 of 1"],
        ["**AI with the City's copy**", "3 of 3 (100%)", "44% to 100%", "0", "0", "0 of 1"],
        ["**AI with the active copy**", "1 of 3 (33%)", "6% to 79%", "1", "1", "1 of 1"]]
    assert lines(made["kinds"]) == [
        ["Counts (1)", "0", "1", "0"], ["Lists (1)", "0", "1", "0"], ["Need care (1)", "0", "1", "1"], ["**All 3**", "**0**", "**3**", "**1**"],
        ["The data can't say (1)", "1", "0", "1"]]
    assert [line[2:4] for line in lines(made["causes"])][-1] == ["**0**", "**2**"]  # the City's copy got only dogs wrong
    assert lines(made["compared"])[0] == ["Part A, 3 questions", "1", "2", "0", "0", "50%"]


def test_the_causes_are_counted_by_part_and_copy(places) -> None:
    counted = {line[1]: line[2:] for line in lines(tables(collect(places))["causes"])}
    assert counted["a call failed"] == ["0", "0", "0", "1"] and counted["rows were left out"] == ["0", "0", "1", "0"]
    assert counted["gave up"] == ["0", "1", "0", "0"] and counted["had the right numbers and still got it wrong"] == ["0", "1", "0", "0"]
    assert len(counted) == 8  # the seven causes, and all of them together


def test_every_wrong_answer_to_a_question_is_listed_with_its_reason(places) -> None:
    assert lines(tables(collect(places))["wrong"]) == [
        ["How many dogs?", "City's", "gave an answer the data can't support", "why"], ["How many permits?", "active", "gave 1,500, and it is 1,000", "why"],
        ["Which two trees?", "active", "never handed in an answer", "why"]]


def test_failed_calls_are_set_next_to_how_it_ended(places) -> None:
    handed_in = ToolCall(step=1, tool="submit_verdict", args={}, ok=False, error_class="bad_args")  # not a call to the copy
    put(places, "claims", "active-claims", verdict("c1", "supported", asked("bad", ok=False), asked("good"), handed_in), verdict("c2", "contradicted"),
        verdict("c3", "unverifiable", asked("bad", ok=False)))
    assert lines(tables(collect(places))["failed"]) == [
        ["Part A, City's copy", "0", "0", "0 of 0", "3 of 3"], ["Part A, active copy", "1", "0 (0%)", "0 of 0", "1 of 3"],
        ["Part B, City's copy", "1", "0 (0%)", "0 of 0", "2 of 3"], ["Part B, active copy", "3", "2 (67%)", "1 of 2", "1 of 1"]]


@pytest.mark.parametrize("tool, args, reply, why", [
    ("query_data", {"filters": {"YEAR": 2023}}, 'Error: {\'__extras\': [\'invalid value "filters[YEAR]"\']} (HTTP 409)', "filter"),
    ("aggregate_data", {"group_by": ["YEAR"]}, '(psycopg2.errors.UndefinedColumn) column "year" does not exist', "capitals"),
    ("aggregate_data", {"group_by": ["yaer"]}, '(psycopg2.errors.UndefinedColumn) column "yaer" does not exist', "other"),
    ("execute_sql", {"sql": "SELECT YEAR"}, '(psycopg2.errors.UndefinedColumn) column "year" does not exist', "other"),
    ("execute_sql", {"sql": "SELECT NULLIF(a, 0)"}, "Not authorized to call function NULLIF']} on Boston OpenData portal (HTTP 403)", "refused word"),
    ("get_schema", {"resource_id": "x"}, 'Error: Not found: Resource "x" was not found.', "wrong ID"),
    ("execute_sql", {"sql": 'SELECT 1 FROM "x"'}, '(psycopg2.errors.UndefinedTable) relation "x" does not exist', "wrong ID"),
    ("execute_sql", {"sql": "SELEC 1"}, "syntax error", "other"),
])
def test_why_a_call_failed(tool: str, args: dict, reply: str, why: str) -> None:
    assert why_failed(ToolCall(step=0, tool=f"ckan__{tool}", args=args, ok=False, error_class=FAILED, result_summary=""), reply) == why


def test_the_reasons_are_counted_with_the_failures(places) -> None:
    results = collect(places)
    assert rows(results, "active")["c3"]["failed_by"] == {"other": 1} and rows(results, "active")["c1"]["failed_by"] == {}
    assert all(sum(r["failed_by"].values()) == r["failed"] for part in ("questions", "claims") for r in results[part]["rows"] if r["setup"] in ("city", "active"))


def test_noticing_a_doubt_that_is_there_and_one_that_is_not(places) -> None:
    assert lines(tables(collect(places))["noticed"]) == [
        ["AI on its own", "0 of 1", "0 of 2"], ["**AI with the City's copy**", "1 of 1", "0 of 2"], ["**AI with the active copy**", "0 of 1", "1 of 2"]]


def test_the_money_table_says_what_was_really_paid(places) -> None:
    results = collect(places)
    assert results["paid_usd"] == {"claims": 0.7, "questions": 0.02, "trial": 0.05}  # December's $6 is not part of this
    table = tables(results)["money"]
    assert lines(table) == [["AI on its own", "$0.0020", "1.0", "", ""], ["**AI with the City's copy**", "$0.0020", "1.0", "$0.0040", "2.0"],
                            ["**AI with the active copy**", "$0.0020", "1.0", "$0.0040", "2.0"]]
    assert table.endswith("In all $0.77: $0.05 for the trial, $0.70 for part B and $0.02 for part A.")


def test_an_answer_that_moved_is_listed(places) -> None:
    results = collect(places)
    assert lines(tables(results)["moved"]) == [["How many playgrounds?", "141", "150"]]
    results["questions"]["moved"] = []
    assert tables(results)["moved"] == "None of the answers changed between the first run and the last."


# -- the report ------------------------------------------------------------------------------


PAGE = "# Report\n\n<!-- table:one -->\n<!-- /table -->\n\nWords.\n\n<!-- table:two -->\nold\n<!-- /table -->\n"


def test_the_tables_go_between_their_markers() -> None:
    made = {"one": "| 1 |", "two": "| 2 |", "unused": "| 3 |"}
    full = fill(PAGE, made)
    assert full == "# Report\n\n<!-- table:one -->\n| 1 |\n<!-- /table -->\n\nWords.\n\n<!-- table:two -->\n| 2 |\n<!-- /table -->\n"
    assert fill(full, made) == full


def test_a_table_nobody_makes_and_a_marker_with_no_end_are_mistakes() -> None:
    with pytest.raises(ValueError, match="two"):
        fill(PAGE, {"one": "| 1 |"})
    with pytest.raises(ValueError, match="end"):
        fill(PAGE.replace("<!-- /table -->", "", 1), {"one": "", "two": ""})


def test_the_check_says_when_the_report_is_out_of_date(places, tmp_path, monkeypatch) -> None:
    results = collect(places)
    monkeypatch.chdir(tmp_path)
    RESULTS.parent.mkdir(parents=True)
    RESULTS.write_text(json.dumps(results))
    REPORT.write_text("<!-- table:scores -->\nold numbers\n<!-- /table -->\n")
    assert main(["--check"]) == 1
    REPORT.write_text(fill(REPORT.read_text(), tables(json.loads(RESULTS.read_text()))))
    assert main(["--check"]) == 0


PAPERS = Path(__file__).parent.parent / "experiments" / "opencontext"


def test_the_committed_report_matches_the_committed_results() -> None:
    report, results = (PAPERS / "REPORT.md").read_text(encoding="utf-8"), json.loads((PAPERS / "results.json").read_text(encoding="utf-8"))
    assert fill(report, tables(results)) == report


def test_the_numbers_in_the_reports_own_sentences_match_too() -> None:
    report, results = (PAPERS / "REPORT.md").read_text(encoding="utf-8"), json.loads((PAPERS / "results.json").read_text(encoding="utf-8"))
    questions, claims = ([r for r in results[part]["rows"] if r["setup"] in ("city", "active") and r.get("kind") != "cannot"] for part in ("questions", "claims"))
    causes = {part: [(r["setup"], r["cause"]["whose"]) for r in rows if r["cause"]] for part, rows in (("A", questions), ("B", claims))}
    shaky, clean = ([r for r in questions + claims if bool(r["failed"]) is failed] for failed in (True, False))
    why, by = Counter(), {}
    for r in questions + claims:
        why.update(r["failed_by"])
    for setup in ("city", "active"):
        right = sum(r["right"] for r in questions if r["setup"] == setup)
        by[setup] = round(10 * right / sum(r["setup"] == setup for r in questions))
    named = sum(why[k] for k in ("capitals", "refused word", "wrong ID", "filter"))
    assert 0.7 < named / why.total() < 0.8 and "about three quarters of the" in report
    second = {(r["setup"], r["item"]): r for r in results["questions"]["second"]}
    cannot = [r["item"] for r in results["questions"]["rows"] if r["kind"] == "cannot" and r["setup"] == "alone"]
    lucky = second["city", "single-family-homes-2024"]
    assert lucky["right"] and lucky["said"]["value"] == 30434 and "30,441" in results["questions"]["answers"]["single-family-homes-2024"][0]["answer"]
    first = {(r["setup"], r["item"]): r["right"] for r in questions}
    named_ones = {item for _, item in first} - oc_report.NAMELESS
    for said in (
        f"the City's copy got {sum(first['city', q] for q in oc_report.NAMELESS)} of those right, and {sum(first['city', q] for q in named_ones)} of the other {len(named_ones)}",
        f"It got all {sum(first['active', q] for q in oc_report.NAMELESS)} right",
        f"the City's copy got {sum(second['city', q]['right'] for q in oc_report.NAMELESS)} of those {len(oc_report.NAMELESS)}",
        *(f"about {n} in 10 right" for n in {min(by.values())}),
        f"- **{why['capitals']}: a column name in capitals", f"- **{why['refused word']}: an SQL word", f"- **{why['wrong ID']}: an ID that isn't there", f"- **{why['filter']}: a filter",
        f"every claim holds up would get {sum(r['answer'] == 'supported' for r in claims if r['setup'] == 'city')} of the 80 right",
        f"the AI on its own said so for {sum(second['alone', q]['right'] for q in cannot)}",
        f"behind {causes['A'].count(('city', 'tool'))} of the {sum(s == 'city' for s, _ in causes['A'])} wrong answers with the City's copy",
        f"behind {sum(w == 'data' for _, w in causes['B'])} of the {len(causes['B'])} wrong answers",
        f"behind {sum(r['cause']['what'] == 'gave up' for r in questions + claims if r['cause'])} wrong answers, all with the active copy",
        f"the {sum(r['failed'] for r in questions + claims)} failed calls",
        f"{sum(not r['right'] for r in shaky)} of {len(shaky)}, against {sum(not r['right'] for r in clean)} of {len(clean)}",
        "each copy would have one more right: {} and {} of 51".format(*(sum(ok or q == "polling-places-2022" for (s, q), ok in first.items() if s == setup) for setup in ("city", "active"))),
        f"checked ten of the {len(causes['A']) + len(causes['B'])} wrong answers",
    ):
        assert said in report, said
    readme = (PAPERS.parents[1] / "README.md").read_text(encoding="utf-8")
    right = {setup: sum(r["right"] for r in results["questions"]["rows"] if r["setup"] == setup and r["kind"] != "cannot") for setup in ("alone", "city", "active")}
    for start, setup in (("| The AI on its own |", "alone"), ("| With the City's copy of the tool |", "city"), ("| With the [newer copy]", "active")):
        assert [line.split("|")[2].strip() for line in readme.splitlines() if line.startswith(start)] == [str(right[setup])], start


def test_what_the_report_says_about_the_other_ais_matches_too() -> None:
    report, results = (PAPERS / "REPORT.md").read_text(encoding="utf-8"), json.loads((PAPERS / "results.json").read_text(encoding="utf-8"))
    assert all(oc_report.AIS[model].split(",")[0] in report for model in results["unfinished"])  # nobody is left out quietly
    asked = {"Claude": results["questions"]["rows"], **{re.split("[ ,]", oc_report.AIS[ai["model"]])[0]: ai["rows"] for ai in results["others"]}}
    assert list(asked) == ["Claude", "Nemotron", "Particle-1"]
    rows = {ai: [r for r in all_60 if r["kind"] != "cannot"] for ai, all_60 in asked.items()}
    right = {ai: {(r["setup"], r["item"]): r["right"] for r in these} for ai, these in rows.items()}
    wrong = {ai: {at for at, ok in marks.items() if at[0] != "alone" and not ok} for ai, marks in right.items()}
    score = {(ai, setup): sum(ok for (s, _), ok in marks.items() if s == setup) for ai, marks in right.items() for setup in ("alone", "city", "active")}
    unnamed = {(ai, setup): sum(right[ai][setup, item] for item in oc_report.NAMELESS) for ai in asked for setup in ("city", "active")}
    guessed = {(ai, setup): sum(r["setup"] == setup and not r["right"] and bool(r["said"]) and r["said"]["can_answer"] for r in rows[ai]) for ai in asked for setup in ("alone", "city", "active")}
    by_question = {item: sum(right[ai]["active", item] - right[ai]["city", item] for ai in asked) for _, item in right["Claude"]}
    better, worse = sum(n > 0 for n in by_question.values()), sum(n < 0 for n in by_question.values())
    with_a_copy, on_its_own = ([n for (_, setup), n in score.items() if (setup == "alone") is alone] for alone in (False, True))
    for said in (
        f"With it, each AI got {min(with_a_copy)} to {max(with_a_copy)} of the 51 right. Without it, {min(on_its_own)} to {max(on_its_own)}",
        "the three AIs got {}, {} and {} of those right".format(*(unnamed[ai, "city"] for ai in asked)),
        f"All {len(wrong['Particle-1'])} of Particle-1's wrong answers with a copy, and {len(wrong['Nemotron'] & wrong['Claude'])} of Nemotron's {len(wrong['Nemotron'])}, are ones Claude got wrong too",
        "by {}, {} and {} questions".format(*(score[ai, "active"] - score[ai, "city"] for ai in asked)),
        f"it did better on {better} questions and worse on {worse}, and chance alone gives a gap this big {oc_report.sign_test(better, worse):.0%} of the time",
        f"Particle-1 gave {guessed['Particle-1', 'alone']} wrong answers, where Claude gave {guessed['Claude', 'alone']} and Nemotron {guessed['Nemotron', 'alone']}",
        f"With either copy, no AI gave more than {max(n for (_, setup), n in guessed.items() if setup != 'alone')}",
    ):
        assert said in report, said
    assert wrong["Particle-1"] <= wrong["Claude"] and {unnamed[ai, "active"] for ai in asked} == {len(oc_report.NAMELESS)}
    assert {item for setup, item in set.intersection(*wrong.values()) if setup == "city"} == {"city-pay-change-2023-2024", "polling-places-2022"}
    assert all(r["right"] for these in asked.values() for r in these if r["kind"] == "cannot" and r["setup"] != "alone")
    assert [len({m["item"] for m in ai["moved"]}) for ai in results["others"]] == [2, 2] and "The right answers to 2 questions moved slightly" in report
    for quote in ("the yearly downloadable files are unnamed", "I could not map specific resources to 2023 and 2024"):
        assert quote in report and any(r["said"] and quote in r["said"]["answer"] for r in asked["Nemotron"])


def test_every_link_to_a_fault_goes_somewhere() -> None:
    """GitHub makes a heading's address from its words, so a new title breaks the links to it."""
    heads = re.findall(r"^### (.+)$", (PAPERS / "TOOL_CHECKS.md").read_text(encoding="utf-8"), re.M)
    there = {re.sub(r"[^\w\- ]", "", head.lower()).replace(" ", "-") for head in heads}
    links = re.findall(r"TOOL_CHECKS\.md#([\w-]+)", (PAPERS / "REPORT.md").read_text(encoding="utf-8"))
    assert links and set(links) <= there
