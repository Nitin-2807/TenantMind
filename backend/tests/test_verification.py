"""Fallback across models, and the second model that checks answers."""

from __future__ import annotations

from typing import Any

import pytest

from app.rag.generation import (
    MAX_MODEL_COOLDOWN_SECONDS,
    GenerationError,
    GenerationProvider,
    GenerationProviderUnavailable,
    ModelCooldowns,
    ResilientGenerationProvider,
)
from app.rag.verification import (
    AnswerVerifier,
    Verdict,
    parse_verdict,
)


class Scripted(GenerationProvider):
    """Replays a script of answers and failures, recording each call."""

    def __init__(self, name: str, *script: str | BaseException) -> None:
        self._name = name
        self.script = list(script)
        self.calls = 0

    @property
    def model_name(self) -> str:
        return self._name

    def generate(self, *, instructions: str, question: str, evidence: str) -> str:
        self.calls += 1
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


def unavailable(status: int | None) -> GenerationProviderUnavailable:
    return GenerationProviderUnavailable(f"status {status}", status=status)


def resilient(*providers: GenerationProvider, retries: int = 1) -> ResilientGenerationProvider:
    waits: list[float] = []
    provider = ResilientGenerationProvider(
        list(providers), retries=retries, backoff=0.5, sleep=waits.append
    )
    provider.waits = waits  # type: ignore[attr-defined]
    return provider


def ask(provider: GenerationProvider) -> str:
    return provider.generate(instructions="i", question="q", evidence="e")


class TestFallback:
    def test_a_rate_limit_is_retried_on_the_same_model(self) -> None:
        main = Scripted("main", unavailable(429), "answer")
        provider = resilient(main, Scripted("small"))

        assert ask(provider) == "answer"
        assert main.calls == 2
        assert provider.waits == [0.5]  # type: ignore[attr-defined]
        assert provider.last_model == "main"

    def test_a_model_that_keeps_failing_hands_over_to_the_fallback(self) -> None:
        main = Scripted("main", unavailable(429), unavailable(429))
        small = Scripted("small", "from the small model")
        provider = resilient(main, small)

        assert ask(provider) == "from the small model"
        assert provider.last_model == "small"
        assert provider.attempts == [("main", 429), ("main", 429)]

    def test_a_timeout_is_retryable_too(self) -> None:
        main = Scripted("main", unavailable(None), unavailable(None))
        provider = resilient(main, Scripted("small", "ok"))

        assert ask(provider) == "ok"

    def test_a_retired_model_falls_back_without_retrying(self) -> None:
        """Google answers 404 for a retired model; retrying it is pointless."""
        main = Scripted("main", unavailable(404))
        provider = resilient(main, Scripted("small", "ok"))

        assert ask(provider) == "ok"
        assert main.calls == 1

    def test_a_refused_request_is_not_retried_or_handed_over(self) -> None:
        """A 400 or 403 would fail the same way on any model."""
        small = Scripted("small", "never used")
        provider = resilient(Scripted("main", unavailable(403)), small)

        with pytest.raises(GenerationProviderUnavailable):
            ask(provider)
        assert small.calls == 0

    def test_an_unusable_answer_is_not_retried(self) -> None:
        main = Scripted("main", GenerationError("no text"))
        with pytest.raises(GenerationError):
            ask(resilient(main, Scripted("small", "x")))
        assert main.calls == 1

    def test_when_every_model_fails_the_last_failure_is_raised(self) -> None:
        provider = resilient(
            Scripted("main", unavailable(503), unavailable(503)),
            Scripted("small", unavailable(429), unavailable(429)),
        )
        with pytest.raises(GenerationProviderUnavailable) as caught:
            ask(provider)
        assert caught.value.status == 429


class TestVerdicts:
    @pytest.mark.parametrize(
        ("reply", "verdict"),
        [
            ("SUPPORTED", Verdict.SUPPORTED),
            ("supported.\nAll claims appear in [1].", Verdict.SUPPORTED),
            ("UNSUPPORTED\nThe 30-day figure is not in the evidence.", Verdict.UNSUPPORTED),
            ("I think it is SUPPORTED", Verdict.NOT_CHECKED),
            ("", Verdict.NOT_CHECKED),
            ("Maybe", Verdict.NOT_CHECKED),
        ],
    )
    def test_only_the_first_word_counts(self, reply: str, verdict: Verdict) -> None:
        assert parse_verdict(reply) is verdict

    def test_the_checker_sees_the_answer_and_the_evidence(self) -> None:
        checker = Scripted("lite", "SUPPORTED")
        seen: dict[str, Any] = {}

        def capture(*, instructions: str, question: str, evidence: str) -> str:
            seen.update(question=question, evidence=evidence)
            return "SUPPORTED"

        checker.generate = capture  # type: ignore[method-assign]
        result = AnswerVerifier(checker).verify(
            question="How much leave?", answer="22 days [1]", evidence="[1] 22 days"
        )

        assert result.verdict is Verdict.SUPPORTED
        assert "22 days [1]" in seen["question"]
        assert "[1] 22 days" in seen["evidence"]

    def test_a_failing_checker_leaves_the_answer_unchecked(self) -> None:
        result = AnswerVerifier(Scripted("lite", unavailable(429))).verify(
            question="q", answer="a", evidence="e"
        )
        assert result.verdict is Verdict.NOT_CHECKED


