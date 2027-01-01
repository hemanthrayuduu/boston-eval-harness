"""The agent loop: one claim, one episode, one trajectory.

The loop is deliberately small and visible -- the roadmap's "hand-rolled, ~400
lines, no framework" -- because the trajectory is the object under study and a
framework would hide exactly the parts that are scored: every model turn, every
tool call with its arguments, errors, and latency, and how the episode ended.

Shape of an episode:

1. The scaffold writes the opening messages for the claim.
2. Each step, the model sees the conversation and the tools the scaffold offers,
   and answers with text and/or tool calls. Each tool call runs against the
   environment and its result -- error or not -- goes back into the conversation.
3. A valid ``submit_verdict`` ends the episode, or whatever tool the environment
   names as its last (``final_tool``): one that takes a question's answer, say. So does
   a refusal by the provider's safety system, which scores as a miss (``refused``).
4. A turn with no tool call gets one nudge, and counts against the budget.
5. When the step budget runs out, the model gets up to two final turns with
   only that last tool available and a tool call required. If it still does
   not submit, the episode ends without a verdict (``step_budget_exhausted``);
   scoring counts that as a miss. A verdict written as prose is never parsed.

The model is anything implementing :class:`Model`; the scaffold anything
implementing :class:`Scaffold`. Phase 8 swaps both.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, Literal, Protocol

from claims.judging import judging_rule
from env.tools import Environment, ToolResult, ToolSpec
from harness.errors import classify_exception
from harness.trace import LLMCall, SubmittedAnswer, SubmittedVerdict, Termination, ToolCall, Trajectory

if TYPE_CHECKING:
    from claims.schema import Claim

__all__ = [
    "Message",
    "ToolRequest",
    "ModelResponse",
    "Model",
    "Task",
    "Scaffold",
    "ReactScaffold",
    "SingleShotScaffold",
    "run_episode",
    "prompt_hash",
]


@dataclass(frozen=True)
class ToolRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: tuple[ToolRequest, ...] = ()
    tool_call_id: str | None = None
    name: str | None = None
    """For tool messages: which tool produced this result."""
    is_error: bool = False
    """For tool messages: the call failed. The content says so too; some providers
    also take a flag."""
    provider_content: tuple[dict[str, Any], ...] = ()
    """For assistant messages: the provider's own content blocks, for a provider that
    needs them back verbatim (Claude's signed thinking, OpenRouter's
    ``reasoning_details``). Empty for the others."""

    def canonical(self) -> dict[str, Any]:
        # The last two appear only when set, so other providers' cache keys and
        # prompt hashes are what they were before these fields existed.
        extra: dict[str, Any] = {}
        if self.is_error:
            extra["is_error"] = True
        if self.provider_content:
            extra["provider_content"] = list(self.provider_content)
        return {
            "role": self.role,
            "content": self.content,
            "tool_calls": [[t.id, t.name, t.arguments] for t in self.tool_calls],
            "tool_call_id": self.tool_call_id,
            "name": self.name,
            **extra,
        }


@dataclass(frozen=True)
class ModelResponse:
    content: str = ""
    tool_calls: tuple[ToolRequest, ...] = ()
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    response_id: str | None = None
    provider_fingerprint: str | None = None
    cached: bool = False
    finish_reason: str | None = None
    """Why the provider stopped, e.g. "tool_calls", "stop", "length" (output cap hit),
    or "refusal" (the provider's safety system declined)."""
    provider_content: tuple[dict[str, Any], ...] = ()
    """See Message.provider_content."""


class Model(Protocol):
    def respond(
        self, messages: Sequence[Message], tools: Sequence[ToolSpec], tool_choice: str | None = None
    ) -> ModelResponse:
        """``tool_choice="required"`` asks the provider to force a tool call; the
        loop sends it only on the final, submit-only turn. Adapters without the
        feature may ignore it."""
        ...


@dataclass(frozen=True)
class Task:
    """What the agent is told about a claim: what a careful reader would see."""

    claim_id: str
    claim: str
    source: str
    published: date
    snapshot_date: date
    judged_on: str = ""
    """Which number decides the claim, and how close it has to be (claims.judging)."""

    @classmethod
    def from_claim(cls, claim: Claim, snapshot_date: date) -> Task:
        """What the agent is shown about a corpus claim: its paraphrase, who
        published it, when, and what it is judged on."""
        return cls(claim.claim_id, claim.paraphrase, claim.source.organization, claim.source.published,
                   snapshot_date, judging_rule(claim))

    def as_message(self) -> str:
        text = f"Claim (published by {self.source}): {self.claim}"
        return f"{text}\n\nWhat to judge: {self.judged_on}" if self.judged_on else text


class Scaffold(Protocol):
    name: str

    def opening(self, task: Task, env: Environment, budget: int) -> list[Message]: ...

    def tools_for_step(self, step: int, budget: int, env: Environment) -> tuple[str, ...] | None:
        """Tool names offered at this step; None means every enabled tool."""
        ...


_INSTRUCTIONS = """You are checking a published claim about crime in Boston against a pinned snapshot of the city's open data.

Use the tools to inspect the data and compute what the claim asserts. Then call submit_verdict with one of:
- supported: the data backs the claim under the defensible ways of computing it.
- contradicted: the data goes against the claim under the defensible ways of computing it.
- underdetermined: the claim holds under some defensible analytic choices and fails under others (what counts, which records, which geography or window).
- misleading: the arithmetic holds but the conclusion the claim implies is not licensed by the data.
- unverifiable: this data cannot address the claim.

Set spec_sensitive to true when the verdict depends on such choices. {cite}Report computed_value: the percent change, count, or rank the claim is about, as you computed it.

The snapshot was taken on {snapshot_date}; the claim was published on {published}. You have {budget} steps."""
_CITE = "Cite the limitation IDs that bear on the claim (read_limitation_doc lists them). "
# Deliberately neutral: nothing here about how to count or which pitfalls exist.
# Those are what the limitations corpus documents and what the benchmark tests.


def _instructions(task: Task, budget: int, offered: Sequence[ToolSpec]) -> str:
    """The system prompt, naming only tools the model has. An ablation arm told to use
    the tool it was denied spends turns reaching for it, and measures that instead."""
    cite = _CITE if any(t.name == "read_limitation_doc" for t in offered) else ""
    return _INSTRUCTIONS.format(snapshot_date=task.snapshot_date, published=task.published, budget=budget, cite=cite)


@dataclass
class ReactScaffold:
    """Tools every step; the model reasons and acts in the same turns."""

    name: str = "react"

    def opening(self, task: Task, env: Environment, budget: int) -> list[Message]:
        system = _instructions(task, budget, env.specs(self.tools_for_step(0, budget, env)))
        return [Message("system", system), Message("user", task.as_message())]

    def tools_for_step(self, step: int, budget: int, env: Environment) -> tuple[str, ...] | None:
        return None


@dataclass
class SingleShotScaffold:
    """No data access: the model answers from the claim alone. The floor for the
    tool ablation, and a memorization probe."""

    name: str = "single_shot"

    def opening(self, task: Task, env: Environment, budget: int) -> list[Message]:
        system = _instructions(task, 1, env.specs(self.tools_for_step(0, 1, env)))
        system += "\n\nYou have no data access in this task: answer from the claim alone."
        return [Message("system", system), Message("user", task.as_message())]

    def tools_for_step(self, step: int, budget: int, env: Environment) -> tuple[str, ...] | None:
        return ("submit_verdict",)


# Filled in with the tool that ends the run (submit_verdict) and what it takes (verdict).
_NUDGE = "Use a tool to inspect the data, or call {tool} if you are done."
_FORCE = "You are out of steps. Call {tool} now with your best {thing}."
_FORCE_AGAIN = "Respond only with a {tool} tool call. No other text."
FORCED_ATTEMPTS = 2


def prompt_hash(messages: Sequence[Message], tools: Sequence[ToolSpec]) -> str:
    """Hash of what the model is shown: the conversation and the full tool specs.
    Specs, not just names: a changed description or schema is a changed prompt,
    and the response cache keys on the same view."""
    payload = {"messages": [m.canonical() for m in messages], "tools": [t.as_function() for t in tools]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class _Fatal:
    error_class: str
    error: str


@dataclass
class _State:
    messages: list[Message]
    tool_calls: list[ToolCall] = field(default_factory=list)
    llm_calls: list[LLMCall] = field(default_factory=list)
    verdict: SubmittedVerdict | None = None
    answer: SubmittedAnswer | None = None


def run_episode(
    task: Task,
    env: Environment,
    model: Model,
    scaffold: Scaffold,
    *,
    step_budget: int,
    run_id: str,
    config_hash: str,
    replicate_index: int = 0,
    max_seconds: float | None = None,
) -> Trajectory:
    """Run one claim to a verdict (or one question to an answer), or to the end of
    the budget. Never raises for model or tool failures: they end up in the trajectory."""
    final = env.final_tool
    nudge, force_first, force_again = (
        text.format(tool=final, thing=final.removeprefix("submit_")) for text in (_NUDGE, _FORCE, _FORCE_AGAIN))
    state = _State(messages=scaffold.opening(task, env, step_budget))
    started = time.perf_counter()

    def finish(termination: Termination, fatal: _Fatal | None = None) -> Trajectory:
        return Trajectory(
            claim_id=task.claim_id,
            run_id=run_id,
            config_hash=config_hash,
            replicate_index=replicate_index,
            tool_calls=tuple(state.tool_calls),
            llm_calls=tuple(state.llm_calls),
            verdict=state.verdict,
            answer=state.answer,
            termination=termination,
            error=fatal.error if fatal else None,
            error_class=fatal.error_class if fatal else None,
        )

    def turn(step: int, offered: tuple[str, ...] | None, force: bool = False) -> bool | Termination | _Fatal:
        """One model turn. True when a verdict or an answer was accepted; a Termination
        when the model ended the episode another way; a _Fatal on a model failure."""
        tools = env.specs(offered)
        digest = prompt_hash(state.messages, tools)
        t0 = time.perf_counter()
        try:
            if force:
                response = model.respond(state.messages, tools, tool_choice="required")
            else:
                response = model.respond(state.messages, tools)
        except Exception as err:  # the model is outside our control; its failure is data
            return _Fatal(classify_exception(err), f"{type(err).__name__}: {err}")
        state.llm_calls.append(LLMCall(
            step=step, model=response.model or "unknown", prompt_hash=digest,
            tokens_in=response.tokens_in, tokens_out=response.tokens_out, cost_usd=response.cost_usd,
            latency_ms=(time.perf_counter() - t0) * 1000, cached=response.cached,
            response_id=response.response_id, provider_fingerprint=response.provider_fingerprint,
            finish_reason=response.finish_reason,
        ))
        if response.finish_reason == "refusal":
            return Termination.REFUSED  # asking again in the same words gets the same answer
        state.messages.append(Message("assistant", response.content, tool_calls=response.tool_calls,
                                      provider_content=response.provider_content))
        if not response.tool_calls:
            state.messages.append(Message("user", nudge))
            return False

        allowed = {t.name for t in tools}
        for request in response.tool_calls:
            t1 = time.perf_counter()
            if request.name not in allowed:
                result = ToolResult(False, error_class="tool_not_offered", error=f"{request.name!r} is not available at this step")
            else:
                result = env.call(request.name, request.arguments)
            state.tool_calls.append(ToolCall(
                step=step, tool=request.name, args=dict(request.arguments), ok=result.ok,
                result_summary=result.summary(), error_class=result.error_class,
                latency_ms=(time.perf_counter() - t1) * 1000,
            ))
            state.messages.append(Message("tool", result.for_model(), tool_call_id=request.id, name=request.name,
                                          is_error=not result.ok))
            if result.terminal and result.verdict is not None:
                v = result.verdict
                state.verdict = SubmittedVerdict(
                    verdict=v.verdict, computed_value=v.computed_value, spec_sensitive=v.spec_sensitive,
                    limitation_ids=tuple(v.limitation_ids), sql=tuple(v.sql), reasoning=v.reasoning,
                )
                return True
            if result.terminal and result.answer is not None:
                state.answer = result.answer
                return True
        return False

    for step in range(step_budget):
        if max_seconds is not None and time.perf_counter() - started > max_seconds:
            return finish(Termination.TIMEOUT)
        outcome = turn(step, scaffold.tools_for_step(step, step_budget, env))
        if isinstance(outcome, _Fatal):
            return finish(Termination.FATAL_ERROR, outcome)
        if isinstance(outcome, Termination):
            return finish(outcome)
        if outcome:
            return finish(Termination.SUBMITTED)

    # Out of steps: submit-only turns, a tool call required.
    for attempt in range(FORCED_ATTEMPTS):
        if not (attempt and state.messages[-1].content == nudge):
            state.messages.append(Message("user", force_first if attempt == 0 else force_again))
        else:
            state.messages[-1] = Message("user", force_again)
        outcome = turn(step_budget + attempt, (final,), force=True)
        if isinstance(outcome, _Fatal):
            return finish(Termination.FATAL_ERROR, outcome)
        if isinstance(outcome, Termination):
            return finish(outcome)
        if outcome:
            return finish(Termination.SUBMITTED)
    return finish(Termination.STEP_BUDGET)
