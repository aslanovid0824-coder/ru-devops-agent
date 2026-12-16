"""Тесты инфраструктурных адаптеров и инструментального слоя."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from devops_agent.adapters.base import AdapterError
from devops_agent.adapters.gitlab import GitLabAdapter
from devops_agent.adapters.kubernetes import KubernetesAdapter
from devops_agent.adapters.prometheus import PrometheusAdapter
from devops_agent.adapters.toolbox import ToolBox
from devops_agent.domain import Action, ActionKind, Incident


def _incident() -> Incident:
    return Incident.create(
        title="test",
        service="payments-api",
        namespace="staging",
        severity="warning",
        description="test",
    )


def test_kubernetes_read_operations() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pods"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "metadata": {"name": "payments-api-1"},
                            "status": {
                                "phase": "Running",
                                "containerStatuses": [{"ready": True, "restartCount": 1}],
                            },
                        }
                    ]
                },
            )
        if request.url.path.endswith("/events"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "type": "Warning",
                            "reason": "Unhealthy",
                            "message": "readiness probe failed",
                            "involvedObject": {"name": "payments-api-1"},
                        }
                    ]
                },
            )
        if request.url.path.endswith("/log"):
            return httpx.Response(200, text="log line")
        return httpx.Response(404)

    client = httpx.Client(base_url="https://k8s.example", transport=httpx.MockTransport(handler))
    adapter = KubernetesAdapter(
        "https://k8s.example", client=client, allowed_namespaces=("staging",)
    )

    pods = adapter.get_pods("staging")
    assert pods[0]["name"] == "payments-api-1"
    assert pods[0]["ready"] is True
    assert pods[0]["restarts"] == 1

    events = adapter.get_events("staging")
    assert events[0]["reason"] == "Unhealthy"

    assert adapter.get_logs("staging", "payments-api-1") == "log line"


def test_kubernetes_namespace_guard() -> None:
    client = httpx.Client(
        base_url="https://k8s.example", transport=httpx.MockTransport(lambda r: httpx.Response(200))
    )
    adapter = KubernetesAdapter(
        "https://k8s.example", client=client, allowed_namespaces=("staging",)
    )
    with pytest.raises(AdapterError):
        adapter.get_pods("production")


def test_kubernetes_rollout_restart() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PATCH"
        return httpx.Response(200, json={"metadata": {"name": "payments-api"}})

    client = httpx.Client(base_url="https://k8s.example", transport=httpx.MockTransport(handler))
    adapter = KubernetesAdapter(
        "https://k8s.example", client=client, allowed_namespaces=("staging",)
    )
    result = adapter.rollout_restart("staging", "payments-api", dry_run=True)
    assert result["name"] == "payments-api"
    assert result["dry_run"] is True


def test_prometheus_query() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": "success", "data": {"resultType": "vector", "result": []}},
        )

    client = httpx.Client(base_url="https://prom.example/", transport=httpx.MockTransport(handler))
    adapter = PrometheusAdapter("https://prom.example", client=client)
    assert adapter.query("up")["resultType"] == "vector"


def test_prometheus_error_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "error", "error": "bad query"})

    client = httpx.Client(base_url="https://prom.example/", transport=httpx.MockTransport(handler))
    adapter = PrometheusAdapter("https://prom.example", client=client)
    with pytest.raises(AdapterError):
        adapter.query("bad")


def test_gitlab_pipeline_and_log() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pipelines/7"):
            return httpx.Response(
                200,
                json={"id": 7, "status": "failed", "ref": "main", "sha": "abc", "web_url": "u"},
            )
        if request.url.path.endswith("/jobs/11/trace"):
            return httpx.Response(200, text="line1\nline2")
        return httpx.Response(404)

    client = httpx.Client(
        base_url="https://gitlab.example/api/v4/", transport=httpx.MockTransport(handler)
    )
    adapter = GitLabAdapter("https://gitlab.example", "token", "42", client=client)
    pipeline = adapter.get_pipeline(7)
    assert pipeline["status"] == "failed"
    assert adapter.get_job_log(11) == "line1\nline2"


class FakeKubernetes:
    name = "kubernetes"

    def get_pods(
        self, namespace: str, *, label_selector: str | None = None
    ) -> list[dict[str, Any]]:
        return [{"name": "payments-api-1", "phase": "Running", "ready": True, "restarts": 0}]

    def get_events(self, namespace: str, *, limit: int = 20) -> list[dict[str, Any]]:
        return [
            {"type": "Warning", "reason": "Unhealthy", "message": "probe failed", "object": "pod"}
        ]

    def get_logs(self, namespace: str, pod: str, *, tail: int = 200) -> str:
        return "log"

    def rollout_restart(
        self, namespace: str, deployment: str, *, dry_run: bool = True
    ) -> dict[str, Any]:
        return {"name": deployment, "namespace": namespace, "dry_run": dry_run}


class FakePrometheus:
    name = "prometheus"

    def query(self, promql: str) -> dict[str, Any]:
        return {"resultType": "vector", "result": []}


def test_toolbox_read_context_and_execute() -> None:
    toolbox = ToolBox(kubernetes=FakeKubernetes(), prometheus=FakePrometheus())  # type: ignore[arg-type]
    incident = _incident()
    context = toolbox.read_context(incident)
    assert any("Kubernetes pods" in item for item in context)
    assert any("Prometheus" in item for item in context)

    read_action = Action.create(
        kind=ActionKind.READ,
        tool="prometheus.query",
        command="query: rate(http_requests_total[5m])",
        target="service/payments-api",
        description="check errors",
        metadata={"namespace": "staging"},
    )
    result = toolbox.execute(read_action)
    assert result.ok is True


def test_toolbox_unknown_tool_fails() -> None:
    toolbox = ToolBox()
    action = Action.create(
        kind=ActionKind.READ,
        tool="unknown.tool",
        command="x",
        target="y",
        description="z",
    )
    result = toolbox.execute(action)
    assert result.ok is False
