"""Инструментальный слой: маршрутизация действий к адаптерам.

Класс :class:`ToolBox` — единственное место, где действие агента превращается
в вызов конкретного API. Оркестратор не знает, как устроен Kubernetes или
GitLab, и не может выполнить произвольную команду в обход этого слоя.
"""

from __future__ import annotations

import json
import re
from typing import Any

from devops_agent.adapters.base import AdapterError, ToolResult
from devops_agent.adapters.gitlab import GitLabAdapter
from devops_agent.adapters.kubernetes import KubernetesAdapter
from devops_agent.adapters.prometheus import PrometheusAdapter
from devops_agent.domain import Action, Incident


def _object_name(target: str) -> str:
    value = target.strip()
    if "/" in value:
        value = value.rsplit("/", 1)[-1]
    return value


def _first_int(*values: str) -> int | None:
    for value in values:
        match = re.search(r"\d+", value)
        if match:
            return int(match.group(0))
    return None


def _short_json(payload: Any, *, limit: int = 2000) -> str:
    text = json.dumps(payload, ensure_ascii=False, default=str)
    return text[:limit]


class ToolBox:
    """Набор адаптеров с единым интерфейсом выполнения действий."""

    def __init__(
        self,
        *,
        kubernetes: KubernetesAdapter | None = None,
        prometheus: PrometheusAdapter | None = None,
        gitlab: GitLabAdapter | None = None,
    ):
        self._kubernetes = kubernetes
        self._prometheus = prometheus
        self._gitlab = gitlab

    @property
    def adapters(self) -> tuple[str, ...]:
        names: list[str] = []
        if self._kubernetes:
            names.append(self._kubernetes.name)
        if self._prometheus:
            names.append(self._prometheus.name)
        if self._gitlab:
            names.append(self._gitlab.name)
        return tuple(names)

    def read_context(self, incident: Incident) -> list[str]:
        """Собирает read-only контекст, устойчивый к недоступности сервисов."""

        parts: list[str] = []

        if self._kubernetes:
            try:
                pods = self._kubernetes.get_pods(
                    incident.namespace,
                    label_selector=f"app={incident.service}",
                )
                if not pods:
                    pods = self._kubernetes.get_pods(incident.namespace)
                summary = ", ".join(
                    f"{pod['name']} ({pod['phase']}, ready={pod['ready']}, "
                    f"restarts={pod['restarts']})"
                    for pod in pods[:10]
                )
                parts.append(f"Kubernetes pods: {summary or 'не найдены'}")
            except AdapterError as exc:
                parts.append(f"Kubernetes pods: ошибка — {exc}")

            try:
                events = self._kubernetes.get_events(incident.namespace)
                summary = "; ".join(
                    f"{event['type']}/{event['reason']}: {event['message']}"
                    for event in events[-5:]
                )
                parts.append(f"Kubernetes events: {summary or 'событий нет'}")
            except AdapterError as exc:
                parts.append(f"Kubernetes events: ошибка — {exc}")

        if self._prometheus:
            query = f'rate(http_requests_total{{service="{incident.service}"}}[5m])'
            try:
                data = self._prometheus.query(query)
                parts.append(f"Prometheus {query}: {_short_json(data, limit=600)}")
            except AdapterError as exc:
                parts.append(f"Prometheus: ошибка — {exc}")

        if self._gitlab and incident.labels.get("pipeline_id"):
            try:
                pipeline = self._gitlab.get_pipeline(int(incident.labels["pipeline_id"]))
                parts.append(f"GitLab pipeline: {_short_json(pipeline, limit=600)}")
            except (AdapterError, ValueError) as exc:
                parts.append(f"GitLab pipeline: ошибка — {exc}")

        return parts or ["Контекст не собран: адаптеры не настроены"]

    def execute(self, action: Action, *, dry_run: bool = False) -> ToolResult:
        """Выполняет действие по имени инструмента."""

        try:
            return self._execute(action, dry_run=dry_run)
        except AdapterError as exc:
            return ToolResult.failure(action.tool, str(exc), dry_run=dry_run)
        except Exception as exc:  # pragma: no cover - defensive boundary
            return ToolResult.failure(
                action.tool,
                f"непредвиденная ошибка инструмента: {exc}",
                dry_run=dry_run,
            )

    def _execute(self, action: Action, *, dry_run: bool) -> ToolResult:
        tool = action.tool
        name = _object_name(action.target)

        if tool == "kubernetes.logs":
            if not self._kubernetes:
                return ToolResult.failure(tool, "Kubernetes adapter не настроен", dry_run=dry_run)
            pods = self._kubernetes.get_pods(
                action.metadata.get("namespace") or "", label_selector=f"app={name}"
            )
            if not pods:
                return ToolResult.failure(tool, f"pod'ы для {name!r} не найдены", dry_run=dry_run)
            logs = self._kubernetes.get_logs(
                action.metadata.get("namespace", ""),
                pods[0]["name"],
                tail=200,
            )
            return ToolResult.success(tool, logs, dry_run=dry_run)

        if tool in {"kubernetes.get", "kubernetes.events"}:
            if not self._kubernetes:
                return ToolResult.failure(tool, "Kubernetes adapter не настроен", dry_run=dry_run)
            namespace = action.metadata.get("namespace", "")
            if tool == "kubernetes.events":
                payload: Any = self._kubernetes.get_events(namespace)
            else:
                payload = self._kubernetes.get_pods(namespace)
            return ToolResult.success(tool, _short_json(payload), dry_run=dry_run)

        if tool in {"kubernetes.dry_run", "kubernetes.rollout_restart"}:
            if not self._kubernetes:
                return ToolResult.failure(tool, "Kubernetes adapter не настроен", dry_run=dry_run)
            namespace = action.metadata.get("namespace", "")
            payload = self._kubernetes.rollout_restart(
                namespace,
                name,
                dry_run=dry_run or tool == "kubernetes.dry_run",
            )
            return ToolResult.success(tool, _short_json(payload), dry_run=dry_run)

        if tool == "prometheus.query":
            if not self._prometheus:
                return ToolResult.failure(tool, "Prometheus adapter не настроен", dry_run=dry_run)
            query = action.command.strip()
            if query.lower().startswith("query:"):
                query = query.split(":", 1)[1].strip()
            return ToolResult.success(
                tool, _short_json(self._prometheus.query(query)), dry_run=dry_run
            )

        if tool == "gitlab.pipeline":
            if not self._gitlab:
                return ToolResult.failure(tool, "GitLab adapter не настроен", dry_run=dry_run)
            pipeline_id = _first_int(action.target, action.command)
            if pipeline_id is None:
                return ToolResult.failure(tool, "не найден идентификатор pipeline", dry_run=dry_run)
            return ToolResult.success(
                tool,
                _short_json(self._gitlab.get_pipeline(pipeline_id)),
                dry_run=dry_run,
            )

        if tool == "gitlab.job_log":
            if not self._gitlab:
                return ToolResult.failure(tool, "GitLab adapter не настроен", dry_run=dry_run)
            job_id = _first_int(action.target, action.command)
            if job_id is None:
                return ToolResult.failure(tool, "не найден идентификатор job", dry_run=dry_run)
            return ToolResult.success(tool, self._gitlab.get_job_log(job_id), dry_run=dry_run)

        if tool == "gitlab.retry_job":
            if not self._gitlab:
                return ToolResult.failure(tool, "GitLab adapter не настроен", dry_run=dry_run)
            job_id = _first_int(action.target, action.command)
            if job_id is None:
                return ToolResult.failure(tool, "не найден идентификатор job", dry_run=dry_run)
            return ToolResult.success(
                tool,
                _short_json(self._gitlab.retry_job(job_id)),
                dry_run=dry_run,
            )

        if tool == "shell.safe":
            return ToolResult.failure(
                tool,
                "shell.safe не реализован в MVP: произвольные команды запрещены",
                dry_run=dry_run,
            )

        return ToolResult.failure(tool, f"инструмент {tool!r} не поддерживается", dry_run=dry_run)
