"""Векторные хранилища: in-memory для тестов и pgvector для production."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from devops_agent.rag.embedding import EmbeddingProvider


@dataclass(frozen=True, slots=True)
class Document:
    id: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchResult:
    document: Document
    score: float


class VectorStore(Protocol):
    def add(self, documents: Sequence[Document]) -> None: ...

    def search(self, query: str, *, limit: int = 3) -> list[SearchResult]: ...


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("vector dimensions do not match")
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


class InMemoryVectorStore:
    """Простое хранилище для тестов, демо и небольших баз знаний."""

    def __init__(self, embedding: EmbeddingProvider):
        self._embedding = embedding
        self._documents: list[Document] = []
        self._vectors: list[list[float]] = []

    def add(self, documents: Sequence[Document]) -> None:
        if not documents:
            return
        vectors = self._embedding.embed([doc.text for doc in documents])
        self._documents.extend(documents)
        self._vectors.extend(vectors)

    def search(self, query: str, *, limit: int = 3) -> list[SearchResult]:
        if limit <= 0 or not self._documents:
            return []
        vector = self._embedding.embed([query])[0]
        scored = [
            SearchResult(document=doc, score=_cosine(vector, candidate))
            for doc, candidate in zip(self._documents, self._vectors, strict=True)
        ]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:limit]


class PgVectorStore:
    """Хранилище на PostgreSQL + pgvector.

    Требует расширения vector и таблицы documents. Схема создаётся методом
    ensure_schema() или миграцией Alembic в production-контуре.
    """

    def __init__(
        self,
        dsn: str,
        embedding: EmbeddingProvider,
        *,
        table: str = "documents",
    ):
        if not table.replace("_", "").isalnum():
            raise ValueError("table name must be alphanumeric")
        self._dsn = dsn
        self._embedding = embedding
        self._table = table

    def _connect(self) -> Any:
        try:
            import psycopg
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("psycopg is required for PgVectorStore") from exc
        return psycopg.connect(self._dsn)

    def ensure_schema(self) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {self._table} (
                    id text PRIMARY KEY,
                    text text NOT NULL,
                    metadata jsonb NOT NULL DEFAULT '{{}}'::jsonb,
                    embedding vector({self._embedding.dimensions}) NOT NULL
                )
                """
            )
            cursor.execute(
                f"""
                CREATE INDEX IF NOT EXISTS {self._table}_embedding_idx
                ON {self._table} USING hnsw (embedding vector_cosine_ops)
                """
            )
            connection.commit()

    def add(self, documents: Sequence[Document]) -> None:
        if not documents:
            return
        vectors = self._embedding.embed([doc.text for doc in documents])
        with self._connect() as connection, connection.cursor() as cursor:
            for doc, vector in zip(documents, vectors, strict=True):
                cursor.execute(
                    f"""
                    INSERT INTO {self._table} (id, text, metadata, embedding)
                    VALUES (%s, %s, %s::jsonb, %s::vector)
                    ON CONFLICT (id) DO UPDATE
                    SET text = EXCLUDED.text,
                        metadata = EXCLUDED.metadata,
                        embedding = EXCLUDED.embedding
                    """,
                    (doc.id, doc.text, json.dumps(doc.metadata), vector),
                )
            connection.commit()

    def search(self, query: str, *, limit: int = 3) -> list[SearchResult]:
        vector = self._embedding.embed([query])[0]
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT id, text, metadata, 1 - (embedding <=> %s::vector) AS score
                FROM {self._table}
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (vector, vector, limit),
            )
            rows = cursor.fetchall()
        return [
            SearchResult(
                document=Document(id=row[0], text=row[1], metadata=row[2] or {}),
                score=float(row[3]),
            )
            for row in rows
        ]
