"""Тесты конечного автомата жизненного цикла инцидента."""

from __future__ import annotations

import pytest

from devops_agent.domain import TaskStatus
from devops_agent.orchestrator.state_machine import (
    InvalidTransition,
    StateMachine,
    Transition,
)


def test_happy_path_to_completion() -> None:
    machine = StateMachine()
    assert machine.state is TaskStatus.NEW
    assert machine.apply(Transition.START) is TaskStatus.COLLECTING
    assert machine.apply(Transition.CONTEXT_READY) is TaskStatus.DIAGNOSING
    assert machine.apply(Transition.PLAN_REQUIRES_APPROVAL) is TaskStatus.AWAITING_APPROVAL
    assert machine.apply(Transition.APPROVED) is TaskStatus.EXECUTING
    assert machine.apply(Transition.EXECUTION_SUCCEEDED) is TaskStatus.COMPLETED
    assert len(machine.history) == 5
    assert machine.history[0].source is TaskStatus.NEW


def test_auto_approved_read_only_path() -> None:
    machine = StateMachine()
    machine.apply(Transition.START)
    machine.apply(Transition.CONTEXT_READY)
    machine.apply(Transition.PLAN_AUTO_APPROVED)
    machine.apply(Transition.EXECUTION_SUCCEEDED)
    assert machine.state is TaskStatus.COMPLETED


def test_rejection_path() -> None:
    machine = StateMachine()
    machine.apply(Transition.START)
    machine.apply(Transition.CONTEXT_READY)
    machine.apply(Transition.PLAN_REQUIRES_APPROVAL)
    machine.apply(Transition.REJECTED)
    assert machine.state is TaskStatus.REJECTED


def test_no_action_path() -> None:
    machine = StateMachine()
    machine.apply(Transition.START)
    machine.apply(Transition.CONTEXT_READY)
    machine.apply(Transition.NO_ACTION_NEEDED)
    assert machine.state is TaskStatus.COMPLETED


def test_invalid_transition_is_rejected() -> None:
    machine = StateMachine()
    with pytest.raises(InvalidTransition):
        machine.apply(Transition.EXECUTION_SUCCEEDED)


def test_failed_execution_can_be_retried() -> None:
    machine = StateMachine()
    machine.apply(Transition.START)
    machine.apply(Transition.CONTEXT_READY)
    machine.apply(Transition.PLAN_AUTO_APPROVED)
    machine.apply(Transition.EXECUTION_FAILED)
    assert machine.state is TaskStatus.FAILED
    assert machine.apply(Transition.RETRY) is TaskStatus.NEW
