"""Lists and calls the tools of a running copy of OpenContext.

What the copy says is passed on exactly. A failed call is an answer like any other: the
copy is working, and the AI should see what it said. Only when nothing comes back, or
something that isn't the protocol, is the copy itself down (``CopyDown``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import requests

from env.tools import ToolSpec

__all__ = ["CopyClient", "CopyDown", "Reply"]


class CopyDown(Exception):
    """The copy did not answer: it crashed, hung, or was never there."""


@dataclass(frozen=True)
class Reply:
    ok: bool
    text: str
    """Word for word what the copy said, errors included."""


class CopyClient:
    def __init__(self, url: str, *, post: Callable[..., Any] = requests.post, timeout_s: float = 400.0) -> None:
        # A copy may ask the City three times, 120 seconds each, before it answers.
        self.url, self._post, self._timeout_s = url, post, timeout_s

    def tools(self) -> tuple[ToolSpec, ...]:
        listed = self._ask("tools/list", {})["result"]["tools"]
        return tuple(ToolSpec(t["name"], t.get("description", ""), t["inputSchema"]) for t in listed)

    def call(self, name: str, arguments: Mapping[str, Any]) -> Reply:
        answer = self._ask("tools/call", {"name": name, "arguments": dict(arguments)})
        if "error" in answer:
            error = answer["error"]
            return Reply(False, ": ".join(str(part) for part in (error.get("message"), error.get("data")) if part))
        result = answer["result"]
        text = "\n".join(part.get("text", "") for part in result.get("content", []) if part.get("type") == "text")
        return Reply(not result.get("isError", False), text)

    def _ask(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._post(self.url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=self._timeout_s)
        except requests.RequestException as err:
            raise CopyDown(f"no answer to {method}: {type(err).__name__}: {err}") from err
        try:
            answer = response.json()
        except ValueError:
            answer = None
        if not isinstance(answer, dict) or not ("result" in answer or "error" in answer):
            raise CopyDown(f"not an answer to {method}: HTTP {response.status_code}: {response.text[:200]!r}")
        return answer
