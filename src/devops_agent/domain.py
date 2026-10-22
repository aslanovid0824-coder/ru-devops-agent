"""Доменные модели: инцидент, диагноз, действие, согласование, событие аудита.

Модуль намеренно не зависит от веб-фреймворков и LLM-клиентов, чтобы его можно
было тестировать изолированно и переиспользовать в CLI, API и фоновом worker.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4


def utcnow() -> datetime:
    """Текущее время в UTC (единая точка для тестируемости)."""

    return datetime.now(UTC)


class RiskLevel(str, Enum):
    """Уровень риска действия. Порядок уровней используется политиками."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def weight(self) -> int:
        return {
            RiskLevel.LOW: 0,
            RiskLevel.MEDIUM: 1,
            RiskLevel.HIGH: 2,
            RiskLevel.CRITICAL: 3,
        }[self]

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, RiskLevel):
            return NotImplemented
        return self.weight >= other.weight

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, RiskLevel):
            return NotImplemented
        return self.weight > other.weight

    def __le__(self, other: object) -> bool:
        if not isinstance(other, RiskLevel):
            return NotImplemented
        return self.weight <= other.weight

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, RiskLevel):
            return NotImplemented
        return self.weight < other.weight


class ActionKind(str, Enum):
    """Класс действия по степени воздействия на инфраструктуру."""

    READ = "read"
    PLAN = "plan"
    MUTATE = "mutate"
    DESTROY = "destroy"


class TaskStatus(str, Enum):
    """Состояния жизненного цикла обработки инцидента."""

    NEW = "new"
    COLLECTING = "collecting"
    DIAGNOSING = "diagnosing"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"

    @property
    def terminal(self) -> bool:
        return self in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.REJECTED}


class Actor(str, Enum):
    """Кто инициировал событие — важно для журнала аудита."""

    AGENT = "agent"
    HUMAN = "human"
    SYSTEM = "system"


@dataclass(frozen=True, slots=True)
class Evidence:
    """Ссылка на доказательство, использованное при диагностике."""

    source: str
    summary: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Action:
    """Предлагаемое агентом действие над инфраструктурой."""

    id: UUID
    kind: ActionKind
    tool: str
    command: str
    target: str
    description: str
    risk: RiskLevel
    reversible: bool = True
    dry_run_supported: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        *,
        kind: ActionKind,
        tool: str,
        command: str,
        target: str,
        description: str,
        risk: RiskLevel = RiskLevel.LOW,
        reversible: bool = True,
        dry_run_supported: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> Action:
        return cls(
            id=uuid4(),
            kind=kind,
            tool=tool,
            command=command,
            target=target,
            description=description,
            risk=risk,
            reversible=reversible,
            dry_run_supported=dry_run_supported,
            metadata=metadata or {},
        )


@dataclass(slots=True)
class Diagnosis:
    """Результат рассуждения агента по инциденту."""

    incident_id: UUID
    summary: str
    root_cause: str
    confidence: float
    evidence: list[Evidence] = field(default_factory=list)
    hypotheses: list[str] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")


@dataclass(slots=True)
class Incident:
    """Инцидент, поступивший от системы мониторинга или инженера."""

    id: UUID
    title: str
    service: str
    namespace: str
    severity: str
    description: str
    created_at: datetime = field(default_factory=utcnow)
    labels: dict[str, str] = field(default_factory=dict)
    status: TaskStatus = TaskStatus.NEW
    diagnosis: Diagnosis | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None
    rejection_reason: str | None = None

    @classmethod
    def create(
        cls,
        *,
        title: str,
        service: str,
        namespace: str,
        severity: str,
        description: str,
        labels: dict[str, str] | None = None,
    ) -> Incident:
        return cls(
            id=uuid4(),
            title=title,
            service=service,
            namespace=namespace,
            severity=severity,
            description=description,
            labels=labels or {},
        )

    def with_status(self, status: TaskStatus) -> Incident:
        return replace(self, status=status)


@dataclass(frozen=True, slots=True)
class Approval:
    """Решение человека по конкретному действию."""

    action_id: UUID
    approved: bool
    approver: str
    comment: str = ""
    created_at: datetime = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if not self.approver.strip():
            raise ValueError("approver must not be empty")


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """Запись журнала аудита с цепочкой хешей."""

    sequence: int
    event_type: str
    actor: Actor
    payload: dict[str, Any]
    created_at: datetime
    previous_hash: str
    hash: str
