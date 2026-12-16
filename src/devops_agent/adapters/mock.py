"""Mock-инструменты для demo-режима, тестов и запуска без инфраструктуры."""

from __future__ import annotations

from dataclasses import dataclass, field

from devops_agent.adapters.base import ToolResult
from devops_agent.domain import Action, ActionKind, Incident

DEFAULT_CONTEXT = (
    "Kubernetes pods: payments-api-7d9f8c6b5-abcde (Running, ready=True, restarts=0); "
    "payments-api-7d9f8c6b5-fghij (Running, ready=False, restarts=4)",
    "Kubernetes events: Warning/Unhealthy: Readiness probe failed; "
    "Warning/BackOff: Back-off restarting failed container",
    'Prometheus rate(http_requests_total{service="payments-api"}[5m]): '
    "рост доли 5xx за последние 15 минут",
)


@dataclass
class MockToolBox:
    """Детерминированный инструментальный слой без сетевых вызовов."""

    context: tuple[str, ...] = DEFAULT_CONTEXT
    calls: list[tuple[Action, bool]] = field(default_factory=list)

    @property
    def adapters(self) -> tuple[str, ...]:
        return ("mock",)

    def read_context(self, incident: Incident) -> list[str]:
        return list(self.context)

    def execute(self, action: Action, *, dry_run: bool = False) -> ToolResult:
        self.calls.append((action, dry_run))
        if action.kind is ActionKind.DESTROY:
            return ToolResult.failure(action.tool, "destroy запрещён", dry_run=dry_run)
        if dry_run:
            return ToolResult.success(
                action.tool,
                f"dry-run: {action.command}",
                dry_run=True,
                metadata={"mock": True},
            )
        return ToolResult.success(
            action.tool,
            f"mock-выполнение: {action.command}",
            metadata={"mock": True},
        )
