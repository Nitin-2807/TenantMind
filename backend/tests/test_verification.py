"""Fallback across models, and the second model that checks answers."""

from __future__ import annotations

from typing import Any

import pytest

from app.rag.generation import (
    GenerationError,
    GenerationProvider,
    GenerationProviderUnavailable,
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
