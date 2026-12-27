"""Collecting the results, and the report's tables. Small made-up runs; no network."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from harness.trace import LLMCall, SubmittedVerdict, Termination, ToolCall, Trajectory
from opencontext_eval.client import Reply
from opencontext_eval.environment import ReplyLog
from opencontext_eval.report import Places, collect, suggestions, tables
from opencontext_eval.run import NotReady

FAILED = "copy_error"
SECRET = "Jane Roe, owner of 12 Main Street"
LABELS = {"c1": "supported", "c2": "contradicted", "c3": "supported"}


def verdict(claim: str, said: str | None, *calls: ToolCall, cost: float = 0.004, value: float | None = -3.2) -> Trajectory:
    asked = tuple(LLMCall(step=s, model="m", prompt_hash="h", cost_usd=cost / 2) for s in range(2))
    return Trajectory(claim_id=claim, run_id="r", config_hash="c", tool_calls=calls, llm_calls=asked,
                      verdict=SubmittedVerdict(verdict=said, computed_value=value, reasoning=SECRET) if said else None,
                      termination=Termination.SUBMITTED if said else Termination.STEP_BUDGET)


def asked(sql: str, ok: bool = True) -> ToolCall:
    return ToolCall(step=0, tool="ckan__execute_sql", args={"sql": sql}, ok=ok, error_class=None if ok else FAILED, result_summary=SECRET)


@pytest.fixture
def places(tmp_path) -> Places:
    """Part B, finished: the City's copy got c2 wrong, the active copy c3."""
    here = Places(parts=tmp_path / "parts", key=tmp_path / "claims-key.json", december=tmp_path / "december", causes=tmp_path / "causes.toml")
    here.key.write_text(json.dumps({"day": "2026-12-26", "corpus": "0.2.0", "labels": LABELS, "left_out": {"c9": "was supported, is now contradicted"},
                                    "curves_sha256": "x"}))
    put(here, "claims", "city-claims", verdict("c1", "supported"), verdict("c2", "supported", asked("cut")), verdict("c3", "supported"),
        replies={"cut": Reply(True, f"SQL Query Results: 13 record(s)\n\nRecord 1:\n  owner: {SECRET}\n  n: 7\n\n... and 12 more record(s)")})
    put(here, "claims", "active-claims", verdict("c1", "supported"), verdict("c2", "contradicted"), verdict("c3", "unverifiable", asked("bad", ok=False)),
        replies={"bad": Reply(False, "HTTP 409")})
    for name, said in (("haiku-single-shot-dev", "unverifiable"), ("haiku-react-dev", "supported")):
        put(replace(here, parts=here.december), "", name, *(verdict(c, said) for c in (*LABELS, "c9", "c10")))
    settle(here, ("city", "c2", "tool", "rows were left out"), ("active", "c3", "tool", "a call failed"))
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


def settle(places: Places, *causes: tuple[str, str, str, str], part: str = "claims") -> None:
    places.causes.write_text("".join(
        f'[[cause]]\npart = "{part}"\nsetup = "{setup}"\nitem = "{item}"\nwhose = "{whose}"\nwhat = "{what}"\nnote = "why"\n\n' for setup, item, whose, what in causes))


def rows(results: dict, setup: str) -> dict[str, dict]:
    return {row["item"]: row for row in results["claims"]["rows"] if row["setup"] == setup}


# -- part B ---------------------------------------------------------------------------


def test_a_claim_is_right_when_the_verdict_is_the_days_answer(places) -> None:
    results = collect(places)
    assert {i: r["right"] for i, r in rows(results, "city").items()} == {"c1": True, "c2": False, "c3": True}
    assert {i: r["right"] for i, r in rows(results, "active").items()} == {"c1": True, "c2": True, "c3": False}
    assert rows(results, "city")["c2"] == {"setup": "city", "item": "c2", "right": False, "said": "supported", "answer": "contradicted", "value": -3.2,
                                           "steps": 2, "cost_usd": 0.004, "cause": {"whose": "tool", "what": "rows were left out", "note": "why"}}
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


# -- causes still to settle ------------------------------------------------------------


def test_only_wrong_answers_without_a_cause_get_a_suggestion(places) -> None:
    assert suggestions(places) == ""
    places.causes.unlink()
    text = suggestions(places)
    assert text.count("[[cause]]") == 2 and 'item = "c1"' not in text
    assert 'item = "c2"\nwhose = "tool"\nwhat = "rows were left out"' in text and 'item = "c3"\nwhose = "tool"\nwhat = "a call failed"' in text
    places.causes.write_text(text)
    assert {r["item"] for r in collect(places)["claims"]["rows"] if r["cause"]} == {"c2", "c3"}  # it reads back


# -- the tables ----------------------------------------------------------------------------


def test_the_claims_table_puts_the_copies_between_decembers_two(places) -> None:
    lines = tables(collect(places))["claims"].splitlines()
    assert [line.split("|")[1].strip() for line in lines[2:]] == [
        "AI on its own, December", "**AI with the City's copy**", "**AI with the active copy**", "AI with our own tools, December"]
    assert "| 2 of 3 (67%) |" in lines[3] and "21% to 94%" in lines[3]
