"""Тесты HTTP API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from devops_agent.api.app import create_app
from devops_agent.orchestrator.agent import DevOpsAgent


def _payload() -> dict[str, object]:
    return {
        "title": "payments-api degradation",
        "service": "payments-api",
        "namespace": "staging",
        "severity": "critical",
        "description": "5xx rate 18%",
        "labels": {"pipeline_id": "1042"},
    }


def test_incident_lifecycle(agent: DevOpsAgent) -> None:
    client = TestClient(create_app(agent=agent))

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["llm"] == "mock"

    created = client.post("/api/v1/incidents", json=_payload())
    assert created.status_code == 201
    body = created.json()
    assert body["requires_approval"] is True
    assert body["actions"]

    incident_id = body["id"]
    fetched = client.get(f"/api/v1/incidents/{incident_id}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == incident_id

    approved = client.post(
        f"/api/v1/incidents/{incident_id}/approve",
        json={"approver": "operator", "comment": "ok"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "completed"

    audit = client.get("/api/v1/audit/verify")
    assert audit.status_code == 200
    assert audit.json()["ok"] is True


def test_reject_endpoint(agent: DevOpsAgent) -> None:
    client = TestClient(create_app(agent=agent))
    body = client.post("/api/v1/incidents", json=_payload()).json()
    rejected = client.post(
        f"/api/v1/incidents/{body['id']}/reject",
        json={"approver": "operator", "reason": "freeze"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"


def test_not_found(agent: DevOpsAgent) -> None:
    client = TestClient(create_app(agent=agent))
    assert client.get("/api/v1/incidents/unknown").status_code == 404
    assert (
        client.post(
            "/api/v1/incidents/unknown/approve",
            json={"approver": "operator"},
        ).status_code
        == 404
    )


def test_conflict_on_second_approval(agent: DevOpsAgent) -> None:
    client = TestClient(create_app(agent=agent))
    body = client.post("/api/v1/incidents", json=_payload()).json()
    first = client.post(
        f"/api/v1/incidents/{body['id']}/approve",
        json={"approver": "operator"},
    )
    assert first.status_code == 200
    second = client.post(
        f"/api/v1/incidents/{body['id']}/approve",
        json={"approver": "operator"},
    )
    assert second.status_code == 409
