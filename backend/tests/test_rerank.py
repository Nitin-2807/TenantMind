"""The cross-encoder reranker, with a stand-in ``sentence_transformers`` module.

The real model needs PyTorch and a Hugging Face download, neither of which the
unit suite may use. The stand-in scores a pair by how many question words appear
in the chunk, which is enough to prove the reranker reorders, caps and caches.
"""

from __future__ import annotations

import sys
import types
import uuid
from collections.abc import Iterator

import pytest

from app.rag import rerank
from app.rag.retrieval import RetrievedChunk


def _chunk(text: str, index: int) -> RetrievedChunk:
    return RetrievedChunk(
        document_id=uuid.uuid4(), filename="f.txt", chunk_index=index, page=None,
        text=text, score=0.0,
    )


@pytest.fixture
def fake_models(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Install fake ``torch`` and ``sentence_transformers``; yield the load log."""
    loads: list[str] = []

    class CrossEncoder:
        def __init__(self, name: str, device: str) -> None:
            loads.append(name)

        def predict(self, pairs: list[tuple[str, str]], show_progress_bar: bool) -> list[float]:
            return [
                float(sum(word in text.lower() for word in question.lower().split()))
                for question, text in pairs
            ]

    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)  # type: ignore[attr-defined]
    st = types.ModuleType("sentence_transformers")
    st.CrossEncoder = CrossEncoder  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", st)
    rerank.reset_reranker_cache()
    yield loads
    rerank.reset_reranker_cache()


def test_the_reranker_reorders_by_relevance(fake_models: list[str]) -> None:
    chunks = [_chunk("parking zones and fees", 0), _chunk("annual leave days for staff", 1)]

    result = rerank.rerank_chunks(
        rerank.get_reranker(), "annual leave days", chunks, top_k=2
    )

    assert [c.chunk_index for c in result.chunks] == [1, 0]
    assert all(isinstance(score, float) for score in result.scores)
    assert result.model_name == rerank.DEFAULT_CROSS_ENCODER_MODEL


def test_the_model_is_loaded_once_per_process(fake_models: list[str]) -> None:
    first = rerank.get_reranker()
    second = rerank.get_reranker()

    assert first is second
    assert fake_models == [rerank.DEFAULT_CROSS_ENCODER_MODEL]


def test_a_different_model_gets_its_own_instance(fake_models: list[str]) -> None:
    rerank.get_reranker(model_name="model-a")
    rerank.get_reranker(model_name="model-b")
    rerank.get_reranker(model_name="model-a")

    assert fake_models == ["model-a", "model-b"]


def test_disabled_is_the_no_op(fake_models: list[str]) -> None:
    assert isinstance(rerank.get_reranker(enabled=False), rerank.NoOpReranker)
    assert fake_models == []


def test_without_the_library_it_keeps_the_fused_order_and_warns_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    rerank.reset_reranker_cache()
    chunks = [_chunk("b", 0), _chunk("a", 1)]

    for _ in range(3):
        result = rerank.rerank_chunks(rerank.get_reranker(), "a", chunks)

    assert [c.chunk_index for c in result.chunks] == [0, 1]
    assert sum("requirements-rerank.txt" in r.getMessage() for r in caplog.records) == 1
    rerank.reset_reranker_cache()
