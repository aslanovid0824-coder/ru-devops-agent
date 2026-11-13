"""Тесты детерминированного движка политик."""

from __future__ import annotations

import pytest

from devops_agent.domain import Action, ActionKind, RiskLevel
from devops_agent.policy.engine import Effect, PolicyEngine, PolicyError


def _action(
    kind: ActionKind,
    *,
    tool: str = "kubernetes.rollout_restart",
    target: str = "deployment/payments-api",
    risk: RiskLevel = RiskLevel.LOW,
    reversible: bool = True,
) -> Action:
    return Action.create(
        kind=kind,
        tool=tool,
        command="test",
        target=target,
        description="test",
        risk=risk,
        reversible=reversible,
    )


def test_read_is_allowed(policy: PolicyEngine) -> None:
    decision = policy.evaluate(
        _action(ActionKind.READ, tool="prometheus.query"),
        namespace="staging",
    )
    assert decision.effect is Effect.ALLOW
    assert decision.matched_rule == "allow-read"


def test_mutation_requires_approval(policy: PolicyEngine) -> None:
    decision = policy.evaluate(
        _action(ActionKind.MUTATE, risk=RiskLevel.MEDIUM),
        namespace="staging",
    )
    assert decision.effect is Effect.REQUIRE_APPROVAL
    assert decision.requires_approval is True


def test_destroy_is_denied(policy: PolicyEngine) -> None:
    decision = policy.evaluate(
        _action(ActionKind.DESTROY, target="deployment/payments-api"),
        namespace="staging",
    )
    assert decision.effect is Effect.DENY
    assert decision.matched_rule == "deny-destructive"


def test_production_target_is_denied(policy: PolicyEngine) -> None:
    decision = policy.evaluate(
        _action(ActionKind.READ, target="deployment/prod-payments-api"),
        namespace="staging",
    )
    assert decision.effect is Effect.DENY
    assert decision.matched_rule == "deny-production"


def test_outside_allowed_namespace_is_denied(policy: PolicyEngine) -> None:
    decision = policy.evaluate(
        _action(ActionKind.READ),
        namespace="production",
    )
    assert decision.effect is Effect.DENY
    assert decision.matched_rule == "deny-outside-allowed-namespaces"


def test_denied_tool_is_denied(policy: PolicyEngine) -> None:
    decision = policy.evaluate(
        _action(ActionKind.READ, tool="shell.raw"),
        namespace="staging",
    )
    assert decision.effect is Effect.DENY
    assert decision.matched_rule == "defaults.denied_tools"


def test_irreversible_mutation_is_high_risk(policy: PolicyEngine) -> None:
    decision = policy.evaluate(
        _action(ActionKind.MUTATE, risk=RiskLevel.LOW, reversible=False),
        namespace="staging",
    )
    assert decision.risk is RiskLevel.HIGH
    assert decision.effect is Effect.REQUIRE_APPROVAL


def test_policy_requires_rules() -> None:
    with pytest.raises(PolicyError):
        PolicyEngine({"version": 1, "rules": []})
