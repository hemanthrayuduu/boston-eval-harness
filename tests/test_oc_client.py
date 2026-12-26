"""Talking to a copy of OpenContext: what it says is passed on exactly, and only silence
means it is down."""

from __future__ import annotations

import pytest
import requests

from env.tools import ToolSpec
from opencontext_eval.client import CopyClient, CopyDown, Reply


class Post:
    """``requests.post`` for one fixed reply; keeps what was sent."""

    def __init__(self, payload=None, *, status: int = 200, raw: bytes | None = None, fault: Exception | None = None) -> None:
        self.payload, self.status, self.raw, self.fault = payload, status, raw, fault
        self.sent: list[dict] = []

    def __call__(self, url, *, json, timeout):
        self.sent.append(json)
        if self.fault:
            raise self.fault
        response = requests.Response()
        response.status_code = self.status
        response._content = self.raw if self.raw is not None else __import__("json").dumps(self.payload).encode()
        return response


def result(**fields) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "result": fields}


def test_tools_come_through_exactly_as_listed() -> None:
    schema = {"type": "object", "properties": {"sql": {"type": "string", "description": "PostgreSQL SELECT statement"}}, "required": ["sql"]}
    post = Post(result(tools=[{"name": "ckan__execute_sql", "description": "Execute raw PostgreSQL SELECT query.\n\n⚠️ Advanced users only.", "inputSchema": schema}]))
    assert CopyClient("http://127.0.0.1:8000/mcp", post=post).tools() == (
        ToolSpec("ckan__execute_sql", "Execute raw PostgreSQL SELECT query.\n\n⚠️ Advanced users only.", schema),)
    assert post.sent[0]["method"] == "tools/list"


def test_a_reply_is_passed_on_word_for_word() -> None:
    text = "Found 5 dataset(s) in Boston's open data portal:\n\n1. Trées\n" + "x" * 50_000
    post = Post(result(content=[{"type": "text", "text": text}]))
    assert CopyClient("u", post=post).call("ckan__search_datasets", {"query": "trees"}) == Reply(True, text)
    assert post.sent[0]["method"] == "tools/call"
    assert post.sent[0]["params"] == {"name": "ckan__search_datasets", "arguments": {"query": "trees"}}


def test_a_failed_call_is_a_reply_not_a_crash() -> None:
    post = Post(result(content=[{"type": "text", "text": "Error: no such column (HTTP 409)"}], isError=True, error="no such column"))
    assert CopyClient("u", post=post).call("ckan__execute_sql", {"sql": "x"}) == Reply(False, "Error: no such column (HTTP 409)")


@pytest.mark.parametrize("status", [200, 500])
def test_a_protocol_error_is_a_reply_too(status: int) -> None:
    error = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "Internal error", "data": "Tool 'x' not found"}}
    assert CopyClient("u", post=Post(error, status=status)).call("x", {}) == Reply(False, "Internal error: Tool 'x' not found")


def test_a_protocol_error_without_details_is_just_its_message() -> None:
    error = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "Internal error"}}
    assert CopyClient("u", post=Post(error)).call("x", {}) == Reply(False, "Internal error")


@pytest.mark.parametrize("fault", [requests.ConnectionError("refused"), requests.Timeout("nothing for 400 seconds")])
def test_no_answer_at_all_means_the_copy_is_down(fault: Exception) -> None:
    with pytest.raises(CopyDown):
        CopyClient("u", post=Post(fault=fault)).call("ckan__get_schema", {})


def test_an_answer_that_is_not_the_protocol_means_the_copy_is_down() -> None:
    with pytest.raises(CopyDown, match="502"):
        CopyClient("u", post=Post(raw=b"<html>Bad gateway</html>", status=502)).tools()