def limited(retry_after: float) -> GenerationProviderUnavailable:
    return GenerationProviderUnavailable("quota", status=429, retry_after=retry_after)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class TestQuotaCooldown:
    """A model that names a long delay is skipped, not retried, and remembered."""

    def _provider(
        self, cooldowns: ModelCooldowns, *providers: GenerationProvider
    ) -> ResilientGenerationProvider:
        return ResilientGenerationProvider(
            list(providers),
            retries=1,
            backoff=0.5,
            sleep=lambda _s: None,
            cooldowns=cooldowns,
        )

    def test_a_used_up_quota_hands_over_without_a_retry(self) -> None:
        main = Scripted("main", limited(16803))
        small = Scripted("small", "ok")
        provider = self._provider(ModelCooldowns(FakeClock()), main, small)

        assert ask(provider) == "ok"
        assert main.calls == 1
        assert provider.attempts == [("main", 429)]

    def test_the_rate_limited_model_is_skipped_on_the_next_call(self) -> None:
        cooldowns = ModelCooldowns(FakeClock())
        main = Scripted("main", limited(16803))
        small = Scripted("small", "first", "second")

        assert ask(self._provider(cooldowns, main, small)) == "first"
        second = self._provider(cooldowns, main, small)
        assert ask(second) == "second"
        assert main.calls == 1
        assert second.attempts == [("main", 429)]

    def test_the_cooldown_is_capped_so_the_model_is_probed_again(self) -> None:
        clock = FakeClock()
        cooldowns = ModelCooldowns(clock)
        main = Scripted("main", limited(16803), "main again")
        small = Scripted("small", "ok")

        assert ask(self._provider(cooldowns, main, small)) == "ok"
        clock.now += MAX_MODEL_COOLDOWN_SECONDS + 1
        assert ask(self._provider(cooldowns, main, small)) == "main again"

    def test_a_short_delay_is_waited_out_and_retried(self) -> None:
        waits: list[float] = []
        main = Scripted("main", limited(2.0), "answer")
        provider = ResilientGenerationProvider(
            [main],
            retries=1,
            backoff=0.5,
            sleep=waits.append,
            cooldowns=ModelCooldowns(),
        )

        assert ask(provider) == "answer"
        assert waits == [2.0]

    def test_every_model_cooling_fails_without_a_request(self) -> None:
        cooldowns = ModelCooldowns(FakeClock())
        cooldowns.cool("main", 60)
        cooldowns.cool("small", 60)
        main, small = Scripted("main"), Scripted("small")

        with pytest.raises(GenerationProviderUnavailable) as caught:
            ask(self._provider(cooldowns, main, small))
        assert caught.value.status == 429
        assert main.calls == small.calls == 0

    def test_without_cooldowns_nothing_is_remembered(self) -> None:
        main = Scripted("main", limited(16803), limited(16803))
        small = Scripted("small", "a", "b")
        assert ask(resilient(main, small)) == "a"
        assert ask(resilient(main, small)) == "b"
        assert main.calls == 2

    def test_a_cooling_checker_leaves_the_answer_unchecked(self) -> None:
        cooldowns = ModelCooldowns(FakeClock())
        checker = Scripted("checker", limited(30))
        verifier = AnswerVerifier(
            ResilientGenerationProvider([checker], retries=0, cooldowns=cooldowns)
        )

        assert (
            verifier.verify(question="q", answer="a", evidence="e").verdict
            == Verdict.NOT_CHECKED
        )
        assert (
            verifier.verify(question="q", answer="a", evidence="e").verdict
            == Verdict.NOT_CHECKED
        )
        assert checker.calls == 1


class TestRetryAfterParsing:
    def _error(
        self, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> Any:
        import io
        import json
        import urllib.error
        from email.message import Message

        msg: Message = Message()
        for key, value in (headers or {}).items():
            msg[key] = value
        return urllib.error.HTTPError(
            "https://example.test/x",
            429,
            "Too Many Requests",
            msg,
            io.BytesIO(json.dumps(body).encode()),
        )

    def _raised(self, error: Any) -> GenerationProviderUnavailable:
        from app.rag.generation import GeminiGenerationProvider
        from tests.conftest import make_settings

        def transport(_request: Any, _timeout: float) -> tuple[int, bytes]:
            raise error

        settings = make_settings(
            llm_provider="gemini", llm_model="m", gemini_api_key="k" * 20
        )
        with pytest.raises(GenerationProviderUnavailable) as caught:
            GeminiGenerationProvider(settings, transport=transport).generate(
                instructions="i", question="q", evidence="e"
            )
        return caught.value

    def test_google_retry_info_is_read(self) -> None:
        body = {
            "error": {
                "code": 429,
                "message": "quota",
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.Help"},
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": "16803s",
                    },
                ],
            }
        }
        assert self._raised(self._error(body)).retry_after == 16803.0

    def test_fractional_delay(self) -> None:
        body = {
            "error": {
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": "3.5s",
                    }
                ]
            }
        }
        assert self._raised(self._error(body)).retry_after == 3.5

    def test_retry_after_header(self) -> None:
        assert (
            self._raised(
                self._error({"error": {"message": "x"}}, {"Retry-After": "42"})
            ).retry_after
            == 42.0
        )

    def test_no_delay_named(self) -> None:
        assert (
            self._raised(self._error({"error": {"message": "x"}})).retry_after is None
        )
