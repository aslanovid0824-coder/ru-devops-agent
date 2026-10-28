"""Append-only журнал аудита.

Каждая запись содержит хеш предыдущей записи, поэтому удаление или изменение
любой строки ломает цепочку и обнаруживается при проверке. Формат — JSONL:
удобно читать построчно, хранить в SIEM и передавать в неизменяемое хранилище.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from devops_agent.domain import Actor, AuditEvent, utcnow

GENESIS_HASH = "0" * 64


class AuditIntegrityError(RuntimeError):
    """Цепочка хешей журнала нарушена."""


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


class AuditLog:
    """Потокобезопасный журнал аудита в формате JSONL."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._last_hash = GENESIS_HASH
        self._sequence = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size > 0:
            events = self.read_all()
            if events:
                self._last_hash = events[-1].hash
                self._sequence = events[-1].sequence

    @staticmethod
    def _event_hash(
        *,
        sequence: int,
        event_type: str,
        actor: Actor,
        payload: dict[str, Any],
        created_at: str,
        previous_hash: str,
    ) -> str:
        material = "|".join(
            (
                previous_hash,
                str(sequence),
                event_type,
                actor.value,
                created_at,
                _canonical(payload),
            )
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def record(self, event_type: str, actor: Actor, payload: dict[str, Any]) -> AuditEvent:
        """Добавляет событие и возвращает его представление."""

        with self._lock:
            self._sequence += 1
            created_at = utcnow()
            created_iso = created_at.isoformat()
            event_hash = self._event_hash(
                sequence=self._sequence,
                event_type=event_type,
                actor=actor,
                payload=payload,
                created_at=created_iso,
                previous_hash=self._last_hash,
            )
            event = AuditEvent(
                sequence=self._sequence,
                event_type=event_type,
                actor=actor,
                payload=payload,
                created_at=created_at,
                previous_hash=self._last_hash,
                hash=event_hash,
            )
            line = {
                "sequence": event.sequence,
                "event_type": event.event_type,
                "actor": event.actor.value,
                "payload": event.payload,
                "created_at": created_iso,
                "previous_hash": event.previous_hash,
                "hash": event.hash,
            }
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(_canonical(line) + "\n")
            self._last_hash = event_hash
            return event

    def read_all(self) -> list[AuditEvent]:
        """Читает все события. Битые строки считаются нарушением целостности."""

        events: list[AuditEvent] = []
        if not self.path.exists():
            return events
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, raw in enumerate(handle, 1):
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                    events.append(
                        AuditEvent(
                            sequence=int(item["sequence"]),
                            event_type=str(item["event_type"]),
                            actor=Actor(str(item["actor"])),
                            payload=dict(item["payload"]),
                            created_at=datetime.fromisoformat(str(item["created_at"])),
                            previous_hash=str(item["previous_hash"]),
                            hash=str(item["hash"]),
                        )
                    )
                except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
                    raise AuditIntegrityError(
                        f"invalid audit record at line {line_number}: {exc}"
                    ) from exc
        return events

    def verify(self) -> bool:
        """Проверяет последовательность и хеши. Бросает AuditIntegrityError."""

        events = self.read_all()
        previous = GENESIS_HASH
        for expected_sequence, event in enumerate(events, 1):
            if event.sequence != expected_sequence:
                raise AuditIntegrityError(
                    f"unexpected sequence {event.sequence}, expected {expected_sequence}"
                )
            if event.previous_hash != previous:
                raise AuditIntegrityError(f"broken previous_hash at sequence {event.sequence}")
            expected_hash = self._event_hash(
                sequence=event.sequence,
                event_type=event.event_type,
                actor=event.actor,
                payload=event.payload,
                created_at=event.created_at.isoformat(),
                previous_hash=event.previous_hash,
            )
            if event.hash != expected_hash:
                raise AuditIntegrityError(f"hash mismatch at sequence {event.sequence}")
            previous = event.hash
        return True
