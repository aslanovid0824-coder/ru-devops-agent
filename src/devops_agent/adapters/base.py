"""Базовые типы инструментального слоя.

Инструментальный слой отделяет оркестратор от конкретных инфраструктурных API.
Каждый адаптер возвращает унифицированный :class:`ToolResult`, поэтому
оркестратору не важно, работаем мы с Kubernetes, Prometheus или GitLab.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from devops_agent.domain import Action, Incident


class AdapterError(RuntimeError):
    """Ошибка вызова инфраструктурного API."""


@dataclass(frozen=True, slots=True)
class ToolResult:
    """Результат выполнения одного инструмента."""

    tool: str
    ok: bool
    output: str = ""
    error: str = ""
    dry_run: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def success(
        cls,
        tool: str,
        output: str,
        *,
        dry_run: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> ToolResult:
        return cls(
            tool=tool,
            ok=True,
            output=output,
            dry_run=dry_run,
            metadata=metadata or {},
        )

    @classmethod
    def failure(
        cls,
        tool: str,
        error: str,
        *,
        dry_run: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> ToolResult:
        return cls(
            tool=tool,
            ok=False,
            error=error,
            dry_run=dry_run,
            metadata=metadata or {},
        )


class ToolBoxProtocol(Protocol):
    """Контракт инструментального слоя, который использует оркестратор."""

    def read_context(self, incident: Incident) -> list[str]:
        """Собирает read-only контекст по инциденту."""

    def execute(self, action: Action, *, dry_run: bool = False) -> ToolResult:
        """Выполняет действие (или его dry-run) и возвращает результат."""
