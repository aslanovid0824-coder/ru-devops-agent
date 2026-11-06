"""Исполнитель действий с обязательным dry-run и аудитом.

Исполнитель — последний предохранитель перед инфраструктурой. Даже если
политика разрешила изменение и человек его подтвердил, необратимые действия и
изменения без поддержки dry-run не выполняются.
"""

from __future__ import annotations

from dataclasses import replace

from devops_agent.adapters.base import ToolBoxProtocol, ToolResult
from devops_agent.audit.log import AuditLog
from devops_agent.domain import Action, ActionKind, Actor


def action_payload(action: Action) -> dict[str, object]:
    """Представление действия для журнала аудита."""

    return {
        "action_id": str(action.id),
        "kind": action.kind.value,
        "tool": action.tool,
        "command": action.command,
        "target": action.target,
        "description": action.description,
        "risk": action.risk.value,
        "reversible": action.reversible,
        "dry_run_supported": action.dry_run_supported,
    }


class ActionExecutor:
    """Выполняет разрешённые действия через инструментальный слой."""

    def __init__(self, toolbox: ToolBoxProtocol, audit: AuditLog):
        self._toolbox = toolbox
        self._audit = audit

    def execute(
        self,
        action: Action,
        *,
        namespace: str,
        approved_by: str,
    ) -> ToolResult:
        # Namespace берётся из инцидента, а не из ответа модели: модель не должна
        # иметь возможности подменить целевой namespace.
        action = replace(action, metadata={**action.metadata, "namespace": namespace})

        if action.kind is ActionKind.DESTROY:
            result = ToolResult.failure(
                action.tool,
                "необратимые (destroy) действия запрещены исполнителем",
            )
            self._record(action, result, approved_by)
            return result

        if action.kind is ActionKind.MUTATE and not action.reversible:
            result = ToolResult.failure(
                action.tool,
                "необратимое изменение запрещено исполнителем",
            )
            self._record(action, result, approved_by)
            return result

        if action.kind is ActionKind.MUTATE and action.dry_run_supported:
            dry_run = self._toolbox.execute(action, dry_run=True)
            self._record(action, dry_run, approved_by, phase="dry_run")
            if not dry_run.ok:
                return ToolResult.failure(
                    action.tool,
                    f"dry-run не пройден: {dry_run.error or dry_run.output}",
                    dry_run=True,
                )

        result = self._toolbox.execute(action, dry_run=False)
        self._record(action, result, approved_by, phase="execute")
        return result

    def _record(
        self,
        action: Action,
        result: ToolResult,
        approved_by: str,
        *,
        phase: str = "execute",
    ) -> None:
        self._audit.record(
            f"action.{phase}",
            Actor.AGENT,
            {
                "action": action_payload(action),
                "ok": result.ok,
                "dry_run": result.dry_run,
                "output": result.output[:2000],
                "error": result.error[:1000],
                "approved_by": approved_by,
            },
        )
