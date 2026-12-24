"""The Claude adapter, through the real SDK over a fake transport: these tests see
the exact request bodies that would be sent. Nothing leaves the machine."""

from __future__ import annotations

import json
from pathlib import Path

import httpx2
import pytest
from anthropic import Anthropic, DefaultHttpxClient

from env.claude import ClaudeModel
from env.loop import Message, ReactScaffold, SingleShotScaffold, ToolRequest, run_episode
from harness.budget import SpendLedger, SpendMeter
from harness.cache import CachedModel, ResponseCache, cache_key
from harness.errors import ProviderError
from harness.runlog import JsonlLog, instrument
from harness.runner import run
from harness.trace import Termination
from shakedown_helpers import identity, make_env, tasks

HAIKU, OPUS = "claude-haiku-5-5", "claude-opus-5-6"
USAGE = {"input_tokens": 10, "cache_creation_input_tokens": 200, "cache_read_input_tokens": 1_000, "output_tokens": 50}


def thinking(signature: str) -> dict:
    return {"type": "thinking", "thinking": "", "signature": signature}


def tool_use(name: str, call_id: str, **args) -> dict:
    return {"type": "tool_use", "id": call_id, "name": name, "input": args}


def reply(*content: dict, stop: str = "tool_use", usage: dict = USAGE, **extra) -> dict:
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": HAIKU, "content": list(content),
            "stop_reason": stop, "stop_sequence": None, "usage": usage, **extra}


def api_error(status: int, kind: str, message: str, code: str | None = None, headers: dict | None = None):
    error = {"type": kind, "message": message, **({"details": {"error_code": code}} if code else {})}
    return httpx2.Response(status, json={"type": "error", "error": error}, headers=headers or {})


class FakeAPI:
    """Answers requests from a list and keeps every request body."""

    def __init__(self, *replies) -> None:
        self.replies = list(replies)
        self.bodies: list[dict] = []
        self.headers: list[dict] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        self.headers.append(dict(request.headers))
        item = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(item, BaseException):
            raise item
        return item if isinstance(item, httpx2.Response) else httpx2.Response(200, json=item)

    def client(self) -> Anthropic:
        return Anthropic(api_key="k", http_client=DefaultHttpxClient(transport=httpx2.MockTransport(self)))


def claude(api: FakeAPI, model: str = HAIKU, **kwargs) -> ClaudeModel:
    return ClaudeModel(model, client=api.client(), sleep=lambda s: None, **kwargs)


SUBMIT = reply(thinking("s-end"), tool_use("submit_verdict", "t-end", verdict="supported"))


# -- the request ----------------------------------------------------------------


def test_the_request_follows_the_current_api(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    api = FakeAPI(SUBMIT)
    claude(api, effort="low", max_tokens=4096, toolset=env.specs()).respond(
        [Message("system", "rules"), Message("user", "claim")], env.specs())
    body = api.bodies[0]
    assert (body["model"], body["max_tokens"], body["system"]) == (HAIKU, 4096, "rules")
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "claim"}]}]
    assert body["output_config"] == {"effort": "low"} and body["thinking"] == {"type": "adaptive"}
    assert body["cache_control"] == {"type": "ephemeral"}
    assert {t["name"] for t in body["tools"]} == {t.name for t in env.specs()}
    assert all("input_schema" in t for t in body["tools"])
    # Each of these is a 400 on at least one of the three models.
    assert not {"temperature", "top_p", "top_k", "tool_choice", "fallbacks"} & set(body)


