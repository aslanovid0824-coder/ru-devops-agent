"""Высокоуровневый поиск по базе знаний."""

from __future__ import annotations

from collections.abc import Sequence

from devops_agent.rag.store import Document, SearchResult, VectorStore


class Retriever:
    def __init__(self, store: VectorStore, *, top_k: int = 3):
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        self._store = store
        self._top_k = top_k

    def add_texts(self, texts: Sequence[str], *, source: str = "runbook") -> None:
        documents = [
            Document(id=f"{source}-{index}", text=text, metadata={"source": source})
            for index, text in enumerate(texts)
        ]
        self._store.add(documents)

    def add_documents(self, documents: Sequence[Document]) -> None:
        self._store.add(documents)

    def retrieve(self, query: str, *, limit: int | None = None) -> list[SearchResult]:
        return self._store.search(query, limit=limit or self._top_k)

    def retrieve_texts(self, query: str, *, limit: int | None = None) -> list[str]:
        return [result.document.text for result in self.retrieve(query, limit=limit)]
