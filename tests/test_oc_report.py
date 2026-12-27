"""Collecting the results, and the report's tables. Small made-up runs; no network."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from harness.budget import SpendLedger
from harness.trace import AnswerItem, LLMCall, SubmittedAnswer, SubmittedVerdict, Termination, ToolCall, Trajectory
from opencontext_eval.answers import AnswerSheet, Worked
from opencontext_eval.client import Reply
from opencontext_eval.environment import ReplyLog
from opencontext_eval.grade import GRADER_VERSION
from opencontext_eval.questions import set_id
from opencontext_eval.report import REPORT, RESULTS, Places, collect, fill, main, suggestions, tables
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
                  questions=tmp_path / "questions.toml", ledger=tmp_path / "ledger.sqlite")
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


# -- part B ---------------------------------------------------------------------------


def test_a_claim_is_right_when_the_verdict_is_the_days_answer(places) -> None:
    results = collect(places)
    assert {i: r["right"] for i, r in rows(results, "city").items()} == {"c1": True, "c2": False, "c3": True}
    assert {i: r["right"] for i, r in rows(results, "active").items()} == {"c1": True, "c2": True, "c3": False}
    assert rows(results, "city")["c2"] == {"setup": "city", "item": "c2", "right": False, "said": "supported", "answer": "contradicted", "value": -3.2,
                                           "steps": 2, "calls": 1, "failed": 0, "cost_usd": 0.004, "cause": {"whose": "tool", "what": "rows were left out", "note": "why"}}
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
        "trap": "by expiry date", "steps": 1, "calls": 1, "failed": 0, "cost_usd": 0.002,
        "said": {"can_answer": True, "value": 1500.0, "items": [], "several_fair_answers": True, "answer": "In short: that many.", "source": ""},
        "cause": {"whose": "AI", "what": "had the right numbers and still got it wrong", "note": "why"}}
    assert rows(collect(places), "active", "questions")["trees"]["said"] is None
    assert collect(places)["questions"]["grader"] == GRADER_VERSION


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
    for said in (
        f"behind {causes['A'].count(('city', 'tool'))} of the {sum(s == 'city' for s, _ in causes['A'])} wrong answers with the City's copy",
        f"behind {sum(w == 'data' for _, w in causes['B'])} of the {len(causes['B'])} wrong answers",
        f"behind {sum(r['cause']['what'] == 'gave up' for r in questions + claims if r['cause'])} wrong answers, all with the active copy",
        f"the {sum(r['failed'] for r in questions + claims)} failed calls",
        f"{sum(not r['right'] for r in shaky)} of {len(shaky)}, against {sum(not r['right'] for r in clean)} of {len(clean)}",
    ):
        assert said in report, said
