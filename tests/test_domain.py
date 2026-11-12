"""Тесты доменных моделей."""

from __future__ import annotations

import pytest

from devops_agent.domain import (
    Action,
    ActionKind,
    Diagnosis,
    Incident,
    RiskLevel,
    TaskStatus,
)


def _incident() -> Incident:
    return Incident.create(
        title="test",
        service="payments-api",
        namespace="staging",
        severity="warning",
        description="test incident",
    )


def test_risk_level_ordering() -> None:
    assert RiskLevel.HIGH >= RiskLevel.MEDIUM
    assert RiskLevel.CRITICAL >= RiskLevel.HIGH
    assert not (RiskLevel.LOW >= RiskLevel.HIGH)


def test_diagnosis_rejects_invalid_confidence() -> None:
    with pytest.raises(ValueError):
        Diagnosis(
            incident_id=_incident().id,
            summary="summary",
            root_cause="cause",
            confidence=1.5,
        )


def test_action_create_sets_defaults() -> None:
    action = Action.create(
        kind=ActionKind.READ,
        tool="prometheus.query",
        command="up",
        target="service/payments-api",
        description="check availability",
    )
    assert action.risk is RiskLevel.LOW
    assert action.reversible is True
    assert action.dry_run_supported is True
    assert action.metadata == {}


def test_incident_defaults() -> None:
    incident = _incident()
    assert incident.status is TaskStatus.NEW
    assert incident.diagnosis is None
    assert incident.approved_by is None
    assert incident.labels == {}


def test_incident_with_status_returns_new_object() -> None:
    incident = _incident()
    updated = incident.with_status(TaskStatus.COLLECTING)
    assert updated is not incident
    assert updated.status is TaskStatus.COLLECTING
    assert incident.status is TaskStatus.NEW
