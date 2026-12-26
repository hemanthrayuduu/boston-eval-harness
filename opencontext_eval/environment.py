"""A copy of OpenContext as our runner sees it, and what the AI is told.

The AI gets the copy's own tools, exactly as the copy describes them, and one of ours
for handing in. What the copy replies reaches the AI word for word, and is kept in full.

Two things are never an answer. If the City's site was down (``PortalDown``) or the copy
crashed (``CopyCrashed``), the question is thrown away and asked again: the runner logs
the attempt and tries it on the next call.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from env.loop import Message, ReactScaffold, Task
from env.tools import ToolResult, ToolSpec, accept_verdict, verdict_spec
from harness.config import canonical_json
from harness.runlog import JsonlLog, truncate_torn_tail
from harness.trace import AnswerItem, SubmittedAnswer
from opencontext_eval.client import CopyClient, CopyDown, Reply

__all__ = [
    "CLAIM_PROMPT_ID",
    "QUESTION_PROMPT_ID",
    "CopyCrashed",
    "CopyEnvironment",
    "LiveClaimScaffold",
    "PortalDown",
    "QuestionScaffold",
    "QuestionTask",
    "ReplyLog",
]


class PortalDown(Exception):
    """The City's site failed while a question was being answered. Nobody's mistake here."""


class CopyCrashed(Exception):
    """The copy stopped answering. It has been started again."""


class ReplyLog:
    """What each call gave back, in full: run records keep only the first 300 characters.

    One line per different call. Within one part the same call always gets the same
    reply, so a run record's tool call is enough to look its reply up."""

    def __init__(self, path: str | Path) -> None:
        truncate_torn_tail(path)
        self._log = JsonlLog(path)
        self._replies = {self._key(r["tool"], r["arguments"]): Reply(r["ok"], r["text"]) for r in self._log.read()}
        self._lock = threading.Lock()

    @staticmethod
    def _key(tool: str, arguments: Mapping[str, Any]) -> str:
        return canonical_json([tool, dict(arguments)])

    def save(self, tool: str, arguments: Mapping[str, Any], reply: Reply) -> None:
        key = self._key(tool, arguments)
        with self._lock:
            if key not in self._replies:
                self._replies[key] = reply
                self._log.write({"tool": tool, "arguments": dict(arguments), "ok": reply.ok, "text": reply.text})

    def find(self, tool: str, arguments: Mapping[str, Any]) -> Reply | None:
        return self._replies.get(self._key(tool, arguments))


# -- handing in an answer ---------------------------------------------------------------


def _number(given: Any) -> Any:
    """Text such as "38,513", "12.8%" or "$1,250" is a number too: nobody should lose on form."""
    return given.strip().replace(",", "").strip("$%+ ") if isinstance(given, str) else given


_Number = Annotated[float | None, BeforeValidator(_number)]


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str = Field(description="The item, by the name the data uses.")
    value: _Number = Field(default=None, description="Its number, if the question asks for one.")


class SubmitAnswerArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    can_answer: bool = Field(description="True if you found the answer. False if it can't be answered.")
    value: _Number = Field(
        default=None, description="The number asked for. For a percent change: positive for an increase, negative for a decrease (12.8 means up 12.8%).")
    items: list[Annotated[Item, BeforeValidator(lambda given: {"name": given} if isinstance(given, str) else given)]] = Field(
        default_factory=list, description="For a list: every item, in the order asked for, with its number if asked for.")
    several_fair_answers: bool = Field(default=False, description="True if the question has several fair answers, depending on how you count.")
    answer: str = Field(default="", description="What you would tell the resident, in a sentence or two.")
    source: str = Field(default="", description="The dataset and table the answer comes from.")


_ANSWER = ToolSpec("submit_answer", "Hand in your answer to the question. Ends the task.", SubmitAnswerArgs.model_json_schema())


def _accept_answer(arguments: Mapping[str, Any]) -> ToolResult:
    try:
        given = SubmitAnswerArgs.model_validate(dict(arguments))
    except ValidationError as err:
        why = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in err.errors())
        return ToolResult(False, error_class="bad_arguments", error=why[:500])
    if given.can_answer and given.value is None and not given.items:
        return ToolResult(False, error_class="bad_arguments",
                          error="Give the number in value, or the list in items. If it can't be answered, set can_answer to false.")
    return ToolResult(True, {"accepted": True}, terminal=True, answer=SubmittedAnswer(
        can_answer=given.can_answer, value=given.value, items=tuple(AnswerItem(name=i.name, value=i.value) for i in given.items),
        several_fair_answers=given.several_fair_answers, answer=given.answer, source=given.source))


