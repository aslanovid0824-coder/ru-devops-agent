"""Тесты промптов и безопасного разбора ответа модели."""

from __future__ import annotations

import json

import pytest

from devops_agent.domain import ActionKind, Incident
from devops_agent.llm.base import LLMError
from devops_agent.llm.mock import MockLLMClient
from devops_agent.llm.prompts import build_diagnosis_messages, parse_diagnosis


def _incident() -> Incident:
    return Incident.create(
        title="payments-api degradation",
        service="payments-api",
        namespace="staging",
        severity="critical",
        description="5xx rate 18%, p95 latency 2.4s",
    )


def test_mock_response_parses() -> None:
    incident = _incident()
    messages = build_diagnosis_messages(incident, context=["pods are crashing"])
    raw = MockLLMClient().complete(messages)
    diagnosis = parse_diagnosis(raw, incident.id)
    assert diagnosis.summary
    assert diagnosis.root_cause
    assert 0.0 <= diagnosis.confidence <= 1.0
    assert diagnosis.actions
    assert any(action.kind is ActionKind.MUTATE for action in diagnosis.actions)


def test_markdown_fence_is_stripped() -> None:
    payload = {
        "summary": "summary",
        "root_cause": "cause",
        "confidence": 0.4,
        "hypotheses": ["h1"],
        "actions": [],
    }
    text = "```json\n" + json.dumps(payload) + "\n```"
    diagnosis = parse_diagnosis(text, _incident().id)
    assert diagnosis.confidence == 0.4
    assert diagnosis.hypotheses == ["h1"]


def test_invalid_json_is_rejected() -> None:
    with pytest.raises(LLMError):
        parse_diagnosis("не JSON", _incident().id)


def test_too_many_actions_are_rejected() -> None:
    payload = {
        "summary": "summary",
        "root_cause": "cause",
        "confidence": 0.5,
        "actions": [{} for _ in range(6)],
    }
    with pytest.raises(LLMError):
        parse_diagnosis(json.dumps(payload), _incident().id, max_actions=5)


def test_action_requires_all_fields() -> None:
    payload = {
        "summary": "summary",
        "root_cause": "cause",
        "confidence": 0.5,
        "actions": [
            {
                "kind": "read",
                "tool": "prometheus.query",
                "command": "",
                "target": "service/payments-api",
                "description": "check",
            }
        ],
    }
    with pytest.raises(LLMError):
        parse_diagnosis(json.dumps(payload), _incident().id)
