"""A copy of OpenContext as our runner sees it: its own tools, word for word, plus one
of ours for handing in. The City's outages and a copy's crashes are never answers."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date

import pytest
from shakedown_helpers import TurnScript, call, identity, make_env

from env.loop import ReactScaffold, Task, run_episode
from env.models import ScriptedModel
from env.tools import ToolSpec
from harness.config import canonical_json, sha256_of
from harness.runlog import JsonlLog
from harness.runner import run
from harness.trace import AnswerItem, SubmittedAnswer, Termination, read_trajectories
from opencontext_eval.client import CopyDown, Reply
from opencontext_eval.environment import (
    CLAIM_PROMPT_ID,
    QUESTION_PROMPT_ID,
    CopyCrashed,
    CopyEnvironment,
    LiveClaimScaffold,
    PortalDown,
    QuestionScaffold,
    QuestionTask,
    ReplyLog,
)

TODAY = date(2026, 12, 26)
SEARCH = ToolSpec("ckan__search_datasets", "Search for datasets.\n\nUse this first.", {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]})
SCHEMA = ToolSpec("ckan__get_schema", "Get the columns.", {"type": "object", "properties": {"resource_id": {"type": "string"}}})


class FakeCopy:
    """Plays a copy: the replies in order, the last one again and again."""

    def __init__(self, *replies: Reply | Exception) -> None:
        self.replies = list(replies) or [Reply(True, "Found 1 dataset(s)")]
        self.asked: list[tuple[str, dict]] = []

    def tools(self) -> tuple[ToolSpec, ...]:
        return (SEARCH, SCHEMA)

    def call(self, name, arguments) -> Reply:
        self.asked.append((name, dict(arguments)))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def counter(*values: int):
    """What the recorder's outage count reads each time it is looked at; the last value stays."""
    left = list(values)
    return lambda: left.pop(0) if len(left) > 1 else left[0]


def environment(tmp_path, copy=None, ending="submit_answer", **kwargs) -> CopyEnvironment:
    return CopyEnvironment(ending, client=copy or FakeCopy(), replies=ReplyLog(tmp_path / "replies.jsonl"), **kwargs)


# -- what the AI is offered ----------------------------------------------------------


def test_the_ai_sees_the_copys_tools_plus_one_of_ours(tmp_path) -> None:
    specs = environment(tmp_path).specs()
    assert specs[:2] == [SEARCH, SCHEMA]
    assert [t.name for t in specs[2:]] == ["submit_answer"]


def test_only_the_named_tools_are_offered_when_asked(tmp_path) -> None:
    env = environment(tmp_path)
    assert [t.name for t in env.specs(("submit_answer",))] == ["submit_answer"]
    assert env.final_tool == "submit_answer"


def test_the_ai_on_its_own_has_only_the_answer_tool() -> None:
    env = CopyEnvironment("submit_answer", client=None)
    assert [t.name for t in env.specs()] == ["submit_answer"]


# -- a copy's replies ------------------------------------------------------------------


def test_a_long_reply_is_not_cut_and_is_kept(tmp_path) -> None:
    text = "row\n" * 14_250 + "é"  # 57,001 characters
    env = environment(tmp_path, FakeCopy(Reply(True, text)))
    result = env.call("ckan__get_schema", {"resource_id": "abc"})
    assert result.ok and result.for_model() == text and len(text) == 57_001
    assert ReplyLog(tmp_path / "replies.jsonl").find("ckan__get_schema", {"resource_id": "abc"}) == Reply(True, text)


def test_a_failed_call_goes_back_to_the_ai_as_an_error(tmp_path) -> None:
    env = environment(tmp_path, FakeCopy(Reply(False, "Error: CKAN API error: 409")))
    result = env.call("ckan__get_schema", {})
    assert not result.ok and result.for_model() == "Error: CKAN API error: 409" and result.error_class == "copy_error"
    assert env.replies.find("ckan__get_schema", {}) == Reply(False, "Error: CKAN API error: 409")


def test_a_failure_with_no_message_still_says_something(tmp_path) -> None:
    """The Claude API refuses an error with nothing in it, which would end the question."""
    result = environment(tmp_path, FakeCopy(Reply(False, ""))).call("ckan__get_schema", {})
    assert not result.ok and result.for_model() == "The tool failed and gave no reason."


def test_the_same_call_is_kept_once_whatever_order_its_arguments_came_in(tmp_path) -> None:
    env = environment(tmp_path)
    env.call("ckan__search_datasets", {"query": "trees", "limit": 5})
    env.call("ckan__search_datasets", {"limit": 5, "query": "trees"})
    assert len(list(JsonlLog(tmp_path / "replies.jsonl").read())) == 1
    assert env.replies.find("ckan__search_datasets", {"query": "tree"}) is None


