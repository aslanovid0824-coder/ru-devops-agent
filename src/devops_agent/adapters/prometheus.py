"""Адаптер Prometheus HTTP API.

Используется только чтение: instant-запросы, range-запросы и список алертов.
Никаких административных операций адаптер не выполняет.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import httpx

from devops_agent.adapters.base import AdapterError


class PrometheusAdapter:
    """Минимальный клиент Prometheus для сбора метрик инцидента."""

    name = "prometheus"

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        timeout: float = 15.0,
        client: httpx.Client | None = None,
    ):
        if client is None and not base_url:
            raise ValueError("Prometheus base_url is required")
        if client is not None:
            self._client = client
        else:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            self._client = httpx.Client(
                base_url=base_url.rstrip("/") + "/",
                headers=headers,
                timeout=timeout,
            )

    def _request(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.get(urljoin(str(self._client.base_url), path), params=params)
        except httpx.HTTPError as exc:
            raise AdapterError(f"Prometheus request failed: {exc}") from exc
        if response.status_code >= 400:
            raise AdapterError(
                f"Prometheus returned HTTP {response.status_code}: {response.text[:300]}"
            )
        payload = response.json()
        if payload.get("status") != "success":
            raise AdapterError(f"Prometheus error: {payload.get('error', 'unknown error')}")
        return dict(payload.get("data", {}))

    def query(self, promql: str) -> dict[str, Any]:
        """Выполняет instant-запрос PromQL."""

        return self._request("api/v1/query", {"query": promql})

    def query_range(
        self,
        promql: str,
        *,
        start: float,
        end: float,
        step: str = "60s",
    ) -> dict[str, Any]:
        """Выполняет range-запрос PromQL."""

        return self._request(
            "api/v1/query_range",
            {"query": promql, "start": start, "end": end, "step": step},
        )

    def alerts(self) -> list[dict[str, Any]]:
        """Возвращает активные алерты."""

        data = self._request("api/v1/alerts", {})
        return list(data.get("alerts", []))
