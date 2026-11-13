"""Тесты локального RAG-индекса."""

from __future__ import annotations

from devops_agent.rag.embedding import HashingEmbedding
from devops_agent.rag.retriever import Retriever
from devops_agent.rag.store import Document, InMemoryVectorStore


def _retriever() -> Retriever:
    store = InMemoryVectorStore(HashingEmbedding(dimensions=128))
    retriever = Retriever(store, top_k=2)
    retriever.add_texts(
        [
            "rollout restart deployment when readiness probe fails",
            "database backup and restore procedure for postgres",
            "prometheus rate of http_requests_total errors",
        ],
        source="runbook",
    )
    return retriever


def test_search_returns_relevant_document_first() -> None:
    results = _retriever().retrieve("readiness probe fails after rollout")
    assert results
    assert results[0].document.id == "runbook-0"


def test_search_respects_limit() -> None:
    results = _retriever().retrieve("database backup", limit=1)
    assert len(results) == 1


def test_add_documents_and_retrieve_texts() -> None:
    store = InMemoryVectorStore(HashingEmbedding(dimensions=64))
    retriever = Retriever(store, top_k=1)
    retriever.add_documents([Document(id="custom", text="kubernetes pod oomkilled memory")])
    texts = retriever.retrieve_texts("oomkilled memory")
    assert texts == ["kubernetes pod oomkilled memory"]


def test_empty_query_returns_empty() -> None:
    retriever = Retriever(InMemoryVectorStore(HashingEmbedding()), top_k=2)
    assert retriever.retrieve("anything") == []