def test_a_reply_log_cut_off_by_a_kill_is_picked_up(tmp_path) -> None:
    path = tmp_path / "replies.jsonl"
    ReplyLog(path).save("a", {}, Reply(True, "one"))
    path.write_bytes(path.read_bytes() + b'{"tool": "b", "argu')
    log = ReplyLog(path)
    log.save("c", {}, Reply(True, "three"))
    again = ReplyLog(path)
    assert (again.find("a", {}), again.find("b", {}), again.find("c", {})) == (Reply(True, "one"), None, Reply(True, "three"))


# -- when the City or the copy fails ---------------------------------------------------


def test_a_question_hit_by_an_outage_is_thrown_away(tmp_path) -> None:
    env = environment(tmp_path, FakeCopy(Reply(False, "Error: 503")), outages=counter(0, 1))
    with pytest.raises(PortalDown):
        env.call("ckan__get_schema", {})
    assert env.replies.find("ckan__get_schema", {}) is None


def test_a_crash_restarts_the_copy_and_is_not_an_answer(tmp_path) -> None:
    revived = []
    env = environment(tmp_path, FakeCopy(CopyDown("no answer")), revive=lambda: revived.append(1))
    with pytest.raises(CopyCrashed, match="no answer"):
        env.call("ckan__get_schema", {})
    assert revived == [1] and env.replies.find("ckan__get_schema", {}) is None


def test_a_copy_that_went_silent_while_the_city_was_down_is_not_blamed(tmp_path) -> None:
    revived = []
    env = environment(tmp_path, FakeCopy(CopyDown("no answer")), outages=counter(3, 4), revive=lambda: revived.append(1))
    with pytest.raises(PortalDown):
        env.call("ckan__get_schema", {})
    assert revived == [1]


def test_through_the_runner_an_outage_is_retried_and_scored_once(tmp_path) -> None:
    script = [("ckan__get_schema", {}), ("submit_answer", {"can_answer": True, "value": 7})]
    env = environment(tmp_path, outages=counter(0, 1))
    env_args = {"model": TurnScript(script), "env": env, "scaffold": QuestionScaffold(TODAY, alone=False), "out_dir": tmp_path / "run"}
    first = run(identity(), [QuestionTask("q1", "How many?")], **env_args)
    assert first.scorable == 0 and first.incomplete == ("q1",)
    second = run(identity(), [QuestionTask("q1", "How many?")], **env_args)
    assert second.complete
    [trajectory] = read_trajectories(tmp_path / "run" / "trajectories.jsonl")
    assert trajectory.answer == SubmittedAnswer(can_answer=True, value=7)
    assert [a["error_class"] for a in JsonlLog(tmp_path / "run" / "attempts.jsonl").read()] == ["harness:PortalDown"]


# -- handing in an answer ----------------------------------------------------------------


def test_an_answer_needs_a_number_or_a_list_or_a_plain_no(tmp_path) -> None:
    env = environment(tmp_path)
    empty = env.call("submit_answer", {"can_answer": True, "answer": "It went up."})
    assert not empty.ok and not empty.terminal and "value" in empty.error and "items" in empty.error and "can_answer" in empty.error
    for good in ({"can_answer": True, "value": 0}, {"can_answer": True, "items": [{"name": "Roxbury"}]}, {"can_answer": False}):
        assert env.call("submit_answer", good).terminal


def test_an_answer_is_kept_as_handed_in(tmp_path) -> None:
    given = {"can_answer": True, "items": [{"name": "Short Form", "value": 11667}, {"name": "Electrical", "value": 9045}],
             "several_fair_answers": True, "answer": "Mostly short forms.", "source": "Approved Building Permits"}
    assert environment(tmp_path).call("submit_answer", given).answer == SubmittedAnswer(
        can_answer=True, items=(AnswerItem(name="Short Form", value=11667), AnswerItem(name="Electrical", value=9045)),
        several_fair_answers=True, answer="Mostly short forms.", source="Approved Building Permits")


@pytest.mark.parametrize("given, number", [("38513", 38513), ("38,513", 38513), ("12.8%", 12.8), ("+12.8 %", 12.8), ("-29.8%", -29.8), ("$1,250.50", 1250.5)])
def test_a_number_written_as_text_is_still_a_number(tmp_path, given, number) -> None:
    result = environment(tmp_path).call("submit_answer", {"can_answer": True, "value": given})
    assert result.terminal and result.answer.value == number
    listed = environment(tmp_path).call("submit_answer", {"can_answer": True, "items": [{"name": "a", "value": given}]})
    assert listed.answer.items[0].value == number


def test_a_list_of_plain_names_is_a_list(tmp_path) -> None:
    result = environment(tmp_path).call("submit_answer", {"can_answer": True, "items": ["Roxbury", "Dorchester"]})
    assert [i.name for i in result.answer.items] == ["Roxbury", "Dorchester"]


@pytest.mark.parametrize("bad", [{"can_answer": True, "value": "about forty"}, {"value": 3}, {"can_answer": True, "value": 3, "unit": "%"},
                                 {"can_answer": True, "value": float("nan")}, {"can_answer": True, "value": "inf"}])
