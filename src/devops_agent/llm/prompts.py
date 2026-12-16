"""Промпты и безопасный разбор структурированного ответа модели.

Модель — недоверенный компонент. Её ответ валидируется по схеме, ограничивается
число действий, а каждое действие затем проходит через PolicyEngine.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from devops_agent.domain import Action, ActionKind, Diagnosis, Evidence, Incident, RiskLevel
from devops_agent.llm.base import LLMError, Message

SYSTEM_PROMPT = """Ты — DevOps/SRE-агент. Твоя задача — диагностировать инцидент и предложить
безопасный план устранения. Работай только с предоставленным контекстом.

Правила:
1. Не выдумывай факты и доказательства. Если данных недостаточно, снизь confidence.
2. Не предлагай действия в production, если это явно не разрешено контекстом.
3. Не предлагай destroy/delete/force-push и другие необратимые операции.
4. Изменяющие действия должны быть обратимыми и поддерживать dry-run.
5. Верни ТОЛЬКО валидный JSON без markdown-обёртки и комментариев.

Схема ответа:
{
  "summary": "краткое описание ситуации",
  "root_cause": "наиболее вероятная причина",
  "confidence": 0.0,
  "hypotheses": ["альтернативная гипотеза"],
  "actions": [
    {
      "kind": "read|plan|mutate|destroy",
      "tool": "kubernetes.logs|kubernetes.get|kubernetes.dry_run|
kubernetes.rollout_restart|prometheus.query|gitlab.pipeline|shell.safe",
      "command": "точная команда или запрос",
      "target": "объект воздействия",
      "description": "зачем это действие",
      "risk": "low|medium|high|critical",
      "reversible": true,
      "dry_run_supported": true
    }
  ]
}
"""


def build_diagnosis_messages(
    incident: Incident,
    *,
    context: Sequence[str] = (),
    documents: Sequence[str] = (),
) -> list[Message]:
    incident_json = json.dumps(
        {
            "id": str(incident.id),
            "title": incident.title,
            "service": incident.service,
            "namespace": incident.namespace,
            "severity": incident.severity,
            "description": incident.description,
            "labels": incident.labels,
        },
        ensure_ascii=False,
        indent=2,
    )
    context_block = "\n".join(f"- {item}" for item in context) or "- контекст не собран"
    docs_block = "\n".join(f"- {item}" for item in documents) or "- документы не найдены"
    user = (
        f"INCIDENT_JSON:\n{incident_json}\n\n"
        f"СОБРАННЫЙ КОНТЕКСТ:\n{context_block}\n\n"
        f"ФРАГМЕНТЫ ДОКУМЕНТАЦИИ (RAG):\n{docs_block}\n\n"
        "Предложи диагностику и минимальный безопасный план. "
        "Сначала собери доказательства read-only действиями, затем — план и изменение."
    )
    return [Message("system", SYSTEM_PROMPT), Message("user", user)]


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise LLMError("model response does not contain a JSON object")
    candidate = cleaned[start : end + 1]
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise LLMError(f"invalid JSON from model: {exc}") from exc
    if not isinstance(payload, dict):
        raise LLMError("model response must be a JSON object")
    return payload


def parse_diagnosis(text: str, incident_id: UUID, *, max_actions: int = 5) -> Diagnosis:
    payload = _extract_json(text)
    summary = str(payload.get("summary", "")).strip()
    root_cause = str(payload.get("root_cause", "")).strip()
    if not summary or not root_cause:
        raise LLMError("diagnosis must contain summary and root_cause")
    try:
        confidence = float(payload.get("confidence", 0.0))
    except (TypeError, ValueError) as exc:
        raise LLMError("confidence must be a number") from exc
    if not 0.0 <= confidence <= 1.0:
        raise LLMError("confidence must be between 0 and 1")

    raw_hypotheses = payload.get("hypotheses") or []
    if not isinstance(raw_hypotheses, list):
        raise LLMError("hypotheses must be a list")
    hypotheses = [str(item).strip() for item in raw_hypotheses if str(item).strip()][:10]

    raw_evidence = payload.get("evidence") or []
    evidence: list[Evidence] = []
    if isinstance(raw_evidence, list):
        for item in raw_evidence[:10]:
            if isinstance(item, dict) and item.get("source") and item.get("summary"):
                raw_payload = item.get("payload")
                payload_data: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}
                evidence.append(
                    Evidence(
                        source=str(item["source"]),
                        summary=str(item["summary"]),
                        payload=payload_data,
                    )
                )

    raw_actions = payload.get("actions") or []
    if not isinstance(raw_actions, list):
        raise LLMError("actions must be a list")
    if len(raw_actions) > max_actions:
        raise LLMError(f"too many actions: {len(raw_actions)} > {max_actions}")
    actions: list[Action] = []
    for item in raw_actions:
        if not isinstance(item, dict):
            raise LLMError("each action must be an object")
        try:
            kind = ActionKind(str(item["kind"]))
            risk = RiskLevel(str(item.get("risk", "medium")))
        except (KeyError, ValueError) as exc:
            raise LLMError("action has invalid kind or risk") from exc
        fields = {
            key: str(item.get(key, "")).strip()
            for key in ("tool", "command", "target", "description")
        }
        if not all(fields.values()):
            raise LLMError("action is missing required fields")
        actions.append(
            Action.create(
                kind=kind,
                tool=fields["tool"],
                command=fields["command"],
                target=fields["target"],
                description=fields["description"],
                risk=risk,
                reversible=bool(item.get("reversible", True)),
                dry_run_supported=bool(item.get("dry_run_supported", True)),
                metadata={"namespace": str(item.get("namespace", ""))}
                if item.get("namespace")
                else {},
            )
        )
    return Diagnosis(
        incident_id=incident_id,
        summary=summary,
        root_cause=root_cause,
        confidence=confidence,
        evidence=evidence,
        hypotheses=hypotheses,
        actions=actions,
    )