def test_the_key_goes_only_to_anthropic_and_never_into_a_repr(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example")
    model = ClaudeModel(HAIKU)
    assert str(model.client.base_url).startswith("https://api.anthropic.com")
    assert "secret" not in repr(model)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.chdir(tmp_path)  # no .env here
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        ClaudeModel(HAIKU)


# -- the conversation -------------------------------------------------------------


def test_parallel_results_share_one_user_message_and_errors_are_marked(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    api = FakeAPI(reply(thinking("s1"), tool_use("list_tables", "a"), tool_use("query", "b", sql="DROP TABLE x")), SUBMIT)
    run_episode(tasks(1)[0], env, claude(api, toolset=env.specs()), ReactScaffold(), step_budget=4, run_id="r", config_hash="h")
    assistant, results = api.bodies[1]["messages"][-2:]
    assert assistant["content"][0] == thinking("s1")
    assert [(b["type"], b["tool_use_id"], b.get("is_error", False)) for b in results["content"]] == [
        ("tool_result", "a", False), ("tool_result", "b", True)]


def assert_append_only(bodies: list[dict]) -> None:
    """What the API's history check enforces: the same system prompt and tools, and
    everything before each thinking block exactly as it was when that block was made."""
    for before, after in zip(bodies, bodies[1:]):
        assert after["system"] == before["system"] and after["tools"] == before["tools"]
        for index, message in enumerate(after["messages"]):
            if message["role"] == "assistant" and any(b["type"] == "thinking" for b in message["content"]):
                made_by = [b for b in bodies if b["messages"] == after["messages"][:index]]
                assert made_by, f"the history before message {index} was never sent in this form"


def test_the_forced_final_turns_keep_the_tools_and_history_unchanged(tmp_path) -> None:
    """Out of steps, the loop offers only submit_verdict. Sending that shorter list
    would invalidate every earlier thinking block: a 400 on Opus and Sonnet 5.6."""
    env = make_env(tmp_path / "b.duckdb")
    api = FakeAPI(reply(thinking("s1"), tool_use("list_tables", "a")), reply(thinking("s2"), tool_use("list_tables", "b")),
                  reply(thinking("s3"), {"type": "text", "text": "Let me look once more."}, stop="end_turn"), SUBMIT)
    out = run_episode(tasks(1)[0], env, claude(api, OPUS, toolset=env.specs()), ReactScaffold(),
                      step_budget=2, run_id="r", config_hash="h")
    assert out.termination == Termination.SUBMITTED and len(api.bodies) == 4
    assert_append_only(api.bodies)
    assert api.bodies[2]["messages"][-1]["content"][-1]["text"].startswith("You are out of steps")


def test_a_tool_called_out_of_turn_is_refused_by_the_loop(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    api = FakeAPI(reply(tool_use("list_tables", "a")), reply(tool_use("query", "b", sql="SELECT 1")), SUBMIT)
    out = run_episode(tasks(1)[0], env, claude(api, toolset=env.specs()), ReactScaffold(), step_budget=1, run_id="r", config_hash="h")
    assert [c.error_class for c in out.tool_calls] == [None, "tool_not_offered", None]


# -- how a turn can end --------------------------------------------------------------


def test_a_tool_call_cut_off_by_the_output_limit_never_runs(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    api = FakeAPI(reply(thinking("s1"), tool_use("submit_verdict", "a", verdict="supported"), stop="max_tokens"), SUBMIT)
    out = run_episode(tasks(1)[0], env, claude(api, toolset=env.specs()), ReactScaffold(), step_budget=4, run_id="r", config_hash="h")
    assert [c.finish_reason for c in out.llm_calls] == ["length", "tool_calls"] and len(out.tool_calls) == 1
    # Nothing usable was left of that turn, so it is not replayed; the nudge joins the opening message.
    assert [m["role"] for m in api.bodies[1]["messages"]] == ["user"]
    assert len(api.bodies[1]["messages"][0]["content"]) == 2


def test_a_refusal_ends_the_episode_as_its_own_outcome(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    api = FakeAPI(reply(stop="refusal", stop_details={"type": "refusal", "category": "cyber", "explanation": None}))
    out = run_episode(tasks(1)[0], env, claude(api, toolset=env.specs()), ReactScaffold(), step_budget=4, run_id="r", config_hash="h")
    assert out.termination == Termination.REFUSED and out.scorable and out.verdict is None
    assert len(api.bodies) == 1 and out.total_cost_usd > 0


# -- errors --------------------------------------------------------------------------


@pytest.mark.parametrize("failure,kind", [
    (api_error(529, "overloaded_error", "Overloaded"), "transient"),
    (api_error(500, "api_error", "Internal"), "transient"),
    (api_error(429, "rate_limit_error", "slow down", headers={"retry-after": "7"}), "transient"),
    (api_error(429, "rate_limit_error", "limits", code="enforced_spend_limit_reached"), "quota_exhausted"),
    (api_error(402, "billing_error", "Payment problem"), "quota_exhausted"),
    (api_error(400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API."), "quota_exhausted"),
    (api_error(400, "invalid_request_error", "You have reached your specified API usage limits. You will regain access on"), "quota_exhausted"),
    (api_error(400, "invalid_request_error", "max_tokens: Field required"), "request_rejected"),
    (api_error(401, "authentication_error", "invalid x-api-key"), "request_rejected"),
    (httpx2.ConnectError("no route"), "transient"),
    (httpx2.ReadTimeout("slow"), "transient"),
])
def test_failures_are_classified(failure, kind) -> None:
    with pytest.raises(ProviderError) as info:
        claude(FakeAPI(failure), max_retries=0).respond([Message("user", "u")], [])
    assert info.value.kind == kind


def test_a_rate_limit_waits_as_long_as_the_provider_asks() -> None:
    waits = []
    api = FakeAPI(api_error(429, "rate_limit_error", "slow down", headers={"retry-after": "7"}), reply({"type": "text", "text": "hi"}, stop="end_turn"))
    model = ClaudeModel(HAIKU, client=api.client(), sleep=waits.append)
    assert model.respond([Message("user", "u")], []).content == "hi" and waits == [7.0]
    assert len(api.bodies) == 2  # one retry, ours: the SDK's own are off, so every attempt is logged


# -- usage, cost and the two ledgers -----------------------------------------------------


def test_usage_and_cost_are_reported_per_call() -> None:
    response = claude(FakeAPI(SUBMIT)).respond([Message("user", "u")], [])
    assert (response.tokens_in, response.tokens_out) == (1_210, 50)
    assert response.cost_usd == pytest.approx((10 * 0.10 + 200 * 0.125 + 1_000 * 0.01 + 50 * 0.50) / 1e6)


def test_thinking_blocks_survive_the_response_cache(tmp_path) -> None:
    api = FakeAPI(SUBMIT)
    cache = ResponseCache(tmp_path / "c.sqlite")
    model = CachedModel(claude(api), cache, {"model": HAIKU})
    fresh, hit = (model.respond([Message("user", "u")], []) for _ in range(2))
    assert hit.cached and hit.provider_content == fresh.provider_content == tuple(SUBMIT["content"])
    assert len(api.bodies) == 1


def test_provider_content_joins_the_cache_key_only_when_there_is_some() -> None:
    plain = Message("assistant", "hi")
    assert "provider_content" not in plain.canonical()  # other providers' keys do not move
    keys = {cache_key({}, [Message("assistant", "hi", provider_content=c)], [], None, None)
            for c in ((), (thinking("a"),), (thinking("b"),))}
    assert len(keys) == 3


def stack(tmp_path: Path, api: FakeAPI, *, cap: float, model: str = HAIKU, env):
    log, ledger = JsonlLog(tmp_path / "out" / "requests.jsonl"), SpendLedger(tmp_path / "s.sqlite", cap_usd=cap)
    adapter = claude(api, model, toolset=env.specs(), max_retries=1)
    adapter.post_message = instrument(adapter.post_message, log=log, provider="anthropic", model=model,
                                      spend=SpendMeter(ledger, model, "demo"))
    return CachedModel(adapter, ResponseCache(tmp_path / "c.sqlite"), {"model": model}), log, ledger


def test_the_request_log_and_the_ledger_agree(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    model, log, ledger = stack(tmp_path, FakeAPI(reply(tool_use("list_tables", "a")), SUBMIT), cap=1.0, env=env)
    out = run(identity(), tasks(1), model=model, env=env, scaffold=ReactScaffold(), out_dir=tmp_path / "out")
    records = list(log.read())
    assert out.complete and [r["outcome"] for r in records] == ["ok", "ok"]
    assert records[0]["tokens_in"] == 1_210 and records[0]["cache_read_tokens"] == 1_000
    assert ledger.spent() == pytest.approx(sum(r["cost_usd"] for r in records)) and ledger.spent() > 0


def test_a_spent_budget_stops_the_run_before_anything_is_sent(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    api = FakeAPI(SUBMIT)
    model, log, _ = stack(tmp_path, api, cap=0.001, model=OPUS, env=env)
    out = run(identity(), tasks(3), model=model, env=env, scaffold=ReactScaffold(), out_dir=tmp_path / "out")
    assert "dollar cap" in out.stopped and out.scorable == 0 and not out.gave_up
    assert api.bodies == [] and [r["outcome"] for r in log.read()] == ["not_sent"]


@pytest.mark.parametrize("failure,held", [
    (api_error(529, "overloaded_error", "Overloaded"), False),  # an error answer is not billed
    (httpx2.ConnectError("no route"), False),                   # never reached the API
    (httpx2.ReadTimeout("slow"), True),                         # may have finished, and been billed, without us
])
def test_only_a_request_that_may_have_been_billed_stays_on_the_ledger(tmp_path, failure, held) -> None:
    env = make_env(tmp_path / "b.duckdb")
    model, _, ledger = stack(tmp_path, FakeAPI(failure), cap=1.0, env=env)
    with pytest.raises(ProviderError):
        model.respond([Message("user", "u")], [])
    assert (ledger.spent() > 0) == held


def test_single_shot_declares_only_the_verdict_tool(tmp_path) -> None:
    env = make_env(tmp_path / "b.duckdb")
    api, scaffold = FakeAPI(SUBMIT), SingleShotScaffold()
    toolset = env.specs(scaffold.tools_for_step(0, 1, env))
    run_episode(tasks(1)[0], env, claude(api, toolset=toolset), scaffold, step_budget=1, run_id="r", config_hash="h")
    assert [t["name"] for t in api.bodies[0]["tools"]] == ["submit_verdict"]


def test_a_history_from_another_adapter_is_rebuilt_from_its_text_and_calls() -> None:
    api = FakeAPI(SUBMIT)
    history = [Message("user", "u"), Message("assistant", "look", tool_calls=(ToolRequest("a", "list_tables", {}),)),
               Message("tool", "[]", tool_call_id="a", name="list_tables")]
    claude(api).respond(history, [])
    assert api.bodies[0]["messages"][1]["content"] == [{"type": "text", "text": "look"}, tool_use("list_tables", "a")]