def test_a_badly_filled_form_says_what_is_wrong_and_can_be_tried_again(tmp_path, bad) -> None:
    result = environment(tmp_path).call("submit_answer", bad)
    assert not result.ok and not result.terminal and result.error_class == "bad_arguments" and result.error


# -- what the AI is told ------------------------------------------------------------------


def test_the_question_instructions_are_the_agreed_ones(tmp_path) -> None:
    system, asked = QuestionScaffold(TODAY, alone=False).opening(QuestionTask("q1", "How many trees?"), environment(tmp_path), 15)
    assert (system.role, asked.role, asked.content) == ("system", "user", "How many trees?")
    assert system.content == (
        "You are helping a resident of Boston who has a question about the city. Today is 2026-12-26.\n\n"
        "Use the tools to find the answer in the City of Boston's open data. Then call submit_answer. Give exactly what the question "
        "asks for: one number, or one list. If it can't be answered, set can_answer to false.\n\n"
        "You have 15 steps.")
    alone = QuestionScaffold(TODAY, alone=True).opening(QuestionTask("q1", "How many trees?"), environment(tmp_path), 15)[0].content
    assert alone == system.content.replace("Use the tools to find the answer in the City of Boston's open data.",
                                           "You have no access to data here: answer from what you know.")


CLAIM = Task("c1", "Robberies fell 4%.", "Example News", date(2026, 9, 1), date(2026, 9, 23), "The percent change.")


def test_the_claim_instructions_differ_from_decembers_only_where_they_must(tmp_path) -> None:
    december_env = make_env(tmp_path / "db.duckdb")
    december_env = type(december_env)(december_env.db_path, december_env.limitations, enabled=("list_tables", "describe_table", "query"))
    december = ReactScaffold().opening(CLAIM, december_env, 15)
    live = LiveClaimScaffold(TODAY).opening(CLAIM, environment(tmp_path, ending="submit_verdict"), 15)
    assert live[1:] == december[1:]
    back = live[0].content.replace("against the city's live open data", "against a pinned snapshot of the city's open data")
    back = back.replace("Today is 2026-12-26;", "The snapshot was taken on 2026-09-23;")
    assert back == december[0].content and "snapshot" not in live[0].content


def test_the_instructions_are_the_frozen_ones(tmp_path) -> None:
    """Frozen on 2026-12-26, after the trial and before any run that counts
    (experiments/opencontext/PLAN.md). A change here needs a new prompt ID, and every
    run that counts done again."""
    env = environment(tmp_path, ending="submit_verdict")
    question = QuestionTask("q1", "How many trees?")
    told = {
        "a question": QuestionScaffold(TODAY, alone=False).opening(question, env, 15)[0].content,
        "a question, on its own": QuestionScaffold(TODAY, alone=True).opening(question, env, 15)[0].content,
        "a claim": LiveClaimScaffold(TODAY).opening(CLAIM, env, 15)[0].content,
        "handing in an answer": canonical_json(asdict(environment(tmp_path).specs()[-1])),
        "handing in a verdict": canonical_json(asdict(env.specs()[-1])),
    }
    assert (QUESTION_PROMPT_ID, CLAIM_PROMPT_ID) == ("opencontext-question-1", "opencontext-claim-1")
    assert {name: sha256_of(text)[:16] for name, text in told.items()} == {
        "a question": "30ca28cdc942d946",
        "a question, on its own": "0e3aa6960418bb16",
        "a claim": "df157badf81a558b",
        "handing in an answer": "50f96e7bf2d63b1f",
        "handing in a verdict": "03813683c439e5a5",
    }


def test_limitation_notes_are_not_offered_with_live_data(tmp_path) -> None:
    env = environment(tmp_path, ending="submit_verdict")
    shown = LiveClaimScaffold(TODAY).opening(CLAIM, env, 15)[0].content + json.dumps(env.specs()[-1].as_function())
    assert env.specs()[-1].name == "submit_verdict" and "limitation" not in shown.lower()


def test_a_claim_run_ends_on_a_verdict(tmp_path) -> None:
    env = environment(tmp_path, ending="submit_verdict")
    model = ScriptedModel([call("ckan__search_datasets", query="crime"), call("submit_verdict", verdict="Supported", computed_value=-4.0)])
    trajectory = run_episode(CLAIM, env, model, LiveClaimScaffold(TODAY), step_budget=15, run_id="r", config_hash="h")
    assert trajectory.termination == Termination.SUBMITTED and trajectory.verdict.verdict == "supported"
    assert trajectory.tool_calls[0].result_summary == "Found 1 dataset(s)"


def test_an_unknown_tool_never_reaches_the_copy(tmp_path) -> None:
    copy = FakeCopy()
    result = environment(tmp_path, copy).call("ckan__drop_everything", {})
    assert not result.ok and result.error_class == "unknown_tool" and copy.asked == []
