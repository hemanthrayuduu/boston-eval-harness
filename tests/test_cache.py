"""The response cache: write-through, keyed on everything the model sees."""

from __future__ import annotations

import json
import subprocess
import sys
import time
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


def test_a_saved_reply_keeps_the_order_of_its_arguments(cache) -> None:
    """A tool may build its query in that order: OpenContext lists columns as the AI named
    them. Sorted arguments got another reply, and the rerun went another way."""
    arguments = {"table": "t", "metrics": {"rows": "count(*)", "buildings": "count(distinct address)"}}
    block = {"type": "tool_use", "id": "c1", "name": "count", "input": arguments}
    cache.put("k", replace(RESPONSE, tool_calls=(ToolRequest("c1", "count", arguments),), provider_content=(block,)))
    saved = cache.get("k")
    assert json.dumps(saved.tool_calls[0].arguments) == json.dumps(arguments)
    assert json.dumps(saved.provider_content[0]) == json.dumps(block)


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

    CHILD_CODE = """
import json
import sys
import time
from pathlib import Path
from env.loop import ModelResponse, ToolRequest
from harness.cache import ResponseCache

path, key, start_at = Path(sys.argv[1]), sys.argv[2], float(sys.argv[3])
time.sleep(max(0, start_at - time.time()))

cache = ResponseCache(path)
response_json = json.loads(sys.argv[4])
response = ModelResponse(**response_json)
cache.put(key, response)

# Retry getting the other key for up to 3 seconds
other_key = "a" if key == "b" else "b"
deadline = time.time() + 3.0
while time.time() < deadline:
    result = cache.get(other_key)
    if result is not None:
        break
    time.sleep(0.1)

cache.close()
sys.exit(0 if result is not None else 1)
"""

    response_json = json.dumps({
        "content": "",
        "tool_calls": [{"id": "c1", "name": "query", "arguments": {"sql": "SELECT 1"}}],
        "model": "m",
        "tokens_in": 10,
        "tokens_out": 2,
        "cost_usd": 0.0,
        "response_id": None,
        "provider_fingerprint": None,
        "cached": False,
        "finish_reason": "tool_calls",
    })

    for trial in range(3):
        path = tmp_path / f"cache_{trial}.sqlite"
        start_at = time.time() + 1.0

        proc_a = subprocess.Popen(
            [sys.executable, "-c", CHILD_CODE, str(path), "a", str(start_at), response_json],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        proc_b = subprocess.Popen(
            [sys.executable, "-c", CHILD_CODE, str(path), "b", str(start_at), response_json],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        out_a, err_a = proc_a.communicate()
        out_b, err_b = proc_b.communicate()
        ret_a, ret_b = proc_a.returncode, proc_b.returncode

        assert ret_a == 0, f"Trial {trial}: proc_a failed with {ret_a}, stderr: {err_a}"
        assert ret_b == 0, f"Trial {trial}: proc_b failed with {ret_b}, stderr: {err_b}"

        cache = ResponseCache(path)
        assert cache.get("a") is not None and cache.get("b") is not None
        cache.close()
