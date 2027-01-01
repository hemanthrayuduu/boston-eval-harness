"""The request log: every HTTP request, classified, tied to its cache key."""

from __future__ import annotations

import pytest

from harness.cache import CURRENT_KEY
from harness.errors import ProviderError
from harness.quota import Limits, QuotaGate
from harness.runlog import JsonlLog, duplicate_fetches, instrument, truncate_torn_tail

OK = {"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


def replaying(*replies):
    queue = list(replies)

    def post(url, payload, *rest):
        reply = queue.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    return post


def test_truncate_torn_tail(tmp_path) -> None:
    path = tmp_path / "x.jsonl"
    path.write_text('{"a":1}\n{"b":')
    assert truncate_torn_tail(path) and path.read_text() == '{"a":1}\n'
    assert not truncate_torn_tail(path)


def test_read_drops_only_a_torn_final_line(tmp_path) -> None:
    path = tmp_path / "x.jsonl"
    path.write_text('{"a":1}\n{"b":')
    assert list(JsonlLog(path).read()) == [{"a": 1}]
    path.write_text('{"a":1}\n{"b":\n{"c":3}\n')
    with pytest.raises(ValueError):
        list(JsonlLog(path).read())


def test_ok_and_failed_requests_are_logged(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    wrapped = instrument(replaying(ProviderError("HTTP 503: overloaded", status=503), OK), log=log, provider="openrouter", model="m")
    with pytest.raises(ProviderError):
        wrapped("u", {"messages": []}, {}, 1.0)
    wrapped("u", {"messages": []}, {}, 1.0)
    first, second = log.read()
    assert (first["outcome"], first["status"], first["error_class"]) == ("error", 503, "infra:transient")
    assert "overloaded" in first["body_head"]
    assert (second["outcome"], second["tokens_in"], second["tokens_out"]) == ("ok", 7, 3)


def test_an_embedded_error_and_a_missing_choices_are_errors(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    wrapped = instrument(replaying({"error": {"code": 502, "message": "upstream"}}, {"id": "x"}), log=log, provider="openrouter", model="m")
    wrapped("u", {}, {}, 1.0)
    wrapped("u", {}, {}, 1.0)
    embedded, empty = log.read()
    assert (embedded["outcome"], embedded["error_class"]) == ("error", "infra:transient")
    assert (empty["outcome"], empty["error_class"]) == ("error", "infra:provider_malformed")


def test_only_a_request_with_no_answer_goes_back_to_the_day(tmp_path) -> None:
    gate = QuotaGate(Limits(rpd=10), tmp_path / "q.json")
    for failure, left in [(ProviderError("temporarily rate-limited upstream", status=429), 10), (ProviderError("bad gateway", status=502), 10),
                          (ProviderError("transport failure: read timed out", transient=True), 9)]:
        def post(*_, failure=failure):
            raise failure

        with pytest.raises(ProviderError):
            instrument(post, log=JsonlLog(tmp_path / "r.jsonl"), provider="openrouter", model="m:free", gate=gate)("u", {}, {}, 1.0)
        assert gate.left_today() == left


def test_a_gate_refusal_is_logged_and_never_sent(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    sent = []
    wrapped = instrument(lambda *a: sent.append(a), log=log, provider="groq", model="m",
                         gate=QuotaGate(Limits(tpm=1), tmp_path / "q.json"))
    with pytest.raises(ProviderError):
        wrapped("u", {"messages": ["x" * 100]}, {}, 1.0)
    assert not sent
    assert next(log.read())["outcome"] == "not_sent"


def test_the_cache_key_in_flight_is_logged(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    token = CURRENT_KEY.set("k1")
    try:
        instrument(replaying(OK), log=log, provider="openrouter", model="m")("u", {}, {}, 1.0)
    finally:
        CURRENT_KEY.reset(token)
    assert next(log.read())["cache_key"] == "k1"


def test_the_ollama_signature_works(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    reply = {"message": {"content": ""}, "prompt_eval_count": 5, "eval_count": 1}
    instrument(lambda url, payload, timeout: reply, log=log, provider="ollama", model="llama3.2:3b")("u", {}, 30.0)
    record = next(log.read())
    assert (record["outcome"], record["tokens_in"], record["tokens_out"]) == ("ok", 5, 1)


def test_empty_choices_is_malformed_not_ok(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    instrument(replaying({"choices": []}), log=log, provider="openrouter", model="m")("u", {}, {}, 1.0)
    record = next(log.read())
    assert (record["outcome"], record["error_class"]) == ("error", "infra:provider_malformed")


def test_duplicate_fetches_count_only_successful_requests(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    for key, outcome in (("k1", "ok"), ("k1", "ok"), ("k2", "error"), ("k2", "ok"), (None, "ok"), (None, "ok")):
        log.write({"cache_key": key, "outcome": outcome})
    assert duplicate_fetches(tmp_path / "requests.jsonl") == {"k1": 2}
