"""The response cache: write-through, keyed on everything the model sees."""

from __future__ import annotations

from dataclasses import replace

import pytest

from env.loop import Message, ModelResponse, ToolRequest
from env.models import ScriptedModel
from env.tools import ToolSpec
from harness.cache import CURRENT_KEY, CachedModel, ResponseCache, cache_key

IDENTITY = {"provider": "openrouter", "model": "m:free", "temperature": 0.0}
MESSAGES = [Message("system", "s"), Message("user", "u")]
TOOLS = [ToolSpec("query", "Run one query.", {"type": "object", "properties": {"sql": {"type": "string"}}})]
RESPONSE = ModelResponse(
    tool_calls=(ToolRequest("c1", "query", {"sql": "SELECT 1", "nested": {"a": [1, 2]}}),),
    model="m", tokens_in=10, tokens_out=2, response_id="gen-1", finish_reason="tool_calls",
)


@pytest.fixture
def cache(tmp_path):
    c = ResponseCache(tmp_path / "responses.sqlite")
    yield c
    c.close()


def test_a_miss_calls_the_model_and_a_hit_does_not(cache) -> None:
    inner = ScriptedModel([RESPONSE])
    model = CachedModel(inner, cache, IDENTITY)
    first = model.respond(MESSAGES, TOOLS)
    second = model.respond(MESSAGES, TOOLS)
    assert len(inner.seen) == 1
    assert first.cached is False and second.cached is True
    assert replace(second, cached=False) == first
    assert (model.hits, model.misses) == (1, 1)


def test_entries_survive_reopening(tmp_path) -> None:
    path = tmp_path / "responses.sqlite"
    first = ResponseCache(path)
    CachedModel(ScriptedModel([RESPONSE]), first, IDENTITY).respond(MESSAGES, TOOLS)
    first.close()
    second, inner = ResponseCache(path), ScriptedModel([])
    assert CachedModel(inner, second, IDENTITY).respond(MESSAGES, TOOLS).cached and not inner.seen
    second.close()


@pytest.mark.parametrize("change", ["identity", "messages", "tools", "tool_choice"])
def test_the_key_changes_with_every_input(change) -> None:
    base = dict(identity=IDENTITY, messages=MESSAGES, tools=TOOLS, tool_choice=None, replicate_index=None)
    changed = dict(base)
    changed[change] = {
        "identity": {**IDENTITY, "temperature": 0.7},
        "messages": MESSAGES + [Message("user", "more")],
        "tools": [ToolSpec("query", "Run one query. Capped.", TOOLS[0].parameters)],
        "tool_choice": "required",
    }[change]
    assert cache_key(**base) != cache_key(**changed)


def test_replicate_index_separates_entries(cache) -> None:
    inner = ScriptedModel([RESPONSE, replace(RESPONSE, response_id="gen-2")])
    CachedModel(inner, cache, IDENTITY, replicate_index=0).respond(MESSAGES, TOOLS)
    CachedModel(inner, cache, IDENTITY, replicate_index=1).respond(MESSAGES, TOOLS)
    assert len(inner.seen) == 2 and len(cache) == 2


def test_the_first_write_wins(cache) -> None:
    cache.put("k", RESPONSE)
    cache.put("k", replace(RESPONSE, response_id="other"))
    assert cache.get("k").response_id == "gen-1"


def test_the_inner_model_sees_the_key_in_flight(cache) -> None:
    seen = []

    class Spy:
        def respond(self, messages, tools, tool_choice=None):
            seen.append(CURRENT_KEY.get())
            return RESPONSE

    CachedModel(Spy(), cache, IDENTITY).respond(MESSAGES, TOOLS)
    assert seen == [cache_key(IDENTITY, MESSAGES, TOOLS, None, None)]
    assert CURRENT_KEY.get() is None


def test_two_processes_can_share_the_cache(tmp_path) -> None:
    """Stage 3 (local) and Stage 4 (hosted) run as separate processes on one file."""
    a, b = ResponseCache(tmp_path / "r.sqlite"), ResponseCache(tmp_path / "r.sqlite")
    a.put("k1", RESPONSE)
    b.put("k2", RESPONSE)
    assert a.get("k2") is not None and b.get("k1") is not None
    a.close()
    b.close()
