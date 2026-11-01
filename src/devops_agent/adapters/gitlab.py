"""Адаптер GitLab API для диагностики CI/CD.

MVP поддерживает чтение статуса pipeline, списка job'ов, лога job'а и
повторный запуск упавшего job'а. Повторный запуск относится к изменяющим
действиям и проходит через approval-gate оркестратора.
"""

from __future__ import annotations

from typing import Any

import httpx

from devops_agent.adapters.base import AdapterError


class GitLabAdapter:
    """Минимальный клиент GitLab CI/CD API."""

    name = "gitlab"

    def __init__(
        self,
        base_url: str,
        token: str,
        project_id: str,
        *,
        timeout: float = 15.0,
        client: httpx.Client | None = None,
    ):
        if client is None and (not base_url or not token or not project_id):
            raise ValueError("GitLab base_url, token and project_id are required")
        self._project_id = project_id
        if client is not None:
            self._client = client
        else:
            self._client = httpx.Client(
                base_url=base_url.rstrip("/") + "/api/v4/",
                headers={"PRIVATE-TOKEN": token},
                timeout=timeout,
            )

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise AdapterError(f"GitLab request failed: {exc}") from exc
        if response.status_code >= 400:
            raise AdapterError(
                f"GitLab returned HTTP {response.status_code}: {response.text[:300]}"
            )
        return response

    def get_pipeline(self, pipeline_id: int) -> dict[str, Any]:
        """Возвращает статус pipeline."""

        response = self._request(
            "GET",
            f"projects/{self._project_id}/pipelines/{pipeline_id}",
        )
        payload = response.json()
        return {
            "id": payload.get("id"),
            "status": payload.get("status"),
            "ref": payload.get("ref"),
            "sha": payload.get("sha"),
            "web_url": payload.get("web_url"),
        }

    def list_jobs(self, pipeline_id: int) -> list[dict[str, Any]]:
        """Возвращает job'ы pipeline с их статусами."""

        response = self._request(
            "GET",
            f"projects/{self._project_id}/pipelines/{pipeline_id}/jobs",
        )
        return [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "status": item.get("status"),
                "stage": item.get("stage"),
                "failure_reason": item.get("failure_reason"),
            }
            for item in response.json()
        ]

    def get_job_log(self, job_id: int, *, tail: int = 200) -> str:
        """Возвращает последние строки лога job'а."""

        response = self._request("GET", f"projects/{self._project_id}/jobs/{job_id}/trace")
        lines = response.text.splitlines()
        return "\n".join(lines[-tail:])

    def retry_job(self, job_id: int) -> dict[str, Any]:
        """Повторно запускает job (изменяющее действие)."""

        response = self._request("POST", f"projects/{self._project_id}/jobs/{job_id}/retry")
        payload = response.json()
        return {"id": payload.get("id"), "status": payload.get("status")}
