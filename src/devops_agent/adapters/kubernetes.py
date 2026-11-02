"""Адаптер Kubernetes API (read-only + безопасный rollout restart).

Адаптер намеренно не использует kubectl и не выполняет произвольные команды:
только явно перечисленные методы. Это уменьшает поверхность атаки и упрощает
аудит. Для изменения deployment используется JSON Merge Patch с аннотацией
``kubectl.kubernetes.io/restartedAt`` — тот же механизм, что у
``kubectl rollout restart``.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from devops_agent.adapters.base import AdapterError
from devops_agent.domain import utcnow


class KubernetesAdapter:
    """Минимальный клиент Kubernetes API для сценариев диагностики."""

    name = "kubernetes"

    def __init__(
        self,
        base_url: str,
        token: str = "",
        *,
        verify: bool = True,
        timeout: float = 15.0,
        client: httpx.Client | None = None,
        allowed_namespaces: tuple[str, ...] = ("staging", "demo"),
    ):
        if client is None and not base_url:
            raise ValueError("Kubernetes base_url is required")
        self._allowed_namespaces = tuple(allowed_namespaces)
        if client is not None:
            self._client = client
        else:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            self._client = httpx.Client(
                base_url=base_url.rstrip("/"),
                headers=headers,
                verify=verify,
                timeout=timeout,
            )

    def _check_namespace(self, namespace: str) -> None:
        if self._allowed_namespaces and namespace not in self._allowed_namespaces:
            raise AdapterError(
                f"namespace {namespace!r} is outside allowed namespaces "
                f"{self._allowed_namespaces!r}"
            )

    def _get(self, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.get(path, **kwargs)
        except httpx.HTTPError as exc:
            raise AdapterError(f"Kubernetes request failed: {exc}") from exc
        if response.status_code >= 400:
            raise AdapterError(
                f"Kubernetes API returned HTTP {response.status_code}: {response.text[:300]}"
            )
        return response

    def _patch(self, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.patch(path, **kwargs)
        except httpx.HTTPError as exc:
            raise AdapterError(f"Kubernetes request failed: {exc}") from exc
        if response.status_code >= 400:
            raise AdapterError(
                f"Kubernetes API returned HTTP {response.status_code}: {response.text[:300]}"
            )
        return response

    def get_pods(
        self,
        namespace: str,
        *,
        label_selector: str | None = None,
    ) -> list[dict[str, Any]]:
        """Возвращает краткие сведения о pod'ах namespace."""

        self._check_namespace(namespace)
        params = {"labelSelector": label_selector} if label_selector else None
        response = self._get(f"/api/v1/namespaces/{quote(namespace)}/pods", params=params)

        pods: list[dict[str, Any]] = []
        for item in response.json().get("items", []):
            metadata = item.get("metadata", {})
            status = item.get("status", {})
            container_statuses = status.get("containerStatuses", []) or []
            ready = all(container.get("ready", False) for container in container_statuses)
            restarts = sum(
                int(container.get("restartCount", 0)) for container in container_statuses
            )
            pods.append(
                {
                    "name": metadata.get("name", ""),
                    "phase": status.get("phase", "Unknown"),
                    "ready": ready,
                    "restarts": restarts,
                }
            )
        return pods

    def get_events(self, namespace: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """Возвращает последние события namespace (для поиска причин сбоя)."""

        self._check_namespace(namespace)
        response = self._get(f"/api/v1/namespaces/{quote(namespace)}/events")
        items = response.json().get("items", [])
        events = [
            {
                "type": item.get("type", ""),
                "reason": item.get("reason", ""),
                "message": item.get("message", ""),
                "object": item.get("involvedObject", {}).get("name", ""),
            }
            for item in items
        ]
        return events[-limit:]

    def get_logs(
        self,
        namespace: str,
        pod: str,
        *,
        container: str | None = None,
        tail: int = 200,
    ) -> str:
        """Возвращает последние строки лога pod'а."""

        self._check_namespace(namespace)
        params: dict[str, Any] = {"tailLines": tail}
        if container:
            params["container"] = container
        response = self._get(
            f"/api/v1/namespaces/{quote(namespace)}/pods/{quote(pod)}/log",
            params=params,
        )
        return response.text

    def list_deployments(self, namespace: str) -> list[str]:
        """Возвращает имена deployment'ов namespace."""

        self._check_namespace(namespace)
        response = self._get(f"/apis/apps/v1/namespaces/{quote(namespace)}/deployments")
        return [
            item.get("metadata", {}).get("name", "") for item in response.json().get("items", [])
        ]

    def rollout_restart(
        self,
        namespace: str,
        deployment: str,
        *,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Перезапускает deployment через аннотацию restartedAt.

        При ``dry_run=True`` Kubernetes проверяет запрос, но не применяет его
        (параметр ``dryRun=All``).
        """

        self._check_namespace(namespace)
        body = {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {"kubectl.kubernetes.io/restartedAt": utcnow().isoformat()}
                    }
                }
            }
        }
        params = {"dryRun": "All"} if dry_run else None
        response = self._patch(
            f"/apis/apps/v1/namespaces/{quote(namespace)}/deployments/{quote(deployment)}",
            json=body,
            params=params,
            headers={"Content-Type": "application/merge-patch+json"},
        )
        payload = response.json()
        return {
            "name": payload.get("metadata", {}).get("name", deployment),
            "namespace": namespace,
            "dry_run": dry_run,
        }
