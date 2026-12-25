"""Claude, through the official Anthropic SDK.

Four things here differ from the OpenAI-compatible adapter, and each is a rule of
the API, not a preference:

* **Thinking is replayed exactly.** Every response carries signed ``thinking``
  blocks that must go back unchanged, so the raw blocks travel with the
  conversation (``Message.provider_content``) and through the response cache.
* **The conversation is append-only, tools included.** A thinking block is valid
  only while the system prompt, the tools and all earlier messages stay as they
  were; otherwise Opus and Sonnet 5.6 answer 400. The loop narrows its offer to
  ``submit_verdict`` on the final turns, so this adapter declares ``toolset`` on
  every request and leaves the narrowing to the loop, which refuses any other tool.
* **A tool call is never forced.** Opus and Sonnet 5.6 reject a forced
  ``tool_choice``. Haiku 5.5 allows one, but the three are treated alike: the
  loop's own message ("Call submit_verdict now") does the asking.
* **No temperature.** These models reject it. ``effort`` is the control.

Server-side refusal fallbacks are left off on purpose: they answer with a different
model, and the model is what is being measured.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from env.loop import Message, ModelResponse, ToolRequest
from env.models import _api_key, with_retries
from env.tools import ToolSpec
from harness.budget import cost_usd
from harness.errors import ProviderError

__all__ = ["ClaudeModel"]

BASE_URL = "https://api.anthropic.com"

# To the names the other adapters report, so the report can count them together.
_FINISH = {"tool_use": "tool_calls", "end_turn": "stop", "max_tokens": "length"}


def _provider_error(err: Exception) -> ProviderError:
    """An SDK exception in the harness's terms, noting whether it may have been billed."""
    import anthropic
    import httpx2

    if isinstance(err, anthropic.APIStatusError):
        retry_after = err.response.headers.get("retry-after", "")
        kind = None  # classify_provider_failure reads the status and the body
        if err.error_code == "enforced_spend_limit_reached":
            kind = "quota_exhausted"  # a 429 that no amount of waiting clears
        return ProviderError(
            f"HTTP {err.status_code} {err.type or ''}: {err.api_message or err.message}"[:500],
            status=err.status_code, kind=kind, may_be_billed=False,
            retry_after=float(retry_after) if retry_after.replace(".", "", 1).isdigit() else None,
        )
    if isinstance(err, anthropic.APIConnectionError):  # timeouts included
        never_sent = isinstance(err.__cause__, (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout))
        return ProviderError(f"transport failure: {err} ({type(err.__cause__).__name__})", transient=True, may_be_billed=not never_sent)
    return ProviderError(f"unusable response: {err}"[:500], kind="provider_malformed", may_be_billed=True)


@dataclass
class ClaudeModel:
    model: str
    effort: str = "medium"
    """How much the model thinks and writes. Always sent: the default differs by model."""
    max_tokens: int = 8192
    """Thinking counts toward this, even though its text is not returned."""
    toolset: Sequence[ToolSpec] = ()
    """The tools every request declares. Unset, whatever the loop offers that turn."""
    timeout_s: float = 600.0
    max_retries: int = 4
    client: Any = field(default=None, repr=False)
    post_message: Callable[[str, dict[str, Any], float], dict[str, Any]] | None = field(default=None, repr=False)
    """Sends one request. ``harness.runlog.instrument`` wraps it, so every attempt is
    logged and charged; the SDK's own silent retries are off for the same reason."""
    sleep: Callable[[float], None] = time.sleep

    def __post_init__(self) -> None:
        if self.client is None:
            from anthropic import Anthropic

            key = _api_key("ANTHROPIC_API_KEY")
            if not key:
                raise ValueError("no API key: set ANTHROPIC_API_KEY in the environment or in .env")
            # base_url is explicit so that a stray ANTHROPIC_BASE_URL cannot redirect the key.
            self.client = Anthropic(api_key=key, base_url=BASE_URL)
        self.client = self.client.with_options(max_retries=0)
        if self.post_message is None:
            self.post_message = self._send

    def _send(self, url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        import anthropic

        try:
            return self.client.messages.create(**payload, timeout=timeout).to_dict(mode="json")
        except anthropic.AnthropicError as err:
            raise _provider_error(err) from err

    @staticmethod
    def _messages(messages: Sequence[Message]) -> tuple[str, list[dict[str, Any]]]:
        """The system prompt, and strictly alternating user and assistant turns."""
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                continue
            if m.role == "assistant":
                blocks = list(m.provider_content) or [
                    *([{"type": "text", "text": m.content}] if m.content else []),
                    *({"type": "tool_use", "id": t.id, "name": t.name, "input": t.arguments} for t in m.tool_calls),
                ]
                # A turn with no text and no call (cut off while thinking, or empty)
                # says nothing and is not a valid turn to send back. It never was
                # sent, so leaving it out does not change the history.
                if not any(b["type"] in ("text", "tool_use") for b in blocks):
                    continue
            elif m.role == "tool":
                blocks = [{"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content,
                           **({"is_error": True} if m.is_error else {})}]
            else:
                blocks = [{"type": "text", "text": m.content}]
            role = "assistant" if m.role == "assistant" else "user"
            if out and out[-1]["role"] == role:
                out[-1]["content"].extend(blocks)  # every result of a parallel call belongs in one message
            else:
                out.append({"role": role, "content": blocks})
        return system, out

    def respond(self, messages: Sequence[Message], tools: Sequence[ToolSpec], tool_choice: str | None = None) -> ModelResponse:
        system, turns = self._messages(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": turns,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort},
            "cache_control": {"type": "ephemeral"},
        }
        if system:
            payload["system"] = system
        declared = self.toolset or tools
        if declared:
            payload["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in declared]

        data = with_retries(lambda: self.post_message(f"{BASE_URL}/v1/messages", payload, self.timeout_s),
                            max_retries=self.max_retries, sleep=self.sleep)

        stop, blocks = data.get("stop_reason"), data.get("content")
        if stop is None or not isinstance(blocks, list):
            raise ProviderError(f"response has no stop reason or content: {data}"[:500], kind="provider_malformed")
        if stop != "tool_use":
            # Cut off or declined partway: a call in this turn may be incomplete and must not run.
            blocks = [b for b in blocks if b["type"] != "tool_use"]
        usage = data.get("usage") or {}
        return ModelResponse(
            content="".join(b["text"] for b in blocks if b["type"] == "text"),
            tool_calls=tuple(ToolRequest(b["id"], b["name"], dict(b["input"])) for b in blocks if b["type"] == "tool_use"),
            model=data.get("model", self.model),
            tokens_in=sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
            tokens_out=int(usage.get("output_tokens") or 0),
            cost_usd=cost_usd(self.model, usage),
            response_id=data.get("id"),
            finish_reason=_FINISH.get(stop, stop),
            provider_content=tuple(blocks),
        )
