"""Клиент для локальных LLM через OpenAI-совместимый API.

Подходит для Ollama, vLLM, llama.cpp server, LM Studio и любых других серверов,
которые реализуют endpoint POST /v1/chat/completions.

Модель не скачивается этим кодом: сервер модели должен быть запущен отдельно.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from devops_agent.llm.base import LLMError, Message


class LocalLLMClient:
    """OpenAI-совместимый клиент для локально запущенной модели."""

    name = "local"

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str = "",
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        base_url = (base_url or "").strip().rstrip("/")
        model = (model or "").strip()
        if not base_url:
            raise ValueError("Local LLM base_url is required")
        if not model:
            raise ValueError("Local LLM model is required")
        self._base_url = base_url
        self.model = model
        self._api_key = api_key.strip()
        self._timeout = timeout
        self._transport = transport

    @property
    def endpoint(self) -> str:
        # Поддерживаем как базовый URL вида http://host:11434/v1,
        # так и полный URL до /chat/completions.
        if self._base_url.endswith("/chat/completions"):
            return self._base_url
        return f"{self._base_url}/chat/completions"

    def complete(
        self,
        messages: Sequence[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> str:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(self.endpoint, headers=headers, json=body)
        except httpx.HTTPError as exc:
            raise LLMError(
                f"Local LLM request failed ({self.endpoint}): {exc}. "
                "Проверьте, что сервер модели запущен и доступен."
            ) from exc

        if response.status_code >= 400:
            detail = response.text[:300].strip()
            suffix = f": {detail}" if detail else ""
            raise LLMError(f"Local LLM completion failed: HTTP {response.status_code}{suffix}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise LLMError("Local LLM returned invalid JSON") from exc

        try:
            return str(payload["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                "unexpected local LLM response shape (expected OpenAI-compatible "
                "choices[0].message.content)"
            ) from exc
