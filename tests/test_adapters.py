"""Provider presets and the local adapter's context handling."""

from __future__ import annotations

import pytest

from env.loop import Message
from env.models import OllamaModel, OpenAICompatibleModel, ProviderError, estimate_tokens


def test_huggingface_preset_reads_hf_token(monkeypatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf_test")
    model = OpenAICompatibleModel("openai/gpt-oss-120b:cerebras", provider="huggingface")
    assert model.base_url == "https://router.huggingface.co/v1"
    assert model.api_key == "hf_test"


def test_huggingface_without_a_token_is_a_clear_error(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here
    with pytest.raises(ValueError, match="HF_TOKEN"):
        OpenAICompatibleModel("openai/gpt-oss-120b", provider="huggingface")


def test_ollama_sends_num_ctx_and_reads_done_reason() -> None:
    sent = {}

    def fake(url, payload, timeout):
        sent.update(payload)
        return {"model": "llama3.2:3b", "message": {"content": "hi"}, "done_reason": "length"}

    response = OllamaModel("llama3.2:3b", num_ctx=16384, post_json=fake).respond([Message("user", "u")], [])
    assert sent["options"]["num_ctx"] == 16384
    assert response.finish_reason == "length"


def test_ollama_refuses_a_prompt_it_would_truncate_silently() -> None:
    calls = []
    model = OllamaModel("llama3.2:3b", num_ctx=1000, post_json=lambda *a: calls.append(a))
    with pytest.raises(ProviderError) as info:
        model.respond([Message("user", "x" * 5000)], [])
    assert info.value.kind == "request_rejected" and not calls


def test_estimate_is_about_four_characters_a_token() -> None:
    assert estimate_tokens({"a": "x" * 400}) == len('{"a":"' + "x" * 400 + '"}') // 4
