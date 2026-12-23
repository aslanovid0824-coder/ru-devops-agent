"""Тесты клиента локальной LLM (OpenAI-совместимый API)."""

from __future__ import annotations

import httpx
import pytest

from devops_agent.llm.base import LLMError, Message
from devops_agent.llm.local import LocalLLMClient


def test_local_completion_openai_compatible() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("Authorization")
        seen["json"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
        )

    client = LocalLLMClient(
        "http://localhost:11434/v1",
        "qwen2.5:7b-instruct",
        api_key="secret",
        transport=httpx.MockTransport(handler),
    )
    result = client.complete([Message("user", "hi")], temperature=0.1, max_tokens=128)

    assert result == "ok"
    assert seen["path"] == "/v1/chat/completions"
    assert seen["auth"] == "Bearer secret"
    assert '"model":"qwen2.5:7b-instruct"' in str(seen["json"])
    assert '"stream":false' in str(seen["json"])


def test_local_completion_accepts_full_endpoint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://localhost:8080/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client = LocalLLMClient(
        "http://localhost:8080/v1/chat/completions",
        "local-model",
        transport=httpx.MockTransport(handler),
    )
    assert client.complete([Message("user", "hi")]) == "ok"


def test_local_http_error() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="boom"))
    client = LocalLLMClient("http://localhost:11434/v1", "model", transport=transport)
    with pytest.raises(LLMError, match="HTTP 500"):
        client.complete([Message("user", "hi")])


def test_local_connection_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = LocalLLMClient(
        "http://localhost:11434/v1",
        "model",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(LLMError, match="request failed"):
        client.complete([Message("user", "hi")])


def test_local_unexpected_shape() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"oops": True}))
    client = LocalLLMClient("http://localhost:11434/v1", "model", transport=transport)
    with pytest.raises(LLMError, match="response shape"):
        client.complete([Message("user", "hi")])


def test_local_requires_base_url_and_model() -> None:
    with pytest.raises(ValueError):
        LocalLLMClient("", "model")
    with pytest.raises(ValueError):
        LocalLLMClient("http://localhost:11434/v1", "")