# -- the tools ----------------------------------------------------------------------------


class CopyEnvironment:
    """What ``env.loop`` asks of an environment, on top of a running copy. With no copy,
    the AI is on its own."""

    def __init__(
        self,
        ending: Literal["submit_answer", "submit_verdict"],
        *,
        client: CopyClient | None,
        replies: ReplyLog | None = None,
        outages: Callable[[], int] = lambda: 0,
        revive: Callable[[], None] = lambda: None,
    ) -> None:
        self.final_tool = ending
        self.replies = replies
        self._client, self._outages, self._revive = client, outages, revive
        self._tools = tuple(client.tools()) if client else ()
        self._last = _ANSWER if ending == "submit_answer" else verdict_spec(with_limitations=False)

    def specs(self, names: tuple[str, ...] | None = None) -> list[ToolSpec]:
        return [t for t in (*self._tools, self._last) if names is None or t.name in names]

    def call(self, name: str, arguments: Mapping[str, Any] | None) -> ToolResult:
        arguments = dict(arguments or {})
        if name == self.final_tool:
            return _accept_answer(arguments) if name == "submit_answer" else accept_verdict(arguments, ())
        if self._client is None or name not in {t.name for t in self._tools}:
            return ToolResult(False, error_class="unknown_tool", error=f"no tool {name!r}; have {[t.name for t in self.specs()]}")

        before, crash = self._outages(), None
        try:
            reply = self._client.call(name, arguments)
        except CopyDown as err:
            crash = err
            self._revive()
        # Several questions run at once, so the outage may have been another's. That costs
        # this one a retry, which is nearly free: its earlier turns are replayed.
        if self._outages() != before:
            raise PortalDown("the City's site did not answer, so this question will be asked again")
        if crash is not None:
            raise CopyCrashed(f"{name}: {crash}") from crash
        if self.replies is not None:
            self.replies.save(name, arguments, reply)
        text = reply.text if reply.ok or reply.text else "The tool failed and gave no reason."
        return ToolResult(reply.ok, error_class=None if reply.ok else "copy_error", text=text)


# -- what the AI is told ----------------------------------------------------------------------

QUESTION_PROMPT_ID = "opencontext-question-1"
CLAIM_PROMPT_ID = "opencontext-claim-1"

_QUESTION = """You are helping a resident of Boston who has a question about the city. Today is {today}.

{how} Then call submit_answer. Give exactly what the question asks for: one number, or one list. If it can't be answered, set can_answer to false.

You have {budget} steps."""
_WITH_TOOLS = "Use the tools to find the answer in the City of Boston's open data."
_ALONE = "You have no access to data here: answer from what you know."


@dataclass(frozen=True)
class QuestionTask:
    claim_id: str
    """The question's ID, under the name the runner uses."""
    ask: str


@dataclass(frozen=True)
class QuestionScaffold:
    today: date
    alone: bool
    name: str = "question"

    def opening(self, task: QuestionTask, env: CopyEnvironment, budget: int) -> list[Message]:
        how = _ALONE if self.alone else _WITH_TOOLS
        return [Message("system", _QUESTION.format(today=self.today, how=how, budget=budget)), Message("user", task.ask)]

    def tools_for_step(self, step: int, budget: int, env: CopyEnvironment) -> tuple[str, ...] | None:
        return None


class LiveClaimScaffold(ReactScaffold):
    """December's instructions for judging a claim, changed only where live data would
    make them untrue."""

    def __init__(self, today: date) -> None:
        super().__init__(name="live_claim")
        self.today = today

    def opening(self, task: Task, env: CopyEnvironment, budget: int) -> list[Message]:
        system, *rest = super().opening(replace(task, snapshot_date=self.today), env, budget)
        text = system.content
        for theirs, ours in (("against a pinned snapshot of the city's open data", "against the city's live open data"),
                             (f"The snapshot was taken on {self.today};", f"Today is {self.today};")):
            if text.count(theirs) != 1:
                raise ValueError(f"December's instructions no longer say {theirs!r}")
            text = text.replace(theirs, ours)
        return [replace(system, content=text), *rest]
