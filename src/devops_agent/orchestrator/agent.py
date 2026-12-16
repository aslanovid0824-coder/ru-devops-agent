"""Оркестратор DevOps-агента: диагностика, политики, согласование, исполнение.

Поток обработки инцидента:

1. приём инцидента и фиксация в аудите;
2. сбор read-only контекста (Kubernetes, Prometheus, GitLab);
3. диагностика российской LLM и разбор структурированного ответа;
4. проверка каждого действия детерминированным PolicyEngine;
5. approval-gate для изменяющих действий;
6. dry-run и выполнение, аудит каждого шага.

Ключевое свойство: модель предлагает, но не исполняет. Исполняет только
инструментальный слой после проверки политикой и (для изменений) человеком.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from devops_agent.adapters.base import ToolBoxProtocol, ToolResult
from devops_agent.audit.log import AuditLog
from devops_agent.domain import (
    Action,
    ActionKind,
    Actor,
    Approval,
    Diagnosis,
    Incident,
    TaskStatus,
)
from devops_agent.llm.base import LLMClient, LLMError
from devops_agent.llm.prompts import build_diagnosis_messages, parse_diagnosis
from devops_agent.orchestrator.executor import ActionExecutor, action_payload
from devops_agent.orchestrator.state_machine import (
    InvalidTransition,
    StateMachine,
    Transition,
)
from devops_agent.policy.engine import Decision, Effect, PolicyEngine
from devops_agent.rag.retriever import Retriever


@dataclass(frozen=True, slots=True)
class PlannedAction:
    """Действие вместе с решением политики."""

    action: Action
    decision: Decision


@dataclass(slots=True)
class AgentResult:
    """Результат обработки инцидента, пригодный для API и аудита."""

    incident: Incident
    diagnosis: Diagnosis | None
    planned: list[PlannedAction]
    state: TaskStatus
    needs_approval: bool = False
    context: list[str] = field(default_factory=list)
    executed: list[tuple[PlannedAction, ToolResult]] = field(default_factory=list)
    approvals: list[Approval] = field(default_factory=list)
    rejection_reason: str | None = None
    error: str | None = None

    @property
    def allowed_actions(self) -> list[PlannedAction]:
        return [item for item in self.planned if item.decision.effect is not Effect.DENY]


class DevOpsAgent:
    """Оркестратор полного цикла обработки инцидента."""

    def __init__(
        self,
        *,
        llm: LLMClient,
        policy: PolicyEngine,
        audit: AuditLog,
        toolbox: ToolBoxProtocol,
        retriever: Retriever | None = None,
        max_steps: int = 12,
    ):
        if max_steps < 1:
            raise ValueError("max_steps must be positive")
        self._llm = llm
        self._policy = policy
        self._audit = audit
        self._toolbox = toolbox
        self._retriever = retriever
        self._max_steps = max_steps
        self._executor = ActionExecutor(toolbox, audit)

    @property
    def audit(self) -> AuditLog:
        return self._audit

    @property
    def llm_name(self) -> str:
        return self._llm.name

    @property
    def adapters(self) -> tuple[str, ...]:
        return tuple(getattr(self._toolbox, "adapters", ()))

    def diagnose(self, incident: Incident) -> AgentResult:
        """Выполняет сбор контекста и диагностику, останавливаясь перед изменениями."""

        if incident.status is not TaskStatus.NEW:
            raise ValueError(f"incident must be NEW, got {incident.status.value!r}")

        machine = StateMachine()
        self._audit.record(
            "incident.received",
            Actor.SYSTEM,
            {
                "incident_id": str(incident.id),
                "title": incident.title,
                "service": incident.service,
                "namespace": incident.namespace,
                "severity": incident.severity,
            },
        )

        machine.apply(Transition.START)
        incident.status = machine.state
        self._audit_state(incident, machine.state, "сбор контекста")

        context = self._toolbox.read_context(incident)
        machine.apply(Transition.CONTEXT_READY)
        incident.status = machine.state
        self._audit.record(
            "context.collected",
            Actor.AGENT,
            {"incident_id": str(incident.id), "fragments": context},
        )
        self._audit_state(incident, machine.state, "диагностика")

        documents: list[str] = []
        if self._retriever is not None:
            try:
                documents = self._retriever.retrieve_texts(
                    f"{incident.title} {incident.description}",
                    limit=3,
                )
            except Exception as exc:  # pragma: no cover - RAG не должен ломать диагноз
                self._audit.record(
                    "rag.failed",
                    Actor.SYSTEM,
                    {"incident_id": str(incident.id), "error": str(exc)},
                )

        try:
            messages = build_diagnosis_messages(
                incident,
                context=context,
                documents=documents,
            )
            raw = self._llm.complete(messages, temperature=0.0, max_tokens=1500)
            diagnosis = parse_diagnosis(raw, incident.id, max_actions=self._max_steps)
        except LLMError as exc:
            machine.apply(Transition.FAIL)
            incident.status = machine.state
            self._audit.record(
                "diagnosis.failed",
                Actor.AGENT,
                {"incident_id": str(incident.id), "error": str(exc)},
            )
            self._audit_state(incident, machine.state, "ошибка диагностики")
            return AgentResult(
                incident=incident,
                diagnosis=None,
                planned=[],
                state=machine.state,
                context=context,
                error=str(exc),
            )

        incident.diagnosis = diagnosis
        self._audit.record(
            "diagnosis.ready",
            Actor.AGENT,
            {
                "incident_id": str(incident.id),
                "summary": diagnosis.summary,
                "root_cause": diagnosis.root_cause,
                "confidence": diagnosis.confidence,
                "hypotheses": diagnosis.hypotheses,
                "actions": [action_payload(action) for action in diagnosis.actions],
            },
        )

        planned: list[PlannedAction] = []
        for action in diagnosis.actions:
            decision = self._policy.evaluate(action, namespace=incident.namespace)
            planned.append(PlannedAction(action=action, decision=decision))
            self._audit.record(
                "action.evaluated",
                Actor.SYSTEM,
                {
                    "incident_id": str(incident.id),
                    "action": action_payload(action),
                    "effect": decision.effect.value,
                    "matched_rule": decision.matched_rule,
                    "reason": decision.reason,
                },
            )

        result = AgentResult(
            incident=incident,
            diagnosis=diagnosis,
            planned=planned,
            state=machine.state,
            context=context,
        )

        if not planned:
            machine.apply(Transition.NO_ACTION_NEEDED)
            incident.status = machine.state
            result.state = machine.state
            self._audit_state(incident, machine.state, "действия не требуются")
            return result

        if all(item.decision.effect is Effect.DENY for item in planned):
            machine.apply(Transition.PLAN_REJECTED)
            incident.status = machine.state
            result.state = machine.state
            result.rejection_reason = "все предложенные действия запрещены политикой"
            self._audit_state(incident, machine.state, "план отклонён политикой")
            return result

        needs_approval = any(
            item.action.kind is ActionKind.MUTATE or item.decision.requires_approval
            for item in planned
        )
        if needs_approval:
            machine.apply(Transition.PLAN_REQUIRES_APPROVAL)
            incident.status = machine.state
            result.state = machine.state
            result.needs_approval = True
            self._audit_state(incident, machine.state, "ожидание подтверждения")
            return result

        machine.apply(Transition.PLAN_AUTO_APPROVED)
        incident.status = machine.state
        result.state = machine.state
        self._audit_state(incident, machine.state, "автоматическое выполнение read-only плана")
        self._execute_plan(result, machine, approved_by="auto")
        return result

    def approve(
        self,
        result: AgentResult,
        action_ids: list[str] | None = None,
        *,
        approver: str,
        comment: str = "",
    ) -> AgentResult:
        """Подтверждает и выполняет выбранные действия."""

        if result.state is not TaskStatus.AWAITING_APPROVAL:
            raise InvalidTransition(
                f"approval is only possible from awaiting_approval, got {result.state.value!r}"
            )
        if not approver.strip():
            raise ValueError("approver must not be empty")

        requested = (
            set(action_ids)
            if action_ids
            else {str(item.action.id) for item in result.allowed_actions}
        )
        known = {str(item.action.id) for item in result.planned}
        unknown = requested - known
        if unknown:
            raise ValueError(f"unknown action ids: {sorted(unknown)!r}")

        machine = StateMachine(initial=result.state)
        machine.apply(Transition.APPROVED)
        result.state = machine.state
        result.incident.status = machine.state
        result.needs_approval = False
        self._audit.record(
            "incident.approved",
            Actor.HUMAN,
            {
                "incident_id": str(result.incident.id),
                "approver": approver,
                "action_ids": sorted(requested),
                "comment": comment,
            },
        )

        executed: list[tuple[PlannedAction, ToolResult]] = []
        for item in result.planned:
            action_id = str(item.action.id)
            if action_id not in requested:
                self._audit.record(
                    "action.skipped",
                    Actor.HUMAN,
                    {"incident_id": str(result.incident.id), "action_id": action_id},
                )
                continue
            if item.decision.effect is Effect.DENY:
                self._audit.record(
                    "action.denied",
                    Actor.SYSTEM,
                    {
                        "incident_id": str(result.incident.id),
                        "action_id": action_id,
                        "reason": item.decision.reason,
                    },
                )
                continue

            result.approvals.append(
                Approval(
                    action_id=item.action.id,
                    approved=True,
                    approver=approver,
                    comment=comment,
                )
            )
            executed.append(
                (
                    item,
                    self._executor.execute(
                        item.action,
                        namespace=result.incident.namespace,
                        approved_by=approver,
                    ),
                )
            )

        result.executed.extend(executed)
        ok = all(tool_result.ok for _, tool_result in executed)
        machine.apply(Transition.EXECUTION_SUCCEEDED if ok else Transition.EXECUTION_FAILED)
        result.state = machine.state
        result.incident.status = machine.state
        self._audit_state(
            result.incident,
            machine.state,
            "выполнение подтверждённых действий",
        )
        return result

    def reject(
        self,
        result: AgentResult,
        *,
        approver: str,
        reason: str,
    ) -> AgentResult:
        """Отклоняет план; изменения не выполняются."""

        if result.state is not TaskStatus.AWAITING_APPROVAL:
            raise InvalidTransition(
                f"rejection is only possible from awaiting_approval, got {result.state.value!r}"
            )
        if not approver.strip():
            raise ValueError("approver must not be empty")

        machine = StateMachine(initial=result.state)
        machine.apply(Transition.REJECTED)
        result.state = machine.state
        result.incident.status = machine.state
        result.needs_approval = False
        result.rejection_reason = reason
        self._audit.record(
            "incident.rejected",
            Actor.HUMAN,
            {
                "incident_id": str(result.incident.id),
                "approver": approver,
                "reason": reason,
            },
        )
        self._audit_state(result.incident, machine.state, "план отклонён человеком")
        return result

    def _execute_plan(
        self,
        result: AgentResult,
        machine: StateMachine,
        *,
        approved_by: str,
    ) -> None:
        executed: list[tuple[PlannedAction, ToolResult]] = []
        for item in result.planned:
            if item.decision.effect is Effect.DENY:
                continue
            executed.append(
                (
                    item,
                    self._executor.execute(
                        item.action,
                        namespace=result.incident.namespace,
                        approved_by=approved_by,
                    ),
                )
            )
        result.executed.extend(executed)
        ok = all(tool_result.ok for _, tool_result in executed)
        machine.apply(Transition.EXECUTION_SUCCEEDED if ok else Transition.EXECUTION_FAILED)
        result.state = machine.state
        result.incident.status = machine.state
        self._audit_state(
            result.incident,
            machine.state,
            "автоматическое выполнение read-only действий",
        )

    def _audit_state(self, incident: Incident, state: TaskStatus, reason: str) -> None:
        self._audit.record(
            "incident.state_changed",
            Actor.SYSTEM,
            {
                "incident_id": str(incident.id),
                "state": state.value,
                "reason": reason,
            },
        )
