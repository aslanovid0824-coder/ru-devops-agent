"""HTTP API DevOps-агента (FastAPI).

API — тонкая обёртка над оркестратором. Вся логика безопасности остаётся в
PolicyEngine и ActionExecutor, поэтому API не может обойти approval-gate.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from devops_agent.audit.log import AuditIntegrityError
from devops_agent.bootstrap import build_agent
from devops_agent.config import Settings
from devops_agent.domain import Incident
from devops_agent.orchestrator.agent import AgentResult, DevOpsAgent
from devops_agent.orchestrator.state_machine import InvalidTransition


class IncidentIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    service: str = Field(..., min_length=1, max_length=200)
    namespace: str = Field(default="staging", min_length=1, max_length=200)
    severity: str = Field(default="warning", max_length=50)
    description: str = Field(..., min_length=1, max_length=4000)
    labels: dict[str, str] = Field(default_factory=dict)


class ActionOut(BaseModel):
    id: str
    kind: str
    tool: str
    command: str
    target: str
    description: str
    risk: str
    effect: str
    reason: str


class ExecutedOut(BaseModel):
    tool: str
    ok: bool
    output: str = ""
    error: str = ""


class IncidentOut(BaseModel):
    id: str
    status: str
    summary: str = ""
    root_cause: str = ""
    confidence: float = 0.0
    hypotheses: list[str] = Field(default_factory=list)
    actions: list[ActionOut] = Field(default_factory=list)
    requires_approval: bool = False
    executed: list[ExecutedOut] = Field(default_factory=list)
    rejection_reason: str | None = None
    error: str | None = None


class ApprovalIn(BaseModel):
    approver: str = Field(..., min_length=1, max_length=200)
    action_ids: list[str] = Field(default_factory=list)
    comment: str = Field(default="", max_length=2000)


class RejectIn(BaseModel):
    approver: str = Field(..., min_length=1, max_length=200)
    reason: str = Field(..., min_length=1, max_length=2000)


class HealthOut(BaseModel):
    status: str
    llm: str
    audit_path: str
    adapters: list[str]


class AuditOut(BaseModel):
    ok: bool
    error: str | None = None


@dataclass
class AppState:
    agent: DevOpsAgent
    results: dict[str, AgentResult] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _to_out(result: AgentResult) -> IncidentOut:
    diagnosis = result.diagnosis
    return IncidentOut(
        id=str(result.incident.id),
        status=result.state.value,
        summary=diagnosis.summary if diagnosis else "",
        root_cause=diagnosis.root_cause if diagnosis else "",
        confidence=diagnosis.confidence if diagnosis else 0.0,
        hypotheses=list(diagnosis.hypotheses) if diagnosis else [],
        actions=[
            ActionOut(
                id=str(item.action.id),
                kind=item.action.kind.value,
                tool=item.action.tool,
                command=item.action.command,
                target=item.action.target,
                description=item.action.description,
                risk=item.action.risk.value,
                effect=item.decision.effect.value,
                reason=item.decision.reason,
            )
            for item in result.planned
        ],
        requires_approval=result.needs_approval,
        executed=[
            ExecutedOut(
                tool=item.action.tool,
                ok=tool_result.ok,
                output=tool_result.output,
                error=tool_result.error,
            )
            for item, tool_result in result.executed
        ],
        rejection_reason=result.rejection_reason,
        error=result.error,
    )


def create_app(agent: DevOpsAgent | None = None) -> FastAPI:
    """Создаёт FastAPI-приложение.

    Если агент не передан, он собирается из переменных окружения. Разделение
    позволяет тестировать API с детерминированным mock-агентом.
    """

    application = FastAPI(
        title="DevOps Agent API",
        version="0.1.0",
        description=(
            "Прототип автономного DevOps/SRE-агента на российских LLM. "
            "Изменяющие действия требуют подтверждения человека."
        ),
    )
    state = AppState(agent=agent or build_agent(Settings.from_env()))
    application.state.devops = state

    @application.get("/healthz", response_model=HealthOut)
    def healthz() -> HealthOut:
        return HealthOut(
            status="ok",
            llm=state.agent.llm_name,
            audit_path=str(state.agent.audit.path),
            adapters=list(state.agent.adapters),
        )

    @application.post(
        "/api/v1/incidents",
        response_model=IncidentOut,
        status_code=status.HTTP_201_CREATED,
    )
    def create_incident(payload: IncidentIn) -> IncidentOut:
        incident = Incident.create(
            title=payload.title,
            service=payload.service,
            namespace=payload.namespace,
            severity=payload.severity,
            description=payload.description,
            labels=payload.labels,
        )
        result = state.agent.diagnose(incident)
        with state.lock:
            state.results[str(incident.id)] = result
        return _to_out(result)

    @application.get("/api/v1/incidents/{incident_id}", response_model=IncidentOut)
    def get_incident(incident_id: str) -> IncidentOut:
        with state.lock:
            result = state.results.get(incident_id)
        if result is None:
            raise HTTPException(status_code=404, detail="incident not found")
        return _to_out(result)

    @application.post(
        "/api/v1/incidents/{incident_id}/approve",
        response_model=IncidentOut,
    )
    def approve_incident(incident_id: str, payload: ApprovalIn) -> IncidentOut:
        with state.lock:
            result = state.results.get(incident_id)
        if result is None:
            raise HTTPException(status_code=404, detail="incident not found")
        try:
            state.agent.approve(
                result,
                payload.action_ids or None,
                approver=payload.approver,
                comment=payload.comment,
            )
        except InvalidTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _to_out(result)

    @application.post(
        "/api/v1/incidents/{incident_id}/reject",
        response_model=IncidentOut,
    )
    def reject_incident(incident_id: str, payload: RejectIn) -> IncidentOut:
        with state.lock:
            result = state.results.get(incident_id)
        if result is None:
            raise HTTPException(status_code=404, detail="incident not found")
        try:
            state.agent.reject(
                result,
                approver=payload.approver,
                reason=payload.reason,
            )
        except InvalidTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _to_out(result)

    @application.get("/api/v1/audit/verify", response_model=AuditOut)
    def verify_audit() -> AuditOut:
        try:
            state.agent.audit.verify()
        except AuditIntegrityError as exc:
            return AuditOut(ok=False, error=str(exc))
        except FileNotFoundError:
            return AuditOut(ok=False, error="audit file not found")
        return AuditOut(ok=True)

    return application


def app_info() -> dict[str, Any]:
    """Диагностическая информация без запуска сервера."""

    settings = Settings.from_env()
    return {
        "llm_provider": settings.llm_provider,
        "policy_path": str(settings.policy_path),
        "audit_path": str(settings.audit_path),
        "allowed_namespaces": list(settings.allowed_namespaces),
    }
