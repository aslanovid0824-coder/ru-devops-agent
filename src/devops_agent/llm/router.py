"""Маршрутизация задач по моделям разной стоимости и качества."""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum

from devops_agent.llm.base import LLMClient, LLMError, Message


class TaskComplexity(str, Enum):
    FAST = "fast"  # классификация алертов, суммаризация
    STANDARD = "standard"  # типовые диагнозы
    REASONING = "reasoning"  # сложные многошаговые инциденты


class ModelRouter:
    """Выбирает клиента по сложности задачи.

    В MVP используется один провайдер, но интерфейс позволяет подключить
    GigaChat Lite для рутины и GigaChat Max / YandexGPT Pro для сложных задач.
    """

    def __init__(self, clients: dict[TaskComplexity, LLMClient], *, default: TaskComplexity):
        if default not in clients:
            raise ValueError("default complexity has no registered client")
        self._clients = dict(clients)
        self._default = default

    @property
    def available(self) -> tuple[str, ...]:
        return tuple(f"{key.value}:{client.name}" for key, client in self._clients.items())

    def route(self, complexity: TaskComplexity | None = None) -> LLMClient:
        return self._clients.get(complexity or self._default, self._clients[self._default])

    def complete(
        self,
        messages: Sequence[Message],
        *,
        complexity: TaskComplexity | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> str:
        try:
            return self.route(complexity).complete(
                messages, temperature=temperature, max_tokens=max_tokens
            )
        except LLMError:
            raise
        except Exception as exc:  # pragma: no cover - defensive boundary
            raise LLMError(f"LLM routing failed: {exc}") from exc
