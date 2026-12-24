"""The error taxonomy (spec §3.3): every way an episode can fail to produce a
scorable trajectory, named up front so "unexplained" can be counted.

* ``infra:*`` -- the provider or the network. ``transient`` (a per-minute rate
  limit, 5xx, a dropped connection) is retried; ``quota_exhausted`` (a daily cap,
  a spent credit) stops the run; ``request_rejected`` (too large for the tier, a
  4xx) and ``provider_malformed`` (not JSON, no choices) are logged and not
  retried.
* agent errors -- the model's own mistakes. Not here: they are
  ``ToolCall.error_class`` values in the trajectory, and they are scored.
* ``harness:*`` -- an exception from our own code. Always a bug. The runner
  assigns these.
* ``unknown:*`` -- anything else. The shakedown's exit bar is zero of them.

Provider wording is matched by pattern (checked 2026-09-27). That is brittle, so
``requests.jsonl`` keeps the first 500 characters of every error body, and these
patterns get refined from real bodies.

No imports from ``env``: ``env.models`` and ``env.loop`` both import this module.
"""

from __future__ import annotations

import json
import re

__all__ = ["INFRA_KINDS", "ProviderError", "classify_provider_failure", "classify_exception"]

INFRA_KINDS = ("transient", "quota_exhausted", "request_rejected", "provider_malformed")

_QUOTA = re.compile(
    r"per[- ]day|\bRPD\b|\bTPD\b|exceeded your monthly|included credits|insufficient credits|payment required"
    # Claude: prepaid credit gone, and a spend limit set in the Console. Both arrive as a plain 400.
    r"|credit balance is too low|reached your specified (?:workspace )?API usage limits",
    re.IGNORECASE,
)
_TOO_LARGE = re.compile(
    r"request too large|reduce (?:the length|your message)|context length|maximum context|too many tokens|prompt is too long",
    re.IGNORECASE,
)
_RETRYABLE_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504, 529})  # 529: Claude is overloaded


def classify_provider_failure(status: int | None, message: str, transient: bool = False) -> str:
    """Which infra kind a provider failure is. Order matters: a 429 can be a
    per-minute limit (wait and retry) or a daily one (stop), and only the body
    says which."""
    if transient:
        return "transient"
    text = message or ""
    if status == 402 or _QUOTA.search(text):
        return "quota_exhausted"
    if status == 413 or _TOO_LARGE.search(text):
        return "request_rejected"
    if status in _RETRYABLE_STATUS:
        return "transient"
    return "request_rejected"


class ProviderError(Exception):
    def __init__(
        self,
        message: str,
        status: int | None = None,
        retry_after: float | None = None,
        transient: bool = False,
        kind: str | None = None,
        may_be_billed: bool = True,
    ):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.transient = transient
        """A transport failure (timeout, dropped connection): worth retrying."""
        self.may_be_billed = may_be_billed
        """Whether the provider may have done, and charged for, the work anyway: a
        dropped connection says nothing about that. Only the dollar cap reads this."""
        self.kind = kind or classify_provider_failure(status, message, transient)
        if self.kind not in INFRA_KINDS:
            raise ValueError(f"unknown kind {self.kind!r}; have {INFRA_KINDS}")

    @property
    def retryable(self) -> bool:
        return self.kind == "transient"


def classify_exception(err: BaseException) -> str:
    """The error class for an exception raised by a model adapter."""
    if isinstance(err, ProviderError):
        return f"infra:{err.kind}"
    if isinstance(err, json.JSONDecodeError):
        return "infra:provider_malformed"
    try:
        import requests
    except ImportError:  # pragma: no cover - requests is a dependency
        requests = None
    if requests is not None:
        if isinstance(err, requests.HTTPError):
            status = err.response.status_code if err.response is not None else None
            return f"infra:{classify_provider_failure(status, str(err))}"
        if isinstance(err, (requests.ConnectionError, requests.Timeout)):
            return "infra:transient"
    if isinstance(err, (ConnectionError, TimeoutError)):
        return "infra:transient"
    return f"unknown:{type(err).__name__}"
