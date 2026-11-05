"""Явный конечный автомат жизненного цикла инцидента.

Почему не «свободный» агентский цикл: для эксплуатационных действий нужна
предсказуемость. Автомат запрещает, например, перейти к выполнению изменений,
минуя диагностику и согласование.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from devops_agent.domain import TaskStatus, utcnow


class Transition(str, Enum):
    START = "start"
    CONTEXT_READY = "context_ready"
    PLAN_REQUIRES_APPROVAL = "plan_requires_approval"
    PLAN_AUTO_APPROVED = "plan_auto_approved"
    PLAN_REJECTED = "plan_rejected"
    NO_ACTION_NEEDED = "no_action_needed"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTION_SUCCEEDED = "execution_succeeded"
    EXECUTION_FAILED = "execution_failed"
    RETRY = "retry"
    FAIL = "fail"


class InvalidTransition(RuntimeError):
    """Попытка недопустимого перехода."""


_TRANSITIONS: dict[tuple[TaskStatus, Transition], TaskStatus] = {
    (TaskStatus.NEW, Transition.START): TaskStatus.COLLECTING,
    (TaskStatus.COLLECTING, Transition.CONTEXT_READY): TaskStatus.DIAGNOSING,
    (TaskStatus.COLLECTING, Transition.FAIL): TaskStatus.FAILED,
    (TaskStatus.DIAGNOSING, Transition.PLAN_REQUIRES_APPROVAL): TaskStatus.AWAITING_APPROVAL,
    (TaskStatus.DIAGNOSING, Transition.PLAN_AUTO_APPROVED): TaskStatus.EXECUTING,
    (TaskStatus.DIAGNOSING, Transition.PLAN_REJECTED): TaskStatus.REJECTED,
    (TaskStatus.DIAGNOSING, Transition.NO_ACTION_NEEDED): TaskStatus.COMPLETED,
    (TaskStatus.DIAGNOSING, Transition.FAIL): TaskStatus.FAILED,
    (TaskStatus.AWAITING_APPROVAL, Transition.APPROVED): TaskStatus.EXECUTING,
    (TaskStatus.AWAITING_APPROVAL, Transition.REJECTED): TaskStatus.REJECTED,
    (TaskStatus.AWAITING_APPROVAL, Transition.FAIL): TaskStatus.FAILED,
    (TaskStatus.EXECUTING, Transition.EXECUTION_SUCCEEDED): TaskStatus.COMPLETED,
    (TaskStatus.EXECUTING, Transition.EXECUTION_FAILED): TaskStatus.FAILED,
    (TaskStatus.FAILED, Transition.RETRY): TaskStatus.NEW,
}


@dataclass(frozen=True, slots=True)
class StateChange:
    source: TaskStatus
    transition: Transition
    target: TaskStatus
    at: str = field(default_factory=lambda: utcnow().isoformat())


class StateMachine:
    """Хранит текущее состояние и проверяет допустимость переходов."""

    def __init__(self, initial: TaskStatus = TaskStatus.NEW):
        self._state = initial
        self._history: list[StateChange] = []

    @property
    def state(self) -> TaskStatus:
        return self._state

    @property
    def history(self) -> tuple[StateChange, ...]:
        return tuple(self._history)

    def can(self, transition: Transition) -> bool:
        return (self._state, transition) in _TRANSITIONS

    def apply(self, transition: Transition) -> TaskStatus:
        target = _TRANSITIONS.get((self._state, transition))
        if target is None:
            raise InvalidTransition(
                f"transition {transition.value!r} is not allowed from {self._state.value!r}"
            )
        self._history.append(StateChange(self._state, transition, target))
        self._state = target
        return target

    def reset(self) -> None:
        self._state = TaskStatus.NEW
        self._history.clear()
