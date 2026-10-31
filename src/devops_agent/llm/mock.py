"""Детерминированный mock-провайдер для демо, тестов и работы без сети."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from devops_agent.llm.base import Message


class MockLLMClient:
    """Возвращает правдоподобный JSON-диагноз без обращения к внешним API."""

    name = "mock"

    def __init__(self, *, response: str | None = None):
        self._response = response

    def complete(
        self,
        messages: Sequence[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> str:
        if self._response is not None:
            return self._response
        text = "\n".join(m.content for m in messages)
        match = re.search(r"INCIDENT_JSON:\s*(\{.*?\})\s*СОБРАННЫЙ", text, re.DOTALL)
        incident: dict[str, object] = {}
        if match:
            try:
                incident = json.loads(match.group(1))
            except json.JSONDecodeError:
                incident = {}
        service = str(incident.get("service", "payments-api"))
        namespace = str(incident.get("namespace", "staging"))
        severity = str(incident.get("severity", "warning"))
        description = str(incident.get("description", "рост ошибок 5xx и задержек"))
        return json.dumps(
            {
                "summary": f"Сервис {service} в namespace {namespace}: {description}",
                "root_cause": (
                    "Наиболее вероятна деградация pod'ов после выката: "
                    "недостаточно ресурсов или неудачный rollout."
                ),
                "confidence": 0.62 if severity.lower() in {"warning", "medium"} else 0.5,
                "hypotheses": [
                    "Недостаток CPU/памяти у pod'ов после изменения лимитов.",
                    "Ошибка в новом образе, приводящая к падению health-check.",
                    "Внешняя зависимость отвечает медленно, ошибки каскадируются.",
                ],
                "evidence": [
                    {
                        "source": "prometheus",
                        "summary": "Рост доли 5xx и p95 latency за последние 15 минут",
                    },
                    {
                        "source": "kubernetes",
                        "summary": "У части pod'ов превышены requests/limits или идут рестарты",
                    },
                ],
                "actions": [
                    {
                        "kind": "read",
                        "tool": "kubernetes.logs",
                        "command": f"kubectl logs deployment/{service} -n {namespace} --tail=200",
                        "target": f"deployment/{service}",
                        "description": "Собрать логи и найти стек ошибок",
                        "risk": "low",
                        "reversible": True,
                        "dry_run_supported": True,
                    },
                    {
                        "kind": "read",
                        "tool": "prometheus.query",
                        "command": (
                            'query: rate(http_requests_total{status=~"5.."}[5m]) '
                            f'{{service="{service}"}}'
                        ),
                        "target": f"service/{service}",
                        "description": "Подтвердить рост ошибок по метрикам",
                        "risk": "low",
                        "reversible": True,
                        "dry_run_supported": True,
                    },
                    {
                        "kind": "plan",
                        "tool": "kubernetes.dry_run",
                        "command": (
                            f"kubectl rollout restart deployment/{service} "
                            f"-n {namespace} --dry-run=server"
                        ),
                        "target": f"deployment/{service}",
                        "description": "Проверить допустимость перезапуска без изменений",
                        "risk": "low",
                        "reversible": True,
                        "dry_run_supported": True,
                    },
                    {
                        "kind": "mutate",
                        "tool": "kubernetes.rollout_restart",
                        "command": f"kubectl rollout restart deployment/{service} -n {namespace}",
                        "target": f"deployment/{service}",
                        "description": "Перезапустить deployment для восстановления pod'ов",
                        "risk": "medium",
                        "reversible": True,
                        "dry_run_supported": False,
                    },
                ],
            },
            ensure_ascii=False,
        )
