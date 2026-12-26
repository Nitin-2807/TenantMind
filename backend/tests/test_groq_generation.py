"""Groq as the last answer fallback, after the Gemini models.

No Groq key is available to this test suite, so every Groq call goes through a
recording transport that returns the shapes Groq's OpenAI-compatible API documents.
"""

from __future__ import annotations

import email.message
import io
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

from app.core.config import Settings
from app.rag.generation import (
    GenerationError,
    GenerationProviderUnavailable,
    GroqGenerationProvider,
    ResilientGenerationProvider,
    build_generation_provider,
    build_groq_fallback,
)
from tests.conftest import make_settings
from tests.generation import RecordingTransport, gemini_answer

GROQ_KEY = "gsk_test_groq_key_value_0123456789"
GEMINI_KEY = "AIza-test-gemini-key-value-0123456789"


def groq_answer(content: object, **message: Any) -> bytes:
    """A chat completion body as Groq returns it."""
    return json.dumps(
        {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "model": "openai/gpt-oss-120b",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content, **message},
                    "finish_reason": "stop",
                }
            ],
        }
    ).encode()


def settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "gemini_api_key": GEMINI_KEY,
        "groq_api_key": GROQ_KEY,
        "llm_max_retries": 0,
        "llm_retry_backoff_seconds": 0.0,
    }
    base.update(overrides)
    return make_settings(**base)


def http_error(status: int, body: bytes, headers: dict[str, str] | None = None) -> Any:
    message = email.message.Message()
    for name, value in (headers or {}).items():
        message[name] = value
    return urllib.error.HTTPError(
        "https://example.invalid", status, "error", message, io.BytesIO(body)
    )


class RaisingTransport:
    """Answers each call from a list of responses or exceptions."""

    def __init__(self, *outcomes: object) -> None:
        self._outcomes = list(outcomes)
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> Any:
        self.requests.append(request)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def urls(self) -> list[str]:
        return [request.full_url for request in self.requests]


@pytest.fixture(autouse=True)
def _fresh_cooldowns() -> Any:
    from app.rag.generation import MODEL_COOLDOWNS

    MODEL_COOLDOWNS.clear()
    yield
    MODEL_COOLDOWNS.clear()


class TestTheGroqRequest:
    def test_the_request_is_an_openai_style_chat_completion(self) -> None:
        transport = RecordingTransport((200, groq_answer("Twenty days [1].")))
        provider = GroqGenerationProvider(settings(), transport=transport)

        answer = provider.generate(
            instructions="Answer only from the excerpts.",
            question="How much leave?",
            evidence="[1] Staff accrue twenty days.",
        )

        assert answer == "Twenty days [1]."
        (request,) = transport.requests
        assert request.full_url == "https://api.groq.com/openai/v1/chat/completions"
        assert request.get_method() == "POST"
        assert transport.header(0, "Authorization") == f"Bearer {GROQ_KEY}"
        assert GROQ_KEY not in request.full_url
        body = json.loads(request.data)  # type: ignore[arg-type]
        assert body["model"] == "openai/gpt-oss-120b"
        assert body["temperature"] == 0.0
        assert body["reasoning_effort"] == "low"
        assert body["messages"] == [
            {"role": "system", "content": "Answer only from the excerpts."},
            {
                "role": "user",
                "content": "How much leave?\n\n[1] Staff accrue twenty days.",
            },
        ]

    def test_reasoning_effort_is_sent_only_to_gpt_oss_models(self) -> None:
        transport = RecordingTransport((200, groq_answer("ok")))
        provider = GroqGenerationProvider(
            settings(groq_model="qwen/qwen3.8-27b"), transport=transport
        )
        provider.generate(instructions="i", question="q", evidence="e")

        assert "reasoning_effort" not in json.loads(transport.requests[0].data)  # type: ignore[arg-type]

    def test_the_reasoning_field_is_not_part_of_the_answer(self) -> None:
        transport = RecordingTransport(
            (200, groq_answer("The answer.", reasoning="I think the excerpt says..."))
        )
        provider = GroqGenerationProvider(settings(), transport=transport)

        assert provider.generate(instructions="i", question="q", evidence="e") == (
            "The answer."
        )

    @pytest.mark.parametrize(
        "body",
        [
            b"[]",
            b'{"choices": []}',
            json.dumps({"choices": [{"message": {"content": None}}]}).encode(),
            json.dumps({"choices": [{"message": {"content": "   "}}]}).encode(),
            b"not json",
        ],
    )
    def test_an_unusable_body_is_a_generation_error(self, body: bytes) -> None:
        provider = GroqGenerationProvider(
            settings(), transport=RecordingTransport((200, body))
        )
        with pytest.raises(GenerationError):
            provider.generate(instructions="i", question="q", evidence="e")

    def test_a_rate_limit_carries_its_status_and_retry_after(self) -> None:
        body = json.dumps(
            {"error": {"message": "Rate limit reached", "type": "tokens"}}
        ).encode()
        provider = GroqGenerationProvider(
            settings(),
            transport=RaisingTransport(http_error(429, body, {"retry-after": "7"})),
        )
        with pytest.raises(GenerationProviderUnavailable) as caught:
            provider.generate(instructions="i", question="q", evidence="e")

        assert caught.value.status == 429
        assert caught.value.retry_after == 7.0
        assert "Rate limit reached" in str(caught.value)

    def test_an_echoed_key_is_removed_from_the_message(self) -> None:
        body = json.dumps(
            {"error": {"message": f"Invalid API Key {GROQ_KEY}"}}
        ).encode()
        provider = GroqGenerationProvider(
            settings(), transport=RaisingTransport(http_error(401, body))
        )
        with pytest.raises(GenerationProviderUnavailable) as caught:
            provider.generate(instructions="i", question="q", evidence="e")

        assert GROQ_KEY not in str(caught.value)
        assert caught.value.status == 401

    def test_unreachable_is_reported_by_reason_class(self) -> None:
        provider = GroqGenerationProvider(
            settings(),
            transport=RaisingTransport(urllib.error.URLError(ConnectionRefusedError())),
        )
        with pytest.raises(GenerationProviderUnavailable) as caught:
            provider.generate(instructions="i", question="q", evidence="e")

        assert caught.value.status is None
        assert "ConnectionRefusedError" in str(caught.value)


