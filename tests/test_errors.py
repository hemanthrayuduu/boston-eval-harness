"""The error taxonomy: provider failures and exceptions get a named class."""

from __future__ import annotations

import json

import pytest
import requests

from env.loop import Message
from harness.errors import ProviderError, classify_exception, classify_provider_failure


@pytest.mark.parametrize("status,message,kind", [
    (429, "HTTP 429: Rate limit exceeded: limit_rpm/qwen. Retry shortly.", "transient"),
    (429, 'HTTP 429: {"error":{"message":"Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day"}}', "quota_exhausted"),
    (429, "HTTP 429: Rate limit reached for model `openai/gpt-oss-20b` on tokens per day (TPD): Limit 200000, Used 199500, Requested 4100.", "quota_exhausted"),
    (429, "HTTP 429: Rate limit reached for model `openai/gpt-oss-20b` on tokens per minute (TPM): Limit 8000, Used 6000, Requested 2500. Please try again in 3.7s.", "transient"),
    (413, "HTTP 413: Request too large for model `openai/gpt-oss-20b` on tokens per minute (TPM): Limit 8000, Requested 9100.", "request_rejected"),
    (402, "HTTP 402: You have exceeded your monthly included credits for Inference Providers.", "quota_exhausted"),
    (503, "HTTP 503: provider overloaded", "transient"),
    (401, "HTTP 401: bad key", "request_rejected"),
    (None, "provider error: {'message': 'something odd'}", "request_rejected"),
])
def test_provider_failures_are_classified(status, message, kind) -> None:
    assert classify_provider_failure(status, message) == kind


def test_transport_failures_are_transient() -> None:
    assert classify_provider_failure(None, "read timed out", transient=True) == "transient"


def test_only_transient_errors_are_retryable() -> None:
    assert ProviderError("HTTP 503", status=503).retryable
    assert not ProviderError("HTTP 402: exceeded your monthly included credits", status=402).retryable
    assert not ProviderError("garbage", kind="provider_malformed").retryable


@pytest.mark.parametrize("err,expected", [
    (ProviderError("HTTP 503", status=503), "infra:transient"),
    (requests.ConnectionError("refused"), "infra:transient"),
    (ConnectionError("provider down"), "infra:transient"),
    (json.JSONDecodeError("bad", "doc", 0), "infra:provider_malformed"),
    (KeyError("choices"), "unknown:KeyError"),
])
def test_exceptions_are_classified(err, expected) -> None:
    assert classify_exception(err) == expected


def test_an_http_error_is_classified_by_its_status() -> None:
    response = requests.Response()
    response.status_code = 402
    assert classify_exception(requests.HTTPError("402 Client Error", response=response)) == "infra:quota_exhausted"


class TestOpenAICompatibleHardening:
    def model(self, poster):
        from env.models import OpenAICompatibleModel

        return OpenAICompatibleModel("m:free", provider="openrouter", api_key="k", post_chat=poster, sleep=lambda s: None)

    def test_an_exhausted_quota_is_not_retried(self) -> None:
        calls = []

        def poster(url, payload, headers, timeout):
            calls.append(1)
            raise ProviderError("HTTP 429: Rate limit exceeded: free-models-per-day", status=429)

        with pytest.raises(ProviderError) as info:
            self.model(poster).respond([Message("user", "u")], [])
        assert info.value.kind == "quota_exhausted" and len(calls) == 1

    def test_a_reply_that_breaks_off_halfway_is_asked_for_again(self, monkeypatch) -> None:
        from env.models import OpenAICompatibleModel

        body = {"choices": [{"message": {"content": "hello"}}]}
        answers = iter([requests.exceptions.ChunkedEncodingError("Response ended prematurely"), body])

        def post(url, **sent):
            if isinstance(answer := next(answers), Exception):
                raise answer
            response = requests.Response()
            response.status_code, response._content = 200, json.dumps(answer).encode()
            return response

        monkeypatch.setattr("requests.post", post)
        model = OpenAICompatibleModel("m:free", provider="openrouter", api_key="k", sleep=lambda s: None)
        assert model.respond([Message("user", "u")], []).content == "hello"

    def test_an_embedded_quota_error_is_not_retried(self) -> None:
        calls = []

        def poster(url, payload, headers, timeout):
            calls.append(1)
            return {"error": {"code": 429, "message": "Rate limit exceeded: free-models-per-day"}}

        with pytest.raises(ProviderError) as info:
            self.model(poster).respond([Message("user", "u")], [])
        assert info.value.kind == "quota_exhausted" and len(calls) == 1

    def test_a_response_with_no_choices_is_malformed_not_a_silent_empty_turn(self) -> None:
        with pytest.raises(ProviderError) as info:
            self.model(lambda *a: {"id": "x"}).respond([Message("user", "u")], [])
        assert info.value.kind == "provider_malformed"
