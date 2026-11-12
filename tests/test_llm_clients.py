"""Тесты клиентов российских LLM на MockTransport."""

from __future__ import annotations

import httpx
import pytest

from devops_agent.llm.base import LLMError, Message
from devops_agent.llm.gigachat import GigaChatClient
from devops_agent.llm.mock import MockLLMClient
from devops_agent.llm.router import ModelRouter, TaskComplexity
from devops_agent.llm.yandex import YandexGPTClient


def test_gigachat_oauth_and_completion() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/oauth"):
            return httpx.Response(
                200,
                json={"access_token": "token", "expires_at": 4102444800000},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "ok"}}]},
        )

    transport = httpx.MockTransport(handler)
    client = GigaChatClient("client-id", "secret", transport=transport)
    assert client.complete([Message("user", "hi")]) == "ok"
    assert any(path.endswith("/oauth") for path in calls)


def test_gigachat_oauth_error() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(401))
    client = GigaChatClient("client-id", "secret", transport=transport)
    with pytest.raises(LLMError):
        client.complete([Message("user", "hi")])


def test_gigachat_unexpected_shape() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth"):
            return httpx.Response(200, json={"access_token": "token"})
        return httpx.Response(200, json={"unexpected": True})

    transport = httpx.MockTransport(handler)
    client = GigaChatClient("client-id", "secret", transport=transport)
    with pytest.raises(LLMError):
        client.complete([Message("user", "hi")])


def test_yandex_completion() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"result": {"alternatives": [{"message": {"text": "ok"}}]}},
        )

    transport = httpx.MockTransport(handler)
    client = YandexGPTClient("api-key", "folder", transport=transport)
    assert client.complete([Message("user", "hi")]) == "ok"


def test_yandex_http_error() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="boom"))
    client = YandexGPTClient("api-key", "folder", transport=transport)
    with pytest.raises(LLMError):
        client.complete([Message("user", "hi")])


def test_clients_require_credentials() -> None:
    with pytest.raises(ValueError):
        GigaChatClient("", "")
    with pytest.raises(ValueError):
        YandexGPTClient("", "")


def test_router_selects_client_by_complexity() -> None:
    fast = MockLLMClient(response="fast")
    reasoning = MockLLMClient(response="reasoning")
    router = ModelRouter(
        {TaskComplexity.FAST: fast, TaskComplexity.REASONING: reasoning},
        default=TaskComplexity.FAST,
    )
    messages = [Message("user", "hi")]
    assert router.complete(messages) == "fast"
    assert router.complete(messages, complexity=TaskComplexity.REASONING) == "reasoning"
    assert "fast:mock" in router.available


def test_router_requires_default_client() -> None:
    with pytest.raises(ValueError):
        ModelRouter({TaskComplexity.FAST: MockLLMClient()}, default=TaskComplexity.REASONING)
