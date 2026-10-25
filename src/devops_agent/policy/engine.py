"""Детерминированный движок политик.

Ключевая идея: LLM предлагает действие, но окончательное решение принимает
формальный слой политик. Политика не зависит от модели и не может быть
переопределена промптом — это важное свойство для безопасности.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

from devops_agent.domain import Action, ActionKind, RiskLevel


class PolicyError(ValueError):
    """Политика некорректна или не может быть загружена."""


class Effect(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


@dataclass(frozen=True, slots=True)
class Decision:
    """Результат проверки одного действия."""

    effect: Effect
    risk: RiskLevel
    matched_rule: str
    reason: str

    @property
    def allowed(self) -> bool:
        return self.effect is Effect.ALLOW

    @property
    def requires_approval(self) -> bool:
        return self.effect is Effect.REQUIRE_APPROVAL


@dataclass(frozen=True, slots=True)
class _Rule:
    id: str
    effect: Effect
    match: dict[str, Any]
    description: str = ""


class PolicyEngine:
    """Загружает YAML-политику и проверяет действия по правилам."""

    def __init__(
        self, document: dict[str, Any], *, allowed_namespaces: tuple[str, ...] | None = None
    ):
        if not isinstance(document, dict):
            raise PolicyError("policy document must be a mapping")
        defaults = document.get("defaults") or {}
        if not isinstance(defaults, dict):
            raise PolicyError("defaults must be a mapping")
        self.version = int(document.get("version", 1))
        self.require_approval_at = RiskLevel(
            str(defaults.get("require_approval_at", RiskLevel.HIGH.value))
        )
        policy_namespaces = tuple(str(item) for item in defaults.get("allowed_namespaces", ()))
        self.allowed_namespaces = allowed_namespaces or policy_namespaces or ("staging", "demo")
        self.denied_tools = frozenset(str(item) for item in defaults.get("denied_tools", ()))
        self.max_steps = int(defaults.get("max_steps", 12))
        self.rules = tuple(self._parse_rule(item) for item in document.get("rules", ()))
        if not self.rules:
            raise PolicyError("policy must contain at least one rule")

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        allowed_namespaces: tuple[str, ...] | None = None,
    ) -> PolicyEngine:
        policy_path = Path(path)
        if not policy_path.is_file():
            raise PolicyError(f"policy file not found: {policy_path}")
        try:
            document = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:  # pragma: no cover - depends on malformed input
            raise PolicyError(f"cannot parse policy: {exc}") from exc
        return cls(document, allowed_namespaces=allowed_namespaces)

    @staticmethod
    def _parse_rule(item: Any) -> _Rule:
        if not isinstance(item, dict):
            raise PolicyError("each rule must be a mapping")
        rule_id = str(item.get("id", "")).strip()
        if not rule_id:
            raise PolicyError("rule id must not be empty")
        try:
            effect = Effect(str(item["effect"]))
        except (KeyError, ValueError) as exc:
            raise PolicyError(f"rule {rule_id}: invalid effect") from exc
        match = item.get("match") or {}
        if not isinstance(match, dict):
            raise PolicyError(f"rule {rule_id}: match must be a mapping")
        return _Rule(
            id=rule_id,
            effect=effect,
            match=match,
            description=str(item.get("description", "")),
        )

    def evaluate(self, action: Action, *, namespace: str | None = None) -> Decision:
        """Проверяет действие. Первое совпавшее правило определяет результат."""

        risk = self._effective_risk(action)
        if action.tool in self.denied_tools:
            return Decision(
                effect=Effect.DENY,
                risk=risk,
                matched_rule="defaults.denied_tools",
                reason=f"инструмент {action.tool!r} запрещён политикой",
            )
        for rule in self.rules:
            if self._matches(rule.match, action, namespace=namespace):
                return Decision(
                    effect=rule.effect,
                    risk=risk,
                    matched_rule=rule.id,
                    reason=rule.description or rule.id,
                )
        return Decision(
            effect=Effect.DENY,
            risk=risk,
            matched_rule="implicit-deny",
            reason="действие не разрешено ни одним правилом",
        )

    def _effective_risk(self, action: Action) -> RiskLevel:
        risk = action.risk
        if action.kind is ActionKind.DESTROY:
            return RiskLevel.CRITICAL
        if action.kind is ActionKind.MUTATE and risk < RiskLevel.MEDIUM:
            risk = RiskLevel.MEDIUM
        if not action.reversible and risk < RiskLevel.HIGH:
            return RiskLevel.HIGH
        return risk

    def _matches(self, match: dict[str, Any], action: Action, *, namespace: str | None) -> bool:
        if not match:
            return True
        if "kind" in match:
            kinds = match["kind"]
            expected = {kinds} if isinstance(kinds, str) else set(kinds)
            if action.kind.value not in expected:
                return False
        if "tool" in match:
            tools = match["tool"]
            expected_tools = {tools} if isinstance(tools, str) else set(tools)
            if action.tool not in expected_tools:
                return False
        if "target_contains" in match:
            needle = str(match["target_contains"]).lower()
            if needle not in action.target.lower():
                return False
        if "risk_at_least" in match:
            threshold = RiskLevel(str(match["risk_at_least"]))
            if self._effective_risk(action) < threshold:
                return False
        if match.get("namespace_not_in_allowed") is True and (
            namespace is None or namespace in self.allowed_namespaces
        ):
            return False
        if "namespace" in match and namespace != str(match["namespace"]):
            return False
        return not ("reversible" in match and action.reversible is not bool(match["reversible"]))

    def requires_approval(self, action: Action) -> bool:
        """Нужно ли подтверждение человека для действия (без учёта allow/deny)."""

        if not self.allowed_namespaces:
            return True
        return self._effective_risk(action) >= self.require_approval_at
