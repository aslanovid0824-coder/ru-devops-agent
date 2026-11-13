"""Тесты журнала аудита с цепочкой хешей."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from devops_agent.audit.log import AuditIntegrityError, AuditLog
from devops_agent.domain import Actor


def test_chain_is_valid(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    log.record("incident.received", Actor.SYSTEM, {"id": "1"})
    log.record("diagnosis.ready", Actor.AGENT, {"confidence": 0.7})
    log.record("incident.completed", Actor.SYSTEM, {"id": "1"})
    assert log.verify() is True
    events = log.read_all()
    assert [event.sequence for event in events] == [1, 2, 3]
    assert events[1].previous_hash == events[0].hash


def test_reopen_continues_sequence(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    first = AuditLog(path)
    first.record("one", Actor.SYSTEM, {})
    second = AuditLog(path)
    event = second.record("two", Actor.SYSTEM, {})
    assert event.sequence == 2
    assert second.verify() is True


def test_tampering_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.record("one", Actor.SYSTEM, {"value": 1})
    log.record("two", Actor.SYSTEM, {"value": 2})

    lines = path.read_text(encoding="utf-8").splitlines()
    payload = json.loads(lines[0])
    payload["payload"]["value"] = 999
    lines[0] = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(AuditIntegrityError):
        AuditLog(path).verify()


def test_missing_file_is_empty(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "missing.jsonl")
    assert log.read_all() == []
    assert log.verify() is True
