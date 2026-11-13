"""Интеграционные тесты оркестратора."""

from __future__ import annotations

import json

import pytest

from devops_agent.adapters.mock import MockToolBox
from devops_agent.audit.log import AuditLog
from devops_agent.domain import ActionKind, Incident, TaskStatus
from devops_agent.llm.mock import MockLLMClient
from devops_agent.orchestrator.agent import DevOpsAgent
from devops_agent.orchestrator.state_machine import InvalidTransition
from devops_agent.policy.engine import Effect, PolicyEngine


def _incident() -> Incident:
    return Incident.create(
        title="payments-api degradation",
        service="payments-api",
        namespace="staging",
        severity="critical",
        description="5xx rate 18%, p95 latency 2.4s",
    )


def _llm_with_actions(actions: list[dict[str, object]]) -> MockLLMClient:
    payload = {
        "summary": "summary",
        "root_cause": "root cause",
        "confidence": 0.5,
        "hypotheses": ["h1"],
        "actions": actions,
    }
    return MockLLMClient(response=json.dumps(payload, ensure_ascii=False))


def _read_action() -> dict[str, object]:
    return {
        "kind": "read",
        "tool": "prometheus.query",
        "command": "query: up",
        "target": "service/payments-api",
        "description": "check availability",
        "risk": "low",
        "reversible": True,
        "dry_run_supported": True,
    }


def _destroy_action() -> dict[str, object]:
    return {
        "kind": "destroy",
        "tool": "kubectl.delete",
        "command": "kubectl delete namespace staging",
        "target": "namespace/staging",
        "description": "delete namespace",
        "risk": "critical",
        "reversible": False,
        "dry_run_supported": False,
    }


def _agent(policy: PolicyEngine, audit: AuditLog, llm: MockLLMClient) -> DevOpsAgent:
    return DevOpsAgent(
        llm=llm,
        policy=policy,
        audit=audit,
        toolbox=MockToolBox(),
        retriever=None,
    )


def test_diagnose_stops_before_mutation(agent: DevOpsAgent) -> None:
    result = agent.diagnose(_incident())
    assert result.state is TaskStatus.AWAITING_APPROVAL
    assert result.needs_approval is True
    assert result.diagnosis is not None
    assert any(item.action.kind is ActionKind.MUTATE for item in result.planned)
    assert any(item.decision.effect is Effect.REQUIRE_APPROVAL for item in result.planned)
    agent.audit.verify()


def test_approve_executes_confirmed_actions(agent: DevOpsAgent) -> None:
    result = agent.diagnose(_incident())
    action_ids = [str(item.action.id) for item in result.allowed_actions]
    agent.approve(result, action_ids, approver="operator", comment="looks safe")
    assert result.state is TaskStatus.COMPLETED
    assert result.needs_approval is False
    assert result.approvals
    assert any(item.action.kind is ActionKind.MUTATE for item, _ in result.executed)
    assert all(tool_result.ok for _, tool_result in result.executed)
    agent.audit.verify()


def test_approve_subset_skips_other_actions(agent: DevOpsAgent) -> None:
    result = agent.diagnose(_incident())
    read_id = next(
        str(item.action.id)
        for item in result.allowed_actions
        if item.action.kind is ActionKind.READ
    )
    agent.approve(result, [read_id], approver="operator")
    assert result.state is TaskStatus.COMPLETED
    assert len(result.executed) == 1
    assert result.executed[0][0].action.kind is ActionKind.READ


def test_reject_stops_execution(agent: DevOpsAgent) -> None:
    result = agent.diagnose(_incident())
    agent.reject(result, approver="operator", reason="change window is closed")
    assert result.state is TaskStatus.REJECTED
    assert result.needs_approval is False
    assert result.executed == []
    agent.audit.verify()


def test_all_denied_actions_are_rejected(policy: PolicyEngine, audit: AuditLog) -> None:
    agent = _agent(policy, audit, _llm_with_actions([_destroy_action()]))
    result = agent.diagnose(_incident())
    assert result.state is TaskStatus.REJECTED
    assert result.rejection_reason is not None
    agent.audit.verify()


def test_read_only_plan_is_executed_automatically(policy: PolicyEngine, audit: AuditLog) -> None:
    agent = _agent(policy, audit, _llm_with_actions([_read_action()]))
    result = agent.diagnose(_incident())
    assert result.state is TaskStatus.COMPLETED
    assert result.needs_approval is False
    assert len(result.executed) == 1
    agent.audit.verify()


def test_no_actions_completes_incident(policy: PolicyEngine, audit: AuditLog) -> None:
    agent = _agent(policy, audit, _llm_with_actions([]))
    result = agent.diagnose(_incident())
    assert result.state is TaskStatus.COMPLETED
    assert result.planned == []


def test_invalid_model_response_fails_incident(policy: PolicyEngine, audit: AuditLog) -> None:
    agent = _agent(policy, audit, MockLLMClient(response="not json"))
    result = agent.diagnose(_incident())
    assert result.state is TaskStatus.FAILED
    assert result.error is not None
    agent.audit.verify()


def test_approve_wrong_state_raises(agent: DevOpsAgent) -> None:
    result = agent.diagnose(_incident())
    agent.reject(result, approver="operator", reason="no")
    with pytest.raises(InvalidTransition):
        agent.approve(result, approver="operator")


def test_unknown_action_id_raises(agent: DevOpsAgent) -> None:
    result = agent.diagnose(_incident())
    with pytest.raises(ValueError):
        agent.approve(result, ["unknown"], approver="operator")


def test_empty_approver_is_rejected(agent: DevOpsAgent) -> None:
    result = agent.diagnose(_incident())
    with pytest.raises(ValueError):
        agent.approve(result, approver="   ")
