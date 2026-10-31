"""Базовые типы для работы с языковыми моделями."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


class LLMError(RuntimeError):
    """Ошибка вызова модели или разбора ответа."""


@dataclass(frozen=True, slots=True)
class Message:
    role: str
    content: str

    def __post_init__(self) -> None:
        if self.role not in {"system", "user", "assistant"}:
            raise ValueError(f"unsupported role: {self.role!r}")


class LLMClient(Protocol):
    """Минимальный интерфейс, который нужен оркестратору."""

    name: str

    def complete(
        self,
        messages: Sequence[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> str:
        """Возвращает текст ответа модели."""
        ...
