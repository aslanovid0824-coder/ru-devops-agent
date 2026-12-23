"""Сборка приложения из переменных окружения.

Функции модуля используются CLI, API и тестами. В demo-режиме приложение
поднимается без Kubernetes, Prometheus и внешних LLM — это важно для
воспроизводимости промежуточной демонстрации.
"""

from __future__ import annotations

from pathlib import Path

from devops_agent.adapters.gitlab import GitLabAdapter
from devops_agent.adapters.kubernetes import KubernetesAdapter
from devops_agent.adapters.mock import MockToolBox
from devops_agent.adapters.prometheus import PrometheusAdapter
from devops_agent.adapters.toolbox import ToolBox
from devops_agent.audit.log import AuditLog
from devops_agent.config import Settings
from devops_agent.llm.base import LLMClient
from devops_agent.llm.gigachat import GigaChatClient
from devops_agent.llm.local import LocalLLMClient
from devops_agent.llm.mock import MockLLMClient
from devops_agent.llm.yandex import YandexGPTClient
from devops_agent.orchestrator.agent import DevOpsAgent
from devops_agent.policy.engine import PolicyEngine
from devops_agent.rag.embedding import HashingEmbedding
from devops_agent.rag.retriever import Retriever
from devops_agent.rag.store import InMemoryVectorStore

RUNBOOKS: tuple[str, ...] = (
    "Если после rollout pod'ы не проходят readiness probe, проверьте events "
    "namespace, лимиты CPU/памяти и логи контейнера. Безопасный первый шаг — "
    "собрать события и логи, затем выполнить rollout restart в staging.",
    "При росте доли ответов 5xx и latency проверьте метрики Prometheus: "
    'rate(http_requests_total{status=~"5.."}[5m]), histogram_quantile(0.95, ...). '
    "Сопоставьте начало деградации с временем последнего деплоя.",
    "При статусе pod'а OOMKilled увеличьте memory limits или проверьте утечку "
    "памяти. Не повышайте лимиты в production без подтверждения владельца сервиса.",
    "Если pipeline упал на этапе тестов, получите лог job'а, классифицируйте ошибку "
    "(инфраструктурная, тестовая, зависимость) и только затем предлагайте retry.",
    "При высокой latency внешней зависимости проверьте её SLO и таймауты. "
    "Каскадные ошибки часто устраняются circuit breaker'ом, а не перезапуском.",
    "Любое изменяющее действие должно быть обратимым, поддерживать dry-run и "
    "получать подтверждение человека. Destroy/delete/force-push запрещены.",
)


def _default_policy_path() -> Path:
    return Path(__file__).resolve().parents[2] / "policies" / "default.yaml"


def _policy_path(settings: Settings) -> Path:
    configured = Path(settings.policy_path)
    if configured.is_file():
        return configured
    fallback = _default_policy_path()
    if fallback.is_file():
        return fallback
    raise FileNotFoundError(f"policy file not found: {configured} (fallback: {fallback})")


def build_llm(settings: Settings) -> LLMClient:
    """Создаёт клиент LLM по настройкам."""

    provider = (settings.llm_provider or "demo").lower()
    if provider in {"demo", "mock"}:
        return MockLLMClient()
    if provider == "gigachat":
        return GigaChatClient(
            settings.gigachat_client_id,
            settings.gigachat_client_secret,
            scope=settings.gigachat_scope,
            model=settings.gigachat_model,
        )
    if provider == "yandex":
        return YandexGPTClient(
            settings.yandex_api_key,
            settings.yandex_folder_id,
            model=settings.yandex_model,
        )
    if provider in {"local", "ollama", "vllm", "llamacpp", "lmstudio", "openai-compatible"}:
        return LocalLLMClient(
            settings.local_llm_base_url,
            settings.local_llm_model,
            api_key=settings.local_llm_api_key,
            timeout=float(settings.local_llm_timeout_seconds),
        )
    if provider == "auto":
        if settings.gigachat_client_id and settings.gigachat_client_secret:
            return GigaChatClient(
                settings.gigachat_client_id,
                settings.gigachat_client_secret,
                scope=settings.gigachat_scope,
                model=settings.gigachat_model,
            )
        if settings.yandex_api_key and settings.yandex_folder_id:
            return YandexGPTClient(
                settings.yandex_api_key,
                settings.yandex_folder_id,
                model=settings.yandex_model,
            )
        if settings.local_llm_model:
            return LocalLLMClient(
                settings.local_llm_base_url,
                settings.local_llm_model,
                api_key=settings.local_llm_api_key,
                timeout=float(settings.local_llm_timeout_seconds),
            )
        return MockLLMClient()
    raise ValueError(f"unsupported LLM provider: {settings.llm_provider!r}")


def build_toolbox(settings: Settings) -> ToolBox | MockToolBox:
    """Создаёт реальный или mock-инструментальный слой."""

    kubernetes = None
    if settings.kubernetes_api_url:
        kubernetes = KubernetesAdapter(
            settings.kubernetes_api_url,
            settings.kubernetes_token,
            verify=settings.kubernetes_verify,
            allowed_namespaces=settings.allowed_namespaces,
        )

    prometheus = None
    if settings.prometheus_url:
        prometheus = PrometheusAdapter(settings.prometheus_url)

    gitlab = None
    if settings.gitlab_token and settings.gitlab_project_id:
        gitlab = GitLabAdapter(
            settings.gitlab_url,
            settings.gitlab_token,
            settings.gitlab_project_id,
        )

    if not any((kubernetes, prometheus, gitlab)):
        return MockToolBox()
    return ToolBox(
        kubernetes=kubernetes,
        prometheus=prometheus,
        gitlab=gitlab,
    )


def build_retriever() -> Retriever:
    """Создаёт локальный RAG-индекс по runbook-ам (MVP, без внешних сервисов)."""

    store = InMemoryVectorStore(HashingEmbedding(dimensions=256))
    retriever = Retriever(store, top_k=3)
    retriever.add_texts(RUNBOOKS, source="runbook")
    return retriever


def build_agent(settings: Settings | None = None) -> DevOpsAgent:
    """Собирает полностью сконфигурированный оркестратор."""

    settings = settings or Settings.from_env()
    audit = AuditLog(settings.audit_path)
    policy = PolicyEngine.from_file(
        _policy_path(settings),
        allowed_namespaces=settings.allowed_namespaces,
    )
    return DevOpsAgent(
        llm=build_llm(settings),
        policy=policy,
        audit=audit,
        toolbox=build_toolbox(settings),
        retriever=build_retriever(),
        max_steps=settings.max_steps,
    )