class TestWhenGroqIsInTheChain:
    def test_it_is_last_after_both_gemini_models(self) -> None:
        provider = build_generation_provider(settings())

        assert isinstance(provider, ResilientGenerationProvider)
        assert provider.model_names == [
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "openai/gpt-oss-120b",
        ]

    @pytest.mark.parametrize(
        "overrides",
        [
            {"groq_api_key": None},
            {"groq_api_key": "  "},
            {"groq_fallback_enabled": False},
            {"groq_model": " "},
        ],
    )
    def test_it_is_left_out_without_a_key_or_when_switched_off(
        self, overrides: dict[str, Any]
    ) -> None:
        assert build_groq_fallback(settings(**overrides)) is None
        provider = build_generation_provider(settings(**overrides))
        assert isinstance(provider, ResilientGenerationProvider)
        assert provider.model_names == ["gemini-3.5-flash", "gemini-3.5-flash-lite"]


class TestTheFallbackOrder:
    def _quota(self) -> Any:
        return http_error(
            429, json.dumps({"error": {"message": "quota exceeded"}}).encode()
        )

    def test_groq_answers_when_both_gemini_models_are_out_of_quota(self) -> None:
        transport = RaisingTransport(
            self._quota(), self._quota(), (200, groq_answer("From Groq [1]."))
        )
        provider = build_generation_provider(settings(), transport=transport)

        answer = provider.generate(instructions="i", question="q", evidence="e")

        assert answer == "From Groq [1]."
        assert isinstance(provider, ResilientGenerationProvider)
        assert provider.last_model == "openai/gpt-oss-120b"
        assert [model for model, _ in provider.attempts] == [
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
        ]
        assert transport.urls()[-1].startswith("https://api.groq.com/")

    def test_groq_is_not_called_while_gemini_answers(self) -> None:
        transport = RaisingTransport((200, gemini_answer("From Gemini.")))
        provider = build_generation_provider(settings(), transport=transport)

        assert provider.generate(instructions="i", question="q", evidence="e") == (
            "From Gemini."
        )
        assert len(transport.requests) == 1

    def test_a_refused_gemini_key_skips_to_groq_not_to_flash_lite(self) -> None:
        refused = http_error(
            403, json.dumps({"error": {"message": "permission denied"}}).encode()
        )
        transport = RaisingTransport(refused, (200, groq_answer("From Groq.")))
        provider = build_generation_provider(settings(), transport=transport)

        assert provider.generate(instructions="i", question="q", evidence="e") == (
            "From Groq."
        )
        assert len(transport.requests) == 2
        assert "api.groq.com" in transport.urls()[1]

    def test_without_groq_a_refused_key_still_fails_at_once(self) -> None:
        refused = http_error(
            403, json.dumps({"error": {"message": "permission denied"}}).encode()
        )
        transport = RaisingTransport(refused)
        provider = build_generation_provider(
            settings(groq_api_key=None), transport=transport
        )

        with pytest.raises(GenerationProviderUnavailable) as caught:
            provider.generate(instructions="i", question="q", evidence="e")
        assert caught.value.status == 403
        assert len(transport.requests) == 1

    def test_when_groq_fails_too_its_failure_is_raised(self) -> None:
        transport = RaisingTransport(self._quota(), self._quota(), self._quota())
        provider = build_generation_provider(settings(), transport=transport)

        with pytest.raises(GenerationProviderUnavailable) as caught:
            provider.generate(instructions="i", question="q", evidence="e")
        assert caught.value.status == 429
        assert len(transport.requests) == 3
