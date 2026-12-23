"""Конфигурация приложения из переменных окружения.

Используется стандартная библиотека, чтобы конфиг можно было прочитать даже в
минимальном контейнере без дополнительных зависимостей.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    return int(raw)


@dataclass(slots=True)
class Settings:
    """Настройки агента."""

    llm_provider: str = "demo"
    policy_path: Path = Path("policies/default.yaml")
    audit_path: Path = Path("audit.jsonl")
    database_url: str = "postgresql://devops:devops@localhost:5432/devops_agent"
    allowed_namespaces: tuple[str, ...] = ("staging", "demo")
    max_steps: int = 12
    action_timeout_seconds: int = 30
    require_approval: bool = True
    gigachat_client_id: str = ""
    gigachat_client_secret: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat-2-Max"
    yandex_api_key: str = ""
    yandex_folder_id: str = ""
    yandex_model: str = "yandexgpt-5-pro"
    local_llm_base_url: str = "http://localhost:11434/v1"
    local_llm_model: str = ""
    local_llm_api_key: str = ""
    local_llm_timeout_seconds: int = 120
    kubernetes_api_url: str = ""
    kubernetes_token: str = ""
    kubernetes_verify: bool = True
    prometheus_url: str = ""
    gitlab_url: str = "https://gitlab.com"
    gitlab_token: str = ""
    gitlab_project_id: str = ""
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> Settings:
        namespaces = tuple(
            part.strip()
            for part in _env("DEVOPS_AGENT_ALLOWED_NAMESPACES", "staging,demo").split(",")
            if part.strip()
        )
        return cls(
            llm_provider=_env("DEVOPS_AGENT_LLM_PROVIDER", "demo").lower(),
            policy_path=Path(_env("DEVOPS_AGENT_POLICY_PATH", "policies/default.yaml")),
            audit_path=Path(_env("DEVOPS_AGENT_AUDIT_PATH", "audit.jsonl")),
            database_url=_env(
                "DEVOPS_AGENT_DATABASE_URL",
                "postgresql://devops:devops@localhost:5432/devops_agent",
            ),
            allowed_namespaces=namespaces or ("staging", "demo"),
            max_steps=_env_int("DEVOPS_AGENT_MAX_STEPS", 12),
            action_timeout_seconds=_env_int("DEVOPS_AGENT_ACTION_TIMEOUT_SECONDS", 30),
            require_approval=_env_bool("DEVOPS_AGENT_REQUIRE_APPROVAL", True),
            gigachat_client_id=_env("GIGACHAT_CLIENT_ID"),
            gigachat_client_secret=_env("GIGACHAT_CLIENT_SECRET"),
            gigachat_scope=_env("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
            gigachat_model=_env("GIGACHAT_MODEL", "GigaChat-2-Max"),
            yandex_api_key=_env("YANDEX_API_KEY"),
            yandex_folder_id=_env("YANDEX_FOLDER_ID"),
            yandex_model=_env("YANDEX_MODEL", "yandexgpt-5-pro"),
            local_llm_base_url=_env("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1"),
            local_llm_model=_env("LOCAL_LLM_MODEL"),
            local_llm_api_key=_env("LOCAL_LLM_API_KEY"),
            local_llm_timeout_seconds=_env_int("LOCAL_LLM_TIMEOUT_SECONDS", 120),
            kubernetes_api_url=_env("KUBERNETES_API_URL"),
            kubernetes_token=_env("KUBERNETES_TOKEN"),
            kubernetes_verify=_env_bool("KUBERNETES_VERIFY", True),
            prometheus_url=_env("PROMETHEUS_URL"),
            gitlab_url=_env("GITLAB_URL", "https://gitlab.com"),
            gitlab_token=_env("GITLAB_TOKEN"),
            gitlab_project_id=_env("GITLAB_PROJECT_ID"),
        )
